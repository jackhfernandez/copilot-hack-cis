import json
import runpy
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[2] / "kaggle"


def test_notebook_matches_sources_and_has_no_outputs():
    build = runpy.run_path(str(FOLDER / "build_notebook.py"))["build"]
    stored = (FOLDER / "millennium_copilot_kaggle.ipynb").read_text(encoding="utf-8")
    assert stored == build(), "Regenera con: python kaggle/build_notebook.py"
    cells = json.loads(stored)["cells"]
    assert all(not cell.get("outputs") for cell in cells)
