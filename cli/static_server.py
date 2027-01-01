from __future__ import annotations

import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class FrontendRequestHandler(SimpleHTTPRequestHandler):
    """Serve static files that the browser must revalidate, so updates show up at once."""

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def create_server(directory: str, port: int) -> ThreadingHTTPServer:
    """Create a local server for the files in a directory."""
    handler = partial(FrontendRequestHandler, directory=directory)
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


if __name__ == "__main__":
    create_server(directory=sys.argv[1], port=int(sys.argv[2])).serve_forever()
