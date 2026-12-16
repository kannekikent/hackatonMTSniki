import os
import unittest
from unittest.mock import patch

import httpx

from agent_core.provider.gemini_egress import PROXY, gemini_client, wait_for_sota
from agent_core.runtime.budget import AgentError, RunBudget


class GeminiEgressTests(unittest.TestCase):
    def test_missing_and_invalid_network_mode_never_open_a_client(self):
        for mode in (None, "", "direct", "invalid"):
            env = {} if mode is None else {"GEMINI_EGRESS_MODE": mode}
            with self.subTest(mode=mode), patch.dict(os.environ, env, clear=True), patch("httpx.Client") as create:
                with self.assertRaisesRegex(AgentError, "invalid_provider_configuration"):
                    gemini_client("https://generativelanguage.googleapis.com/v1beta", "synthetic")
                with self.assertRaisesRegex(AgentError, "invalid_provider_configuration"):
                    wait_for_sota(None, None)
            create.assert_not_called()

    def test_sota_uses_explicit_proxy_with_tls_verification(self):
        with patch.dict(os.environ, GEMINI_EGRESS_MODE="sota"), patch("httpx.Client") as create:
            gemini_client("https://generativelanguage.googleapis.com/v1beta", "synthetic")
        options = create.call_args.kwargs
        self.assertEqual(options["proxy"], PROXY)
        self.assertTrue(options["verify"])
        self.assertFalse(options["trust_env"])
        self.assertFalse(options["follow_redirects"])

    def test_health_retries_then_resumes(self):
        self.assertEqual(self.check_health((503, 503, 200)), 3)

    def test_health_never_switches_to_direct(self):
        with self.assertRaisesRegex(AgentError, "transport_or_tls_error"):
            self.check_health((503,) * 6)

    def check_health(self, status_codes):
        clock = [0.0]
        budget = RunBudget(30, 50, clock=lambda: clock[0],
                           sleeper=lambda elapsed: clock.__setitem__(0, clock[0] + elapsed))
        with patch.dict(os.environ, GEMINI_EGRESS_MODE="sota"), patch("httpx.Client") as create:
            local = create.return_value.__enter__.return_value
            local.get.side_effect = [httpx.Response(code) for code in status_codes]
            wait_for_sota(budget, lambda: False)
            for call in local.get.call_args_list:
                self.assertEqual(call.args[0], PROXY + "/ready")
            self.assertEqual(budget.attempts, 0)
            return local.get.call_count
