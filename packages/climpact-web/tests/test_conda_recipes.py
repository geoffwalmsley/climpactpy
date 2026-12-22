"""The conda-forge recipes ``scripts/conda_recipes.py`` writes (#383, RELEASING.md)."""

import importlib.util
import tomllib
from pathlib import Path

import pytest
import yaml

import climpact

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def recipes():
    """The conda-forge recipes (#383), parsed, with a made-up source."""
    spec = importlib.util.spec_from_file_location("r", ROOT / "scripts" / "conda_recipes.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    source = "  url: https://example.org/x.tar.gz\n  sha256: 00"
    return {name: yaml.safe_load(script.recipe(name, source)) for name in script.PACKAGES}


def test_the_conda_recipes_need_what_the_packages_need(recipes):
    """Every dependency is in the recipe under conda-forge's name, the core's optional ones
    too (conda has no extras), and the web package pins the core."""
    core, web = (recipes[name]["requirements"]["run"] for name in ("climpact", "climpact-web"))
    names = [{line.split()[0] for line in run} for run in (core, web)]
    assert {"python", "xclim", "dask-core", "netcdf4", "matplotlib-base"} <= names[0]
    assert {"python", "django", "brotli-python", "climpact"} <= names[1]
    assert "psycopg" not in names[1]
    assert f"climpact =={climpact.__version__}" in web
    for name, found in zip(("climpact", "climpact-web"), names, strict=True):
        data = tomllib.loads((ROOT / "packages" / name / "pyproject.toml").read_text())
        assert len(found) >= len(data["project"]["dependencies"]) + 1, name


def test_the_conda_recipes_have_the_packages_details(recipes):
    for name, recipe in recipes.items():
        assert recipe["context"] == {"version": climpact.__version__, "python_min": "3.12"}
        assert recipe["package"]["name"] == name
        (entry,) = recipe["build"]["python"]["entry_points"]
        assert entry == f"{name} = {name.replace('-', '_')}.cli:main"
        assert recipe["about"]["license"] == "GPL-3.0-or-later"
