"""A local embedding and reranking endpoint, for cases about what Reef sends to a model.

Embeddings are in the OpenAI format. A request with `documents` is one for reranking.
"""

import json
import threading
import time
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def vector(text, dimensions):
    """A vector that tells how much text arrived: first the characters, then the bytes, then zeros."""
    return [float(len(text)), float(len(text.encode())), *[0.0] * (dimensions - 2)]


def embeddings(request, length=None):
    """Vectors of the length that the request asks for, or of `length`."""
    texts = request["input"]
    length = length or request["dimensions"]
    data = [{"index": i, "embedding": vector(text, length)} for i, text in enumerate(texts)]
    return {"data": data, "usage": {"prompt_tokens": sum(len(text.split()) for text in texts)}}


def scores(request):
    """The share of the query's words that each document has, and one token for each word."""
    wanted = request["query"].lower().split()
    results = [
        {"index": i, "relevance_score": sum(word in document.lower() for word in wanted) / len(wanted)}
        for i, document in enumerate(request["documents"])
    ]
    return {"results": results, "usage": {"total_tokens": len(wanted)}}


@contextmanager
def running(status=200, headers=None, seconds=0, length=None):
    """Yield the address of the endpoint and the list of the requests that it got.

    It answers every request with this status after so many seconds. With `length`, its vectors have
    so many numbers whatever the request asks for.
    """
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(request)
            time.sleep(seconds)
            if status != 200:
                result = {"error": "refused"}
            elif "documents" in request:
                result = scores(request)
            else:
                result = embeddings(request, length)
            answer = json.dumps(result).encode()
            with suppress(BrokenPipeError):
                self.reply(answer)

        def reply(self, answer):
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
        yield f"http://127.0.0.1:{server.server_port}/v1/embeddings", received
    finally:
        server.shutdown()
        server.server_close()
