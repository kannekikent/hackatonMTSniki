import os
import unittest
from unittest.mock import Mock, patch

from agent_core.entrypoint import run_agent
from agent_core.tests.runtime_support import context, settings
from contracts.types import AgentOutcome


class EntrypointPrefetchTests(unittest.TestCase):
    def test_default_and_comparison_switch_reach_production_runtime(self):
        for value, expected in ((None, True), ('1', True), ('0', False)):
            env = {} if value is None else {'AGENT_PREFETCH_PUBLIC_RESEARCH': value}
            with self.subTest(value=value), patch.dict(os.environ, env, clear=True), \
                    patch('agent_core.entrypoint.GatewaySettings.from_env', return_value=settings()), \
                    patch('agent_core.entrypoint.ModelGateway') as gateway, \
                    patch('agent_core.entrypoint.AgentRuntime') as runtime:
                tools = Mock();tools.cancelled.return_value = False
                outcome = AgentOutcome(False, None, error='offline')
                runtime.return_value.run.return_value = outcome
                self.assertIs(run_agent(context(), tools, Mock(), Mock()), outcome)
                runtime.assert_called_once_with(gateway.return_value, prefetch_public_research=expected)
                gateway.return_value.close.assert_called_once()

    def test_invalid_switch_fails_before_provider_initialization(self):
        with patch.dict(os.environ, {'AGENT_PREFETCH_PUBLIC_RESEARCH': 'unexpected'}, clear=True), \
                patch('agent_core.entrypoint.ModelGateway') as gateway:
            tools = Mock();tools.cancelled.return_value = False
            result = run_agent(context(), tools, Mock(), Mock())
            self.assertFalse(result.succeeded)
            self.assertEqual(result.error, 'invalid_provider_configuration')
            gateway.assert_not_called()
