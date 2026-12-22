"""The two packages release together with one version number (#131, RELEASING.md)."""

import datetime
import importlib.util
import re
import tomllib
from pathlib import Path

import yaml

import climpact
import climpact_web
from climpact.io.output_files import CITE_URL

ROOT = Path(__file__).resolve().parents[3]
WEB = ROOT / "packages" / "climpact-web"


def test_one_version_and_the_core_pinned_to_it():
    """climpact-web requires climpact at exactly its own version, so a web install never
    gets a mismatched core; scripts/set_version.py changes them, and CITATION.cff's, together."""
    assert climpact.__version__ == climpact_web.__version__
    deps = tomllib.loads((WEB / "pyproject.toml").read_text())["project"]["dependencies"]
    core = [d for d in deps if d.startswith("climpact")]
    assert core == [f"climpact[plots]=={climpact.__version__}"]
    assert yaml.safe_load((ROOT / "CITATION.cff").read_text())["version"] == climpact.__version__


def test_set_version_changes_every_copy(tmp_path, monkeypatch):
    """#378: CITATION.cff's version and release date go with the packages' versions."""
    spec = importlib.util.spec_from_file_location("set_version", ROOT / "scripts/set_version.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    copies = []
    for path, pattern, template in script.FILES:
        copy = tmp_path / path.relative_to(ROOT)
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_text(path.read_text())
        copies.append((copy, pattern, template))
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setattr(script, "FILES", copies)
    assert script.main(["9.8.7"]) == 0
    citation = yaml.safe_load((tmp_path / "CITATION.cff").read_text())
    assert citation["version"] == "9.8.7"
    assert citation["date-released"] == datetime.date.today()
    assert all("9.8.7" in copy.read_text() for copy, _, _ in copies)


def test_one_doi_everywhere():
    """#378: the DOI of all versions, wherever the project says how to cite it."""
    doi = yaml.safe_load((ROOT / "CITATION.cff").read_text())["doi"]
    assert f"https://doi.org/{doi}" == CITE_URL
    about = WEB / "src/climpact_web/help/guides/en/about.md"
    for page in (ROOT / "README.md", about, ROOT / "RELEASING.md"):
        assert set(re.findall(r"10\.5281/zenodo\.\d+", page.read_text())) == {doi}, page.name


def test_license_copies_match():
    """Each package ships its own copy of the root LICENSE (hatch's license-files cannot
    reach outside the package folder)."""
    root = (ROOT / "LICENSE").read_bytes()
    assert "GNU GENERAL PUBLIC LICENSE" in root.decode()[:200]
    for package in ("climpact", "climpact-web"):
        assert (ROOT / "packages" / package / "LICENSE").read_bytes() == root, package
