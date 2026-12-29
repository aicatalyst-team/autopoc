import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path.cwd()


class Serve(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        path = super().translate_path(path)
        return path if Path(path).exists() else str(Path.cwd() / "index.html")

    def log_message(self, *args):
        pass


def server():
    os.chdir(root / "deck/dist")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Serve)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_port


def launch(p):
    return p.chromium.launch(
        args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
    )


def navigate(page, port, i):
    page.goto(f"http://127.0.0.1:{port}/{i}?embedded", wait_until="networkidle", timeout=90000)
    page.wait_for_selector(
        '.slidev-page:not([style*="display: none"]) .setup .tl-node-t:visible', timeout=18000
    )
    page.evaluate("document.fonts.ready")
    assert not page.locator(".tl-fatal:visible").count()
    if page.locator(".tl-canvas canvas:visible").count() != 1:
        raise ValueError("Expected one active WebGL canvas")


if __name__ == "__main__":
    port = server()
    with sync_playwright() as p:
        b = launch(p)
        page = b.new_page(viewport={"width": 1280, "height": 720})
        for i in range(1, 5):
            navigate(page, port, i)
            page.wait_for_timeout(800)
            page.screenshot(path=str(root / f"view-{i}.png"))
            print(i, page.locator(".tl-node:visible").all_inner_texts(), flush=True)
        b.close()
