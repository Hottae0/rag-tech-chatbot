"""Serve the production handler and static frontend on loopback for local testing."""

import argparse
import logging
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from backend.lambda_function import MAX_BODY_BYTES, lambda_handler, make_response

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


class LocalHandler(SimpleHTTPRequestHandler):
    def send_api_response(self, response):
        data = response["body"].encode("utf-8")
        self.send_response(response["statusCode"])
        for name, value in response["headers"].items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def dispatch_api(self, body=None):
        event = {
            "requestContext": {"http": {"method": self.command}},
            "rawPath": urlsplit(self.path).path,
            "body": body,
        }
        self.send_api_response(lambda_handler(event, None))

    def do_GET(self):
        if urlsplit(self.path).path == "/health":
            self.dispatch_api()
        else:
            super().do_GET()

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY_BYTES:
            self.close_connection = True
            self.send_api_response(make_response(
                413 if length > MAX_BODY_BYTES else 400,
                {"status": "invalid_request", "error": "Invalid request body size"},
            ))
            return
        self.dispatch_api(self.rfile.read(length))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    handler = partial(LocalHandler, directory=str(FRONTEND))
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        LOGGER = logging.getLogger(__name__)
        LOGGER.info("TechBridge listening on http://127.0.0.1:%d/", server.server_port)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
