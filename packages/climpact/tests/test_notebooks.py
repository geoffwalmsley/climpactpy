"""The notebooks run, top to bottom (#384). Needs no Jupyter: the cells are plain Python."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
NOTEBOOKS = sorted((ROOT / "notebooks").glob("*.ipynb"))


def test_there_are_notebooks():
    assert len(NOTEBOOKS) == 4


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda p: p.stem)
def test_notebook_runs(path, monkeypatch):
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    monkeypatch.chdir(path.parent)
    cells = json.loads(path.read_text(encoding="utf-8"))["cells"]
    code = ["".join(c["source"]) for c in cells if c["cell_type"] == "code"]
    assert code
    namespace = {"__name__": "__main__"}
    for number, source in enumerate(code, 1):
        exec(compile(source, f"{path.name}, code cell {number}", "exec"), namespace)


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda p: p.stem)
def test_notebook_is_saved_with_its_results(path):
    """GitHub shows a notebook as saved: with results, without errors or a local path."""
    text = path.read_text(encoding="utf-8")
    outputs = [
        o for c in json.loads(text)["cells"] if c["cell_type"] == "code" for o in c["outputs"]
    ]
    assert outputs
    assert not [o for o in outputs if o["output_type"] == "error"]
    assert not [o for o in outputs if o.get("name") == "stderr"]
    assert not [path for path in ("/Users/", "/home/", "/var/folders/") if path in text]
