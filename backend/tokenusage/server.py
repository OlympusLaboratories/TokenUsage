import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

LONGEST_WAIT_SECONDS = 10


def serve(port, answer):
    class Handler(BaseHTTPRequestHandler):
        timeout = LONGEST_WAIT_SECONDS

        def do_GET(self):
            if self.path != "/usage":
                self.send_error(404)
                return
            body = json.dumps(answer()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("", port), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    return server
