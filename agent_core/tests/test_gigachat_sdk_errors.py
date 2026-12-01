import importlib.util
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from agent_core.spikes.gigachat_loop import SpikeError
from agent_core.spikes.gigachat_smoke import main, request


@unittest.skipUnless(importlib.util.find_spec("gigachat"), "optional A01 SDK dependencies")
class SdkErrorTests(unittest.TestCase):
    def test_discovery_with_sdk_models_response(self):
        from gigachat.models import Models

        models = Models.model_validate({
            "object": "list",
            "data": [{"id": "synthetic-model", "object": "model", "owned_by": "test"}],
        })
        output = io.StringIO()
        with patch("sys.argv", ["smoke", "--confirm-freemium"]), patch.dict(
            "os.environ", {"GIGACHAT_CREDENTIALS": "synthetic-secret"}
        ), patch("gigachat.GigaChat") as client_class, contextlib.redirect_stdout(output):
            client = client_class.return_value.__enter__.return_value
            client.get_models.return_value = models
            self.assertEqual(main(), 0)
            client.get_token.assert_called_once_with()
            client.get_models.assert_called_once_with()
            client.chat.assert_not_called()

        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(events[-1], {"models": ["synthetic-model"]})
        self.assertNotIn("synthetic-secret", output.getvalue())

    def test_error_mapping_does_not_expose_response_details(self):
        from gigachat.exceptions import AuthenticationError, RateLimitError, ResponseError
        from httpx import ReadTimeout

        cases = [
            (AuthenticationError, 401, "authentication_failed (401)"),
            (RateLimitError, 429, "rate_limited (429)"),
            (ResponseError, 503, "api_error (503)"),
        ]
        for kind, status, expected in cases:
            def fail():
                raise kind("https://example.invalid/secret", status, b"secret", None)

            with self.subTest(status=status), self.assertRaises(SpikeError) as caught:
                request(fail)
            self.assertEqual(str(caught.exception), expected)

        def timeout():
            raise ReadTimeout("secret")

        with self.assertRaises(SpikeError) as caught:
            request(timeout)
        self.assertEqual(str(caught.exception), "timeout")
