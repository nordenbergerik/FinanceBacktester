import threading
from urllib.request import ProxyHandler, build_opener

from cli.static_server import create_server


def test_frontend_files_must_be_revalidated_by_the_browser(tmp_path):
    (tmp_path / "app.js").write_text("// app")
    server = create_server(directory=str(tmp_path), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        url = f"http://127.0.0.1:{server.server_port}/app.js"
        with build_opener(ProxyHandler({})).open(url, timeout=5) as response:
            assert response.read() == b"// app"
            assert response.headers["Cache-Control"] == "no-cache"
    finally:
        server.shutdown()
        server.server_close()
