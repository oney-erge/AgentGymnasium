"""The public page in demo/ is built from this code, so a change here must not break it unseen."""

import importlib.util
import json
import pathlib

_BUILD = pathlib.Path(__file__).parents[2] / "demo" / "build.py"


def test_the_demo_page_builds_with_designs_that_end_as_it_says(tmp_path):
    spec = importlib.util.spec_from_file_location("demo_build", _BUILD)
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)

    motion = json.loads(build.write(tmp_path).read_text(encoding="utf-8"))

    assert (tmp_path / "index.html").is_file()
    for played in motion["rounds"]:
        assert {d["held"] for d in played["designs"]} == {True, False}, "nothing to pick between"
        for design in played["designs"]:
            assert bool(design["breaks"]) is not design["held"]
            assert len(design["crate"]) > 100  # the crate moves
