import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import httpx
from gigachat.exceptions import ResponseError
from gigachat.models import AccessToken, Chat

from contracts.types import EventKind, Role
from agent_core.provider import GatewaySettings, ModelGateway
from agent_core.runtime.budget import AgentError, RunBudget
from agent_core.tests.runtime_support import Clock, SECRET, response, settings


class GatewayTests(unittest.TestCase):
    def test_cancellation_while_waiting_for_model_lock(self):
        from agent_core.provider.gateway import _MODEL_LOCK
        calls = 0

        def cancelled():
            nonlocal calls
            calls += 1
            return calls > 1

        gateway = ModelGateway(settings())
        _MODEL_LOCK.acquire()
        try:
            with patch.object(gateway, "_sdk_request") as sdk:
                with self.assertRaisesRegex(AgentError, "cancelled"):
                    self.call(gateway, cancelled=cancelled)
                sdk.assert_not_called()
        finally:
            _MODEL_LOCK.release()

    def test_secret_redaction_before_json_escaping(self):
        secret = 'offline-"quoted\\secret'
        gateway = ModelGateway(settings(credentials=secret))
        value = {"nested": [secret]}
        self.assertEqual(gateway.sanitize(value), {"nested": ["[REDACTED]"]})

    def test_cancel_during_retry_backoff(self):
        clock = Clock()
        gateway = ModelGateway(settings(retry_backoff_s=1))
        budget = RunBudget(5, 5, clock=clock, sleeper=clock.sleep)
        with patch.object(gateway, "_sdk_request", side_effect=ResponseError(
            "https://example.invalid", 503, None, None
        )) as sdk, self.assertRaisesRegex(AgentError, "cancelled"):
            self.call(gateway, budget, cancelled=lambda: clock.now > 0)
        self.assertEqual(sdk.call_count, 1)

    def test_gateway_event_sink_error_is_normalized(self):
        gateway = ModelGateway(settings())

        def broken_sink(_):
            raise RuntimeError(SECRET)

        with patch.object(gateway, "_sdk_request", return_value=response("done")):
            with self.assertRaisesRegex(AgentError, "^event_sink_failed$"):
                gateway.complete([], [], role=None, budget=RunBudget(1, 5),
                                 emit=broken_sink, cancelled=lambda: False)

    def call(self, gateway, budget=None, events=None, cancelled=lambda: False):
        return gateway.complete([{"role": "user", "content": "hello"}], [], role=None,
                                budget=budget or RunBudget(5, 5),
                                emit=(events if events is not None else []).append,
                                cancelled=cancelled)

    def test_normal_response_usage_and_role_configuration(self):
        gateway = ModelGateway(settings(role_models={Role.ANALYST: "offline-analyst"}))
        events = []
        with patch.object(gateway, "_sdk_request", return_value=response("done")) as sdk:
            reply = gateway.complete([{"role": "user", "content": "hello"}], [],
                                     role=Role.ANALYST, budget=RunBudget(1, 5),
                                     emit=events.append, cancelled=lambda: False)
        self.assertEqual(reply.text, "done")
        self.assertEqual(sdk.call_args.args[0]["model"], "offline-analyst")
        self.assertEqual(events[0].kind, EventKind.MODEL_USAGE)
        self.assertEqual(events[0].data["total_tokens"], 10)

    def test_missing_usage_is_null(self):
        gateway = ModelGateway(settings())
        events = []
        with patch.object(gateway, "_sdk_request", return_value=response("done", with_usage=False)):
            self.call(gateway, events=events)
        self.assertIsNone(events[0].data["total_tokens"])
        self.assertIsNone(events[0].data["prompt_tokens"])

    def test_auth_and_permanent_errors_are_not_retried(self):
        for status in (400, 401, 403, 404):
            gateway = ModelGateway(settings(max_retries=3))
            budget = RunBudget(10, 5)
            error = ResponseError("https://example.invalid", status, SECRET.encode(), None)
            with self.subTest(status=status), patch.object(gateway, "_sdk_request", side_effect=error) as sdk:
                with self.assertRaises(AgentError) as caught:
                    self.call(gateway, budget)
                self.assertEqual(sdk.call_count, 1)
                self.assertEqual(budget.attempts, 1)
                self.assertNotIn(SECRET, str(caught.exception))

    def test_retryable_statuses_and_budget(self):
        for status in (429, 500, 503):
            gateway = ModelGateway(settings(max_retries=2))
            error = ResponseError("https://example.invalid", status, b"secret", None)
            budget = RunBudget(5, 5)
            events = []
            with self.subTest(status=status), patch.object(gateway, "_sdk_request", side_effect=[
                error, error, response("done")
            ]):
                self.assertEqual(self.call(gateway, budget, events).text, "done")
                self.assertEqual(budget.attempts, 3)
                self.assertEqual([e.data["ok"] for e in events], [False, False, True])

    def test_retry_exhaustion(self):
        gateway = ModelGateway(settings(max_retries=1))
        with patch.object(gateway, "_sdk_request", side_effect=ResponseError(
            "https://example.invalid", 503, b"secret", None
        )) as sdk, self.assertRaisesRegex(AgentError, "api_error"):
            self.call(gateway)
        self.assertEqual(sdk.call_count, 2)

    def test_retries_cannot_bypass_max_calls(self):
        gateway = ModelGateway(settings(max_retries=3))
        budget = RunBudget(2, 5)
        with patch.object(gateway, "_sdk_request", side_effect=ResponseError(
            "https://example.invalid", 429, b"secret", None
        )) as sdk, self.assertRaisesRegex(AgentError, "max_calls_exceeded"):
            self.call(gateway, budget)
        self.assertEqual(sdk.call_count, 2)
        self.assertEqual(budget.attempts, 2)

    def test_timeout_is_safe_and_not_retried(self):
        gateway = ModelGateway(settings())
        with patch.object(gateway, "_sdk_request", side_effect=httpx.ReadTimeout(SECRET)) as sdk:
            with self.assertRaisesRegex(AgentError, "^timeout$"):
                self.call(gateway)
            self.assertEqual(sdk.call_count, 1)

    def test_late_response_and_request_timeout(self):
        clock = Clock()
        gateway = ModelGateway(settings(request_timeout_s=30))
        budget = RunBudget(2, 1, clock=clock, sleeper=clock.sleep)

        def sdk(*args):
            self.assertEqual(args[1], 1)
            clock.now = 2
            return response("late")

        with patch.object(gateway, "_sdk_request", side_effect=sdk):
            with self.assertRaisesRegex(AgentError, "timeout"):
                self.call(gateway, budget)

    def test_retry_backoff_consumes_time_budget(self):
        clock = Clock()
        gateway = ModelGateway(settings(retry_backoff_s=1))
        budget = RunBudget(5, 0.2, clock=clock, sleeper=clock.sleep)
        with patch.object(gateway, "_sdk_request", side_effect=ResponseError(
            "https://example.invalid", 503, None, None
        )) as sdk, self.assertRaisesRegex(AgentError, "timeout"):
            self.call(gateway, budget)
        self.assertEqual(sdk.call_count, 1)

    def test_cancel_during_request(self):
        cancelled = threading.Event()
        gateway = ModelGateway(settings())

        def sdk(*args):
            cancelled.set()
            return response("late")

        with patch.object(gateway, "_sdk_request", side_effect=sdk), self.assertRaisesRegex(AgentError, "cancelled"):
            self.call(gateway, cancelled=cancelled.is_set)

    def test_global_serialization_across_gateway_instances(self):
        active = 0
        maximum = 0
        lock = threading.Lock()

        def sdk(*args):
            nonlocal active, maximum
            with lock:
                active += 1
                maximum = max(maximum, active)
            time.sleep(0.015)
            with lock:
                active -= 1
            return response("done")

        gateways = [ModelGateway(settings()) for _ in range(3)]
        with patch.object(ModelGateway, "_sdk_request", side_effect=sdk):
            with ThreadPoolExecutor(max_workers=3) as executor:
                self.assertEqual([r.text for r in executor.map(self.call, gateways)], ["done"] * 3)
        self.assertEqual(maximum, 1)

    def test_context_limit_and_secret_redaction(self):
        gateway = ModelGateway(settings(max_context_bytes=300))
        with patch.object(gateway, "_sdk_request") as sdk, self.assertRaisesRegex(AgentError, "context_limit"):
            gateway.complete([{"role": "user", "content": "x" * 500}], [], role=None,
                             budget=RunBudget(1, 5), emit=lambda _: None, cancelled=lambda: False)
        sdk.assert_not_called()
        gateway = ModelGateway(settings())
        with patch.object(gateway, "_sdk_request", return_value=response(SECRET)) as sdk:
            reply = gateway.complete([{"role": "user", "content": SECRET}], [], role=None,
                                     budget=RunBudget(1, 5), emit=lambda _: None, cancelled=lambda: False)
        self.assertNotIn(SECRET, json.dumps(sdk.call_args.args[0]))
        self.assertEqual(reply.text, "[REDACTED]")

    def test_output_limit_and_refusal(self):
        for reply in (response("x" * 200), response("blocked", finish_reason="blacklist")):
            gateway = ModelGateway(settings(max_output_chars=100))
            with self.subTest(reply=reply), patch.object(gateway, "_sdk_request", return_value=reply):
                with self.assertRaises(AgentError):
                    self.call(gateway)

    def test_actual_sdk_transport_has_no_hidden_auth_retry(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(401, json={"message": SECRET})

        gateway = ModelGateway(settings(max_retries=3))
        with httpx.Client(base_url="https://example.invalid/api/v1",
                          transport=httpx.MockTransport(handler)) as http_client:
            with patch("agent_core.provider.gateway.GigaChat") as factory:
                client = factory.return_value
                client._client = http_client
                client._auth_client = http_client
                client.get_token.return_value = AccessToken(access_token="oauth-secret", expires_at=0)
                with self.assertRaisesRegex(AgentError, "authentication_failed"):
                    self.call(gateway)
                self.assertEqual(len(requests), 1)
                self.assertEqual(requests[0].headers["Authorization"], "Bearer oauth-secret")
                self.assertTrue(factory.call_args.kwargs["verify_ssl_certs"])
                self.assertEqual(factory.call_args.kwargs["max_retries"], 0)
                self.assertEqual(gateway.clean("oauth-secret"), "[REDACTED]")

    def test_env_configuration(self):
        with patch.dict("os.environ", {"GIGACHAT_CREDENTIALS": SECRET,
                                      "GIGACHAT_MODEL": "base",
                                      "GIGACHAT_MODEL_ENGINEER": "engineer"}, clear=True):
            configured = GatewaySettings.from_env()
        self.assertEqual(configured.model_for(Role.ENGINEER), "engineer")
        self.assertEqual(configured.model_for(Role.ML_ENGINEER), "base")
        self.assertNotIn(SECRET, repr(configured))
        with patch.dict("os.environ", {}, clear=True), self.assertRaises(AgentError):
            GatewaySettings.from_env()
        with patch.dict("os.environ", {"GIGACHAT_CREDENTIALS": SECRET,
                                      "GIGACHAT_MODEL_ANALYST": "planner",
                                      "GIGACHAT_MODEL_ML": "ml-model"}, clear=True):
            configured = GatewaySettings.from_env()
        self.assertEqual(configured.model_for(None), "planner")
        self.assertEqual(configured.model_for(Role.ML_ENGINEER), "ml-model")

    def test_invalid_budgets_and_settings(self):
        for max_calls, timeout in ((True, 1), (0, 1), (1, float("inf")), (1, -1)):
            with self.subTest(max_calls=max_calls, timeout=timeout), self.assertRaises(AgentError):
                RunBudget(max_calls, timeout)
        with self.assertRaises(AgentError):
            settings(max_retries=4)
        with self.assertRaises(AgentError):
            settings(request_timeout_s=float("nan"))

    def test_schema_is_accepted_by_pinned_sdk(self):
        from agent_core.runtime.tools import FUNCTIONS
        request = Chat.model_validate({"messages": [{"role": "user", "content": "test"}],
                                       "functions": FUNCTIONS, "model": "offline-base"})
        self.assertEqual(len(request.functions), 6)
