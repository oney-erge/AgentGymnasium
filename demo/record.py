"""Draw the README clip and the link preview from the built page, frame by frame.

    uv run --with pillow python demo/record.py          # needs: playwright install chromium

The page is moved to each moment instead of being filmed, so a busy computer drops no frames.
"""

from __future__ import annotations

import functools
import http.server
import io
import threading

import build
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = build.HERE.parent
FPS = 12
WIDTH = 900


def frames(url: str) -> list[Image.Image]:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1200, "height": 630}, device_scale_factor=1.5)
        page.goto(url)
        page.wait_for_function("window.demo")
        page.screenshot(path=build.HERE / "page" / "share.png", scale="css")
        grid, shots = page.locator("#grid"), []

        def shot() -> None:
            image = Image.open(io.BytesIO(grid.screenshot())).convert("RGB")
            shots.append(image.resize((WIDTH, round(image.height * WIDTH / image.width)), Image.LANCZOS))

        # Nobody guesses in the clip, so the buttons would only be noise.
        page.add_style_tag(content=".guess { visibility: hidden; }")
        shot()
        end = page.evaluate("demo.end")
        for n in range(int(1.6 * FPS), int(end * FPS) + 1):  # the crate comes into view at 1.6 s
            page.evaluate("t => demo.seek(t)", n / FPS)
            shot()
        page.evaluate("demo.reveal()")
        shot()
        browser.close()
    return shots


def main() -> None:
    out = ROOT / "_site"
    build.write(out)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(out))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    shots = frames(f"http://127.0.0.1:{server.server_port}/")
    server.shutdown()
    times = [1500, *[round(1000 / FPS)] * (len(shots) - 2), 4000]
    clip = ROOT / "docs" / "assets" / "load-bridge.webp"
    shots[0].save(clip, save_all=True, append_images=shots[1:], duration=times, loop=0, quality=82, method=2)
    print(f"{clip}: {len(shots)} frames, {clip.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
