import json
import contextlib
import io
import unittest
from types import SimpleNamespace

from agent_core.spikes.gigachat_loop import SpikeError, run
from agent_core.spikes.gigachat_smoke import diagnose, parse_json_object, verify_script


class Message(SimpleNamespace):
    def model_dump(self, **kwargs):
        call = self.function_call
        return {"role": "assistant", "content": self.content,
                "function_call": {"name": call.name, "arguments": call.arguments}}


def response(text="", name=None, arguments=None):
    call = SimpleNamespace(name=name, arguments=arguments) if name else None
    return SimpleNamespace(choices=[
        SimpleNamespace(message=Message(content=text, function_call=call))
    ])


class SpikeTests(unittest.TestCase):
    def test_observed_live_lambda_script(self):
        verify_script(json.dumps({
            "marker": "A01_OK",
            "script": "{'count_missing': lambda values: sum(1 for x in values if x is None)}",
        }))

    def test_observed_live_continuation_with_open_markdown_fence(self):
        self.assertEqual(parse_json_object('```json\n{\n  "missing": 2\n}',
                                           "invalid_continuation"), {"missing": 2})
        for content in ('```json\n{"missing":', '```json\n{"missing":2}\nexplanation'):
            with self.subTest(content=content), self.assertRaisesRegex(SpikeError, "malformed_json"):
                parse_json_object(content, "invalid_continuation")

    def test_diagnostics_redacts_secrets_before_truncation(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            diagnose("script", "key-value token-value " + "x" * 3000,
                     ("key-value", "token-value", None))
        event = json.loads(output.getvalue())
        self.assertNotIn("key-value", event["content"])
        self.assertNotIn("token-value", event["content"])
        self.assertEqual(event["content"].count("[REDACTED]"), 2)
        self.assertEqual(len(event["content"]), 2000)

    def test_text(self):
        self.assertEqual(run("task", lambda _: response("done"), list().append), "done")

    def test_tool_and_continuation(self):
        payloads, events = [], []

        def chat(payload):
            payloads.append(payload)
            if len(payloads) == 1:
                return response(name="count_missing", arguments={"values": [-1, 3, -1]})
            return response('{"missing":2}')

        self.assertEqual(json.loads(run("task", chat, events.append, require_tool=True)),
                         {"missing": 2})
        self.assertEqual(payloads[0]["function_call"], {"name": "count_missing"})
        self.assertEqual(payloads[1]["messages"][-2]["role"], "assistant")
        result = payloads[1]["messages"][-1]
        self.assertEqual(result["role"], "function")
        self.assertEqual(result["name"], "count_missing")
        self.assertEqual(json.loads(result["content"]), {"missing": 2})
        self.assertEqual([event["event"] for event in events],
                         ["model_response", "tool_completed", "model_response"])

    def test_invalid_tool(self):
        cases = [("other", {}, "unknown_tool"),
                 ("count_missing", "{", "invalid_tool_arguments"),
                 ("count_missing", {"values": [True]}, "invalid_tool_arguments"),
                 ("count_missing", {"values": [-1], "extra": 1}, "invalid_tool_arguments")]
        for name, args, error in cases:
            with self.subTest(name=name, args=args), self.assertRaisesRegex(SpikeError, error):
                run("task", lambda _: response(name=name, arguments=args), list().append)

    def test_failures_and_secret_free_events(self):
        for error in ("timeout", "authentication_failed", "rate_limited"):
            events = []

            def chat(_):
                raise SpikeError(error)

            with self.subTest(error=error), self.assertRaisesRegex(SpikeError, error):
                run("secret-input", chat, events.append)
            self.assertEqual(events[0]["event"], "model_error")
            self.assertNotIn("secret-input", json.dumps(events))

    def test_model_text_is_not_logged(self):
        events = []
        run("secret-input", lambda _: response("secret-output"), events.append)
        self.assertNotIn("secret", json.dumps(events))

    def test_iteration_limit(self):
        events = []
        with self.assertRaisesRegex(SpikeError, "iteration_limit"):
            run("task", lambda _: response(name="count_missing", arguments={"values": []}),
                events.append, max_calls=2)
        self.assertEqual([event["event"] for event in events],
                         ["model_response", "tool_completed", "model_response"])

    def test_ignored_required_function(self):
        with self.assertRaisesRegex(SpikeError, "missing_expected_response"):
            run("task", lambda _: response("done"), list().append, require_tool=True)

    def test_generated_script_validation(self):
        verify_script(json.dumps({"marker": "A01_OK", "script": "def f(): return 1"}))
        with self.assertRaisesRegex(SpikeError, "invalid_script_json"):
            verify_script('{"marker":"A01_OK","script":"def"}')

    def test_json_code_fence(self):
        payload = json.dumps({"marker": "A01_OK", "script": "def f(): return 1"})
        verify_script("```json\n" + payload + "\n```")

    def test_script_validation_diagnostics_do_not_echo_model_text(self):
        cases = [
            ("secret-output", "malformed_json"),
            (None, "empty_response"),
            ("[]", "expected_object"),
            ('{"marker":"secret-output"}', "incorrect_marker"),
            ('{"marker":"A01_OK","script":2}', "missing_script"),
            ('{"marker":"A01_OK","script":"# secret-output"}', "missing_python_function"),
            ('{"marker":"A01_OK","script":"def secret-output"}', "invalid_python_syntax"),
        ]
        for message, reason in cases:
            with self.subTest(reason=reason), self.assertRaises(SpikeError) as caught:
                verify_script(message)
            self.assertEqual(str(caught.exception), "invalid_script_json: " + reason)
            self.assertNotIn("secret-output", str(caught.exception))
