"""Give every test process its own data folder inside the checkout.

Tests run in parallel, and run data must not land in the developer's ``runs/`` history (or in
``%TEMP%``, which Windows walks at sign-in).
"""

from __future__ import annotations

import atexit
import os
import pathlib
import shutil

_ROOT = pathlib.Path(__file__).resolve().parents[2] / ".test-data"
_DATA = _ROOT / os.environ.get("PYTEST_XDIST_WORKER", "main")
shutil.rmtree(_DATA, ignore_errors=True)
os.environ["AGENTGYMNASIUM_DATA_DIR"] = str(_DATA / "runs")
os.environ["AGENTGYMNASIUM_ALLOWED_HOSTS"] = "testserver"
atexit.register(shutil.rmtree, _DATA, ignore_errors=True)
