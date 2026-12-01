import importlib.util
import unittest

from agent_core.spikes.gigachat_loop import SpikeError
from agent_core.spikes.gigachat_smoke import request


@unittest.skipUnless(importlib.util.find_spec("gigachat"), "optional A01 SDK dependencies")
class SdkErrorTests(unittest.TestCase):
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
