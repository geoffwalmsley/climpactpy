"""A release's archive on Zenodo, ``scripts/zenodo.py`` (#378, RELEASING.md), against a
stand-in for Zenodo's deposit API."""

import hashlib
import importlib.util
import io
import subprocess
import tarfile
import urllib.error
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("zenodo", ROOT / "scripts" / "zenodo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def citation():
    return yaml.safe_load((ROOT / "CITATION.cff").read_text())


@pytest.fixture
def zenodo(script):
    """Zenodo with the owner's uploads in memory, answering as developers.zenodo.org says."""

    class Fake(script.Zenodo):
        def __init__(self):
            super().__init__("token")
            self.depositions, self.calls, self.damage = {}, [], False

        def add(self, details, concept=None, files=()):
            number = 100 + len(self.depositions)
            self.depositions[number] = {
                "id": number,
                "conceptrecid": str(concept or number - 50),
                "submitted": False,
                "metadata": details,
                "files": [{"id": f"f{number}", "filename": name} for name in files],
                "links": {
                    "bucket": f"{self.api}/files/{number}",
                    "html": f"https://zenodo.org/deposit/{number}",
                },
            }
            return self.depositions[number]

        def call(self, method, url, body=None):
            path = url.removeprefix(self.api)
            self.calls.append((method, path))
            parts = path.strip("/").split("/")
            if parts[0] == "files":
                deposition = self.depositions[int(parts[1])]
                assert not deposition["submitted"]
                deposition["files"].append({"id": "new", "filename": parts[2]})
                stored = body[:-1] if self.damage else body
                return {"checksum": f"md5:{hashlib.md5(stored).hexdigest()}"}
            if path.startswith("/deposit/depositions?"):
                return [d | {"files": []} for d in self.depositions.values()]  # as Zenodo does
            if path == "/deposit/depositions":
                return self.add(body["metadata"])
            deposition = self.depositions[int(parts[2])]
            match method, parts[3:]:
                case "GET", []:
                    return deposition
                case "PUT", []:
                    deposition["metadata"] = body["metadata"]
                case "DELETE", ["files", file]:
                    deposition["files"] = [f for f in deposition["files"] if f["id"] != file]
                case "POST", ["actions", "publish"]:
                    deposition["submitted"] = True
                    deposition["doi"] = f"10.5281/zenodo.{deposition['id']}"
                    return deposition
                case "POST", ["actions", "newversion"]:
                    concept = deposition["conceptrecid"]
                    drafts = [
                        d
                        for d in self.depositions.values()
                        if d["conceptrecid"] == concept and not d["submitted"]
                    ]
                    names = [f["filename"] for f in deposition["files"]]
                    draft = (drafts or [self.add(deposition["metadata"], concept, names)])[0]
                    link = f"{self.api}/deposit/depositions/{draft['id']}"
                    return deposition | {"links": deposition["links"] | {"latest_draft": link}}
                case _:
                    raise AssertionError(f"unexpected {method} {path}")

    return Fake()


def details(script, citation, version):
    return script.metadata(citation | {"version": version}, f"v{version}")


def names(deposition):
    return [file["filename"] for file in deposition["files"]]


def test_the_metadata_comes_from_citation_cff(script, citation):
    author = {"family-names": "Doe", "given-names": "Jo", "affiliation": "Somewhere"}
    author["orcid"] = "https://orcid.org/0000-0002-1825-0097"
    found = script.metadata(citation | {"authors": [author]}, "v1.2.3")
    assert found["title"] == "Climpact for Python" and found["upload_type"] == "software"
    assert found["license"] == "gpl-3.0-or-later" and found["access_right"] == "open"
    assert found["version"] == citation["version"]
    assert found["publication_date"] == str(citation["date-released"])
    assert found["creators"] == [
        {"name": "Doe, Jo", "affiliation": "Somewhere", "orcid": "0000-0002-1825-0097"}
    ]
    assert found["custom"]["code:codeRepository"] == citation["repository-code"]
    related = {item["identifier"]: item["relation"] for item in found["related_identifiers"]}
    assert related[f"{citation['repository-code']}/tree/v1.2.3"] == "isSupplementTo"
    assert related["https://github.com/ARCCSS-extremes/climpact"] == "isDerivedFrom"
    assert related["10.1002/wcc.147"] == "references"


def test_the_author_has_an_orcid_id(script, citation):
    (author,) = script.metadata(citation, "v1.2.3")["creators"]
    assert author == {"name": "Walmsley, Geoff", "orcid": "0009-0002-6355-3385"}


def test_the_archive_leaves_out_the_data_with_other_terms(script):
    """The excluded paths still exist (a renamed one would slip in), and are not in it."""
    for path in script.NOT_ARCHIVED:
        assert subprocess.run(
            ["git", "ls-files", path], cwd=ROOT, capture_output=True, check=True
        ).stdout, path
    name, content = script.archive("HEAD")
    assert name == "climpactpy-HEAD.tar.gz"
    with tarfile.open(fileobj=io.BytesIO(content)) as tar:
        files = {n.removeprefix("climpactpy-HEAD/") for n in tar.getnames()}
    assert {"LICENSE", "CITATION.cff", "packages/climpact/pyproject.toml"} <= files
    assert not [f for f in files if f.startswith("reference") or "ghcn" in f and f.endswith("csv")]


def test_the_first_release_makes_the_record_and_the_next_a_new_version(script, citation, zenodo):
    first = script.deposit(zenodo, details(script, citation, "1.0.0"), "a-1.tar.gz", b"1", True)
    assert first["submitted"] and names(first) == ["a-1.tar.gz"]
    second = script.deposit(zenodo, details(script, citation, "1.1.0"), "a-2.tar.gz", b"2", True)
    assert second["id"] != first["id"] and second["conceptrecid"] == first["conceptrecid"]
    assert names(second) == ["a-2.tar.gz"]  # not the first version's file too
    assert second["metadata"]["version"] == "1.1.0"
    text = script.report(second, "1.1.0")
    assert f"https://doi.org/10.5281/zenodo.{second['id']}" in text
    assert f"https://doi.org/10.5281/zenodo.{first['conceptrecid']}" in text


def test_running_it_again_changes_nothing(script, citation, zenodo):
    args = (details(script, citation, "1.0.0"), "a.tar.gz", b"1", True)
    first = script.deposit(zenodo, *args)
    zenodo.calls.clear()
    assert script.deposit(zenodo, *args) == first
    assert {method for method, _ in zenodo.calls} == {"GET"}


@pytest.mark.parametrize("earlier", [False, True])
def test_a_draft_is_not_published_and_is_used_again(script, citation, zenodo, earlier):
    if earlier:
        script.deposit(zenodo, details(script, citation, "0.9.0"), "a-0.tar.gz", b"0", True)
    args = (details(script, citation, "1.0.0"), "a.tar.gz", b"1")
    script.deposit(zenodo, args[0], "left-over.tar.gz", b"1", False)
    draft = script.deposit(zenodo, *args, False)
    assert not draft["submitted"]
    assert "Not published" in script.report(draft, "1.0.0")
    count = len(zenodo.depositions)
    published = script.deposit(zenodo, *args, True)
    assert published["id"] == draft["id"] and len(zenodo.depositions) == count
    assert names(published) == ["a.tar.gz"]


def test_a_damaged_upload_is_not_published(script, citation, zenodo):
    zenodo.damage = True
    with pytest.raises(script.ZenodoError, match="damaged"):
        script.deposit(zenodo, details(script, citation, "1.0.0"), "a.tar.gz", b"12", True)
    assert not any(d["submitted"] for d in zenodo.depositions.values())


def test_the_token_goes_to_zenodo_only(script):
    with pytest.raises(script.ZenodoError, match="unexpected address"):
        script.Zenodo("token").call("GET", "https://zenodo.org.example.com/api/x")


@pytest.mark.parametrize(("method", "tries"), [("GET", 4), ("PUT", 4), ("POST", 1)])
def test_a_busy_zenodo_is_asked_again_except_to_act(script, monkeypatch, method, tries):
    """A POST may have worked although its answer was lost, so it is not repeated."""
    asked = []

    def busy(request, timeout):
        asked.append(request.get_method())
        raise urllib.error.HTTPError(request.full_url, 504, "", {}, io.BytesIO(b"busy"))

    monkeypatch.setattr(script.urllib.request, "urlopen", busy)
    monkeypatch.setattr(script.time, "sleep", lambda seconds: None)
    with pytest.raises(script.ZenodoError, match="HTTP 504"):
        script.Zenodo("token").call(method, "/deposit/depositions", {})
    assert asked == [method] * tries


@pytest.mark.parametrize("tag", ["v1.0.0rc1", "main", "1.0.0"])
def test_only_final_releases(script, tag, capsys):
    with pytest.raises(SystemExit):
        script.main([tag, "--publish"])
    assert "not the tag of a final release" in capsys.readouterr().err
