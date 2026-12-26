"""A local embedding endpoint in the OpenAI format, for cases about what Reef sends to a model."""

import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def vector(text, dimensions):
    """A vector that tells how much text arrived: first the characters, then the bytes, then zeros."""
    return [float(len(text)), float(len(text.encode())), *[0.0] * (dimensions - 2)]


def embeddings(request):
    texts = request["input"]
    data = [
        {"index": i, "embedding": vector(text, request["dimensions"])} for i, text in enumerate(texts)
    ]
    return {"data": data, "usage": {"prompt_tokens": sum(len(text.split()) for text in texts)}}


@contextmanager
def running(status=200, headers=None):
    """Yield the address of the endpoint, which answers every request with this status."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            answer = json.dumps(embeddings(request) if status == 200 else {"error": "refused"}).encode()
            self.send_response(status)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_):
            """Keep the output of the runner free of request lines."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1/embeddings"
    finally:
        server.shutdown()
        server.server_close()
