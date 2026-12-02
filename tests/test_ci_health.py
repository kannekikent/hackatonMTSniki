from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import unittest
from urllib.error import HTTPError

from scripts.ci_compose_health import health


class BadHealth(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(503)
        self.end_headers()

    def log_message(self, *_):
        pass


class HealthProbeTests(unittest.TestCase):
    def test_incorrect_health_is_rejected(self):
        with ThreadingHTTPServer(('127.0.0.1', 0), BadHealth) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                address = f'http://127.0.0.1:{server.server_port}'
                with self.assertRaises(HTTPError):
                    health(address, address)
            finally:
                server.shutdown()
                thread.join()
