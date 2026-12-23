"""Opt-in browser regression for recovered attempts with incomplete scores."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

if os.environ.get("AGENTGYMNASIUM_RECOVERY_BROWSER") != "1":
    pytest.skip("set AGENTGYMNASIUM_RECOVERY_BROWSER=1 for this browser check", allow_module_level=True)

playwright = pytest.importorskip("playwright.sync_api")


@pytest.mark.parametrize("surface", ["source", "packaged"])
def test_recovered_attempts_do_not_invent_or_reuse_scores(tmp_path, surface):
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    static = Path(__file__).resolve().parents[1] / "agentgymnasium" / "static"
    vite = frontend / "node_modules" / "vite" / "bin" / "vite.js"
    node = shutil.which("node")
    if surface == "source" and (not node or not vite.is_file()):
        pytest.fail("Install the frontend's locked dependencies and a supported Node before this check")
    if surface == "packaged" and not (static / "index.html").is_file():
        pytest.fail("Build the frontend before checking the packaged application")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    blocked = []
    with (tmp_path / "vite.log").open("w", encoding="utf-8") as log:
        command = (
            [node, str(vite), "--host", "127.0.0.1", "--port", str(port), "--strictPort"]
            if surface == "source"
            else [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(static)]
        )
        server = subprocess.Popen(
            command, cwd=frontend, stdout=log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            deadline = time.monotonic() + 30
            while True:
                if server.poll() is not None:
                    pytest.fail("Vite exited before the browser check; inspect its scratch log")
                try:
                    with urllib.request.urlopen(base, timeout=1):
                        break
                except OSError:
                    if time.monotonic() >= deadline:
                        pytest.fail("Vite did not become ready")
                    time.sleep(0.1)

            with playwright.sync_playwright() as browser_api:
                browser = browser_api.chromium.launch(
                    headless=True, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
                )
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                context.add_init_script("""window.WebSocket=class {
                  constructor(url) { this.url=url; this.readyState=1;
                    setTimeout(() => this.onmessage?.({data:JSON.stringify({type:'error',detail:'unknown run'})}),50); }
                  close() { this.readyState=3; }
                }""")

                def handle(route):
                    request = route.request
                    if request.method != "GET" or not request.url.startswith(base + "/"):
                        blocked.append((request.method, request.url))
                        return route.abort()
                    path = request.url[len(base):].split("?", 1)[0]
                    if surface == "packaged" and path.startswith("/studio/"):
                        return route.fulfill(path=str(static / "index.html"), content_type="text/html")
                    if not path.startswith("/api/"):
                        return route.continue_()
                    if path in {"/api/runs/parent/trace", "/api/runs/unknown/trace"}:
                        return route.fulfill(status=404, json={"detail": "not found"})
                    if path == "/api/runs/parent/attempts":
                        return route.fulfill(json=[
                            {"trace_run_id": "t1", "attempt_index": 0, "agent_id": "agent_a", "score_total": -6},
                            {"trace_run_id": "t2", "attempt_index": 1, "agent_id": "agent_a", "score_total": None},
                            {"trace_run_id": "t3", "attempt_index": 2, "agent_id": "agent_a", "score_total": -4},
                        ])
                    if path == "/api/runs/unknown/attempts":
                        return route.fulfill(json=[
                            {"trace_run_id": "t2", "attempt_index": 1, "agent_id": "agent_a", "score_total": None},
                        ])
                    if path in {f"/api/runs/{name}/trace" for name in ("t1", "t2", "t3")}:
                        return route.fulfill(json={
                            "version": 1, "run_id": path.split("/")[3], "attempt_id": "a",
                            "engine": "mock", "camera": "default", "dt": 0.1, "world_static": [],
                            "body_meta": {}, "joints": [], "frames": [{"t": 0, "bodies": {}}],
                        })
                    if path == "/api/runs/t3/score":
                        return route.fulfill(json={
                            "score_total": -4, "success": False, "metrics": {"distance_m": 9},
                            "failure_events": [{}], "summary": "old score", "reward": "",
                        })
                    if path.endswith("/score"):
                        return route.fulfill(status=404, json={"detail": "not found"})
                    return route.fulfill(json=[])

                context.route("**/*", handle)
                page = context.new_page()
                page.goto(base + "/studio/parent", wait_until="domcontentloaded")
                first = page.locator("button").filter(has_text="#1")
                missing = page.locator("button").filter(has_text="#2")
                best = page.locator("button").filter(has_text="#3")
                playwright.expect(best).to_contain_text("-4.0", timeout=20000)
                playwright.expect(best).to_contain_text("★")
                playwright.expect(first).to_contain_text("-6.0")
                playwright.expect(missing).to_contain_text("Score unavailable")
                assert "★" not in missing.inner_text()
                chart = page.get_by_text("Score over Attempts", exact=True).locator("..")
                assert chart.locator("svg circle").count() == 2
                assert chart.locator("svg line").count() == 0  # do not connect across missing data
                latest = page.get_by_text("Latest Attempt · Agent A", exact=True).locator("..")
                metrics = page.get_by_text("Task metrics", exact=True).locator("..")
                playwright.expect(metrics).to_contain_text("9.00 m")
                missing.click()
                playwright.expect(latest).to_contain_text("Attempt 2")
                playwright.expect(latest).to_contain_text("—")
                playwright.expect(metrics).not_to_contain_text("9.00")

                page.goto(base + "/studio/unknown", wait_until="domcontentloaded")
                only = page.locator("button").filter(has_text="#2")
                playwright.expect(only).to_contain_text("Score unavailable", timeout=20000)
                assert "★" not in only.inner_text()
                playwright.expect(page.get_by_text("Scores unavailable", exact=True)).to_be_visible()
                assert blocked == []
                context.close()
                browser.close()
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=10)
