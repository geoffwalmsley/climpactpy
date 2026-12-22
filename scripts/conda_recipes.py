"""Write the conda-forge recipes of both packages (#383, RELEASING.md).

    uv run python scripts/conda_recipes.py <output folder>
    uv run python scripts/conda_recipes.py <output folder> --dists dist

Writes `<output folder>/climpact/recipe.yaml` and `climpact-web/recipe.yaml` for the
version of the checkout, with the dependencies of each pyproject.toml, so a recipe cannot
drift from the package. The first form is for conda-forge/staged-recipes: the version must
be on PyPI, whose sdists it names with their SHA-256. `--dists` reads the sdists of a folder
instead (`uv build --all-packages --no-sources --sdist`), to try the recipes before a
release.

After conda-forge has accepted the packages, its bot updates them from PyPI. It proposes
changed dependencies, which need checking against what this script writes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tomllib
import urllib.request
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ("climpact", "climpact-web")
# conda-forge's name, where it is not PyPI's in lower case. The bare `dask` of PyPI is
# `dask-core`; `matplotlib-base` leaves out the Qt windows.
CONDA_NAMES = {"dask": "dask-core", "matplotlib": "matplotlib-base", "brotli": "brotli-python"}
# conda has no extras: climpact has what its optional features need. Postgres is for a
# hosted site, which uses the container image.
LEFT_OUT_EXTRAS = {"climpact-web": {"postgres"}}

RECIPE = """\
schema_version: 1

context:
  version: "{version}"
  python_min: "{python_min}"

package:
  name: {name}
  version: ${{{{ version }}}}

source:
{source}

build:
  number: 0
  noarch: python
  script: ${{{{ PYTHON }}}} -m pip install . -vv --no-deps --no-build-isolation
  python:
    entry_points:
      - {script}

requirements:
  host:
    - python ${{{{ python_min }}}}.*
    - {build}
    - pip
  run:
    - python >=${{{{ python_min }}}}
{run}

tests:
  - python:
      imports:
        - {module}
      pip_check: true
      python_version:
        - ${{{{ python_min }}}}.*
        - "*"
  - script:
{commands}

about:
  homepage: {repository}
  repository: {repository}
  documentation: {documentation}
  license: {license}
  license_file: LICENSE
  summary: "{summary}"

extra:
  recipe-maintainers:
    - geoffwalmsley
"""

COMMANDS = {
    "climpact": ["climpact --version", "climpact run --help"],
    "climpact-web": ["climpact-web --version", "climpact-web --help"],
}


def project(name: str) -> dict:
    return tomllib.loads((ROOT / "packages" / name / "pyproject.toml").read_text())


def version_of(name: str) -> str:
    module = name.replace("-", "_")
    text = (ROOT / "packages" / name / "src" / module / "__init__.py").read_text()
    return re.search(r'^__version__ = "([^"]+)"$', text, re.MULTILINE)[1]


def conda_requirement(text: str) -> str:
    """`netCDF4>=1.7` -> `netcdf4 >=1.7`; `climpact[plots]==0.2.0` -> `climpact ==0.2.0`."""
    requirement = Requirement(text)
    name = requirement.name.lower()
    # In the order written: packaging does not keep it.
    limits = re.sub(r"\s", "", re.sub(r"^[\w.-]+(\[[^]]*\])?", "", text.strip()))
    return f"{CONDA_NAMES.get(name, name)} {limits}".strip()


def run_requirements(name: str) -> list[str]:
    data = project(name)["project"]
    texts = list(data["dependencies"])
    for extra, more in data.get("optional-dependencies", {}).items():
        if extra not in LEFT_OUT_EXTRAS.get(name, set()):
            texts += more
    return sorted(dict.fromkeys(conda_requirement(t) for t in texts))


def pypi_source(name: str, version: str) -> str:
    file_name = f"{name.replace('-', '_')}-{version}.tar.gz"
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json") as answer:
        files = {f["filename"]: f["digests"]["sha256"] for f in json.load(answer)["urls"]}
    url = f"https://pypi.org/packages/source/{name[0]}/{name}/{file_name}"
    return f"  url: {url.replace(version, '${{ version }}')}\n  sha256: {files[file_name]}"


def local_source(name: str, version: str, dists: Path) -> str:
    path = (dists / f"{name.replace('-', '_')}-{version}.tar.gz").resolve()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return f"  url: {path.as_uri()}\n  sha256: {digest}"


def recipe(name: str, source: str) -> str:
    data = project(name)
    about = data["project"]
    (command, target), *_rest = about["scripts"].items()

    def items(values: list[str], indent: int) -> str:
        return "\n".join(f"{' ' * indent}- {value}" for value in values)

    return RECIPE.format(
        name=name,
        version=version_of(name),
        python_min=about["requires-python"].removeprefix(">="),
        source=source,
        script=f"{command} = {target}",
        build=conda_requirement(data["build-system"]["requires"][0]),
        run=items(run_requirements(name), 4),
        module=name.replace("-", "_"),
        commands=items(COMMANDS[name], 6),
        repository=about["urls"]["Repository"],
        documentation=about["urls"]["Technical notes"],
        license=about["license"],
        summary=about["description"],
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("out", type=Path)
    parser.add_argument("--dists", type=Path, help="a folder of sdists, instead of PyPI's")
    args = parser.parse_args()
    for name in PACKAGES:
        version = version_of(name)
        source = (
            local_source(name, version, args.dists) if args.dists else pypi_source(name, version)
        )
        path = args.out / name / "recipe.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(recipe(name, source))
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
