"""Archive a release on Zenodo, which gives it a DOI (#378, RELEASING.md > "Zenodo").

    ZENODO_TOKEN=... uv run python scripts/zenodo.py v0.4.0             # a draft, to look at
    ZENODO_TOKEN=... uv run python scripts/zenodo.py v0.4.0 --publish   # publish it
    uv run python scripts/zenodo.py v0.4.0 --dry-run out/               # no Zenodo: files only

release.yml runs it with --publish after PyPI has a final release; zenodo.yml runs it by hand
for any release tag. It uploads the source of the tag, climpactpy-X.Y.Z.tar.gz, without the
station records some countries keep for non-commercial use (NOT_ARCHIVED), described from
CITATION.cff. The first release makes the record; later ones are new versions of it, so one DOI
always leads to the latest. The record is found by its title among the token owner's uploads.

Safe to run again: a version already published is left alone, and an unfinished draft is
filled in again and used. Treat publishing as final: Zenodo keeps what it publishes.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
API = "https://zenodo.org/api"
NAME = "climpactpy"
# GHCN-Daily records and the R results made from them (reference/README.md > Licence): an
# archive under the GPL must not hold data that is not free to use commercially.
NOT_ARCHIVED = ("reference", "packages/climpact/tests/data/ghcn_oxford.csv")
RETRIES = (5, 20, 60)  # s to wait when Zenodo is busy or down for a moment
DERIVED_FROM = "https://github.com/ARCCSS-extremes/climpact"


class ZenodoError(Exception):
    """Zenodo refused a request, or an upload arrived damaged."""


class Zenodo:
    """The deposit API (https://developers.zenodo.org/), as the token's owner."""

    def __init__(self, token: str, api: str = API) -> None:
        self.token, self.api = token, api

    def call(self, method: str, url: str, body: dict | bytes | None = None):
        url = url if url.startswith("https://") else self.api + url
        if not url.startswith(self.api + "/"):  # the token goes to Zenodo only
            raise ZenodoError(f"unexpected address in Zenodo's answer: {url}")
        # Zenodo asks for a named client, and may block the default ones
        headers = {"Authorization": f"Bearer {self.token}", "User-Agent": "zenodo-release/1.0"}
        data = body
        if isinstance(body, dict):
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        elif body is not None:
            headers["Content-Type"] = "application/octet-stream"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        # A POST may have worked although its answer was lost: run the script again instead.
        waits = [] if method == "POST" else list(RETRIES)
        while True:
            try:
                with urllib.request.urlopen(request, timeout=300) as response:
                    answer = response.read()
                return json.loads(answer) if answer else None
            except urllib.error.HTTPError as error:
                if error.code in (429, 502, 503, 504) and waits:
                    time.sleep(waits.pop(0))
                    continue
                detail = error.read().decode(errors="replace")[:2000]
                raise ZenodoError(f"{method} {url}: HTTP {error.code}\n{detail}") from None

    def uploads(self, title: str) -> list[dict]:
        """Every upload of the token's owner with this title, all versions and drafts too.
        Zenodo's list has no files: ``get`` an upload for those."""
        found, page = [], 1
        while True:
            query = urllib.parse.urlencode({"all_versions": "true", "size": 100, "page": page})
            batch = self.call("GET", f"/deposit/depositions?{query}")
            found += [d for d in batch if d.get("metadata", {}).get("title") == title]
            if len(batch) < 100:
                return found
            page += 1

    def get(self, number: int) -> dict:
        return self.call("GET", f"/deposit/depositions/{number}")


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, stdout=subprocess.PIPE).stdout


def archive(tag: str) -> tuple[str, bytes]:
    """The file name and content of the tag's source archive, without NOT_ARCHIVED."""
    stem = f"{NAME}-{tag.removeprefix('v')}"
    paths = [".", *(f":(exclude){path}" for path in NOT_ARCHIVED)]
    content = git("archive", "--format=tar.gz", f"--prefix={stem}/", tag, "--", *paths)
    return f"{stem}.tar.gz", content


def citation_of(tag: str) -> dict:
    """This checkout's CITATION.cff (its authors may have gained an ORCID iD since) with the
    tag's version and release date."""
    tagged = yaml.safe_load(git("show", f"{tag}:CITATION.cff"))
    if f"v{tagged['version']}" != tag:
        raise SystemExit(f"{tag}'s CITATION.cff has version {tagged['version']}")
    citation = yaml.safe_load((ROOT / "CITATION.cff").read_text())
    return citation | {key: tagged[key] for key in ("version", "date-released")}


def creator(author: dict) -> dict:
    person = {"name": f"{author['family-names']}, {author['given-names']}"}
    if author.get("affiliation"):
        person["affiliation"] = author["affiliation"]
    if author.get("orcid"):
        person["orcid"] = author["orcid"].removeprefix("https://orcid.org/")
    return person


def metadata(citation: dict, tag: str) -> dict:
    """Zenodo's description of the release, from CITATION.cff."""
    repository = citation["repository-code"]
    link = f'<a href="{repository}">{repository}</a>'
    description = [
        html.escape(" ".join(citation["abstract"].split()))
        + " Not affiliated with or endorsed by WMO, ET-SCI or the authors of Climpact for R.",
        f"This archive is the source code of version {citation['version']} (git tag {tag}). It "
        "leaves out the station records and R results used to test it against Climpact for R, "
        "because some national weather services restrict the commercial use of their data. They "
        f"are in the project's repository: {link}",
        "Install it with <code>pip install climpact</code> for the command line and Python, or "
        "<code>pip install climpact-web</code> for the browser app as well.",
    ]
    related = [{"identifier": f"{repository}/tree/{tag}", "relation": "isSupplementTo"}]
    for work in citation.get("references", []):
        address = work.get("doi") or work["url"]
        relation = "isDerivedFrom" if address == DERIVED_FROM else "references"
        related.append({"identifier": address, "relation": relation})
    return {
        "upload_type": "software",
        "title": citation["title"],
        "version": str(citation["version"]),
        "publication_date": str(citation["date-released"]),
        "creators": [creator(author) for author in citation["authors"]],
        "description": "".join(f"<p>{text}</p>" for text in description),
        "access_right": "open",
        "license": citation["license"].lower(),
        "keywords": citation["keywords"],
        "language": "eng",
        "related_identifiers": related,
        # The form's "Software" section
        "custom": {
            "code:codeRepository": repository,
            "code:programmingLanguage": [{"id": "python"}],
            "code:developmentStatus": {"id": "active"},
        },
    }


def draft_for(zenodo: Zenodo, details: dict) -> tuple[dict, bool]:
    """The upload for this version, and whether it is published already: the version's own,
    the draft of a new version of the record, or for the first release a new record."""
    uploads = zenodo.uploads(details["title"])
    published = [u for u in uploads if u["submitted"]]
    for upload in published:
        if upload["metadata"].get("version") == details["version"]:
            return zenodo.get(upload["id"]), True
    if published:
        if len({u["conceptrecid"] for u in published}) > 1:
            raise ZenodoError("more than one record has this title: which one is not clear")
        latest = max(published, key=lambda u: int(u["id"]))
        answer = zenodo.call("POST", f"/deposit/depositions/{latest['id']}/actions/newversion")
        return zenodo.call("GET", answer["links"]["latest_draft"]), False
    if uploads:
        return zenodo.get(uploads[0]["id"]), False
    return zenodo.call("POST", "/deposit/depositions", {"metadata": details}), False


def deposit(zenodo: Zenodo, details: dict, name: str, content: bytes, publish: bool) -> dict:
    """The version on Zenodo, as a draft or published."""
    draft, done = draft_for(zenodo, details)
    if done:
        print(f"{details['version']} is on Zenodo already")
        return draft
    own = f"/deposit/depositions/{draft['id']}"
    for old in draft.get("files", []):  # a new version starts with the last one's files
        zenodo.call("DELETE", f"{own}/files/{old['id']}")
    zenodo.call("PUT", own, {"metadata": details})
    stored = zenodo.call("PUT", f"{draft['links']['bucket']}/{name}", content)
    checksum = f"md5:{hashlib.md5(content, usedforsecurity=False).hexdigest()}"
    if stored["checksum"] != checksum:
        raise ZenodoError(f"{name} arrived damaged: {stored['checksum']}, not {checksum}")
    if publish:
        return zenodo.call("POST", f"{own}/actions/publish")
    return zenodo.get(draft["id"])


def report(upload: dict, version: str) -> str:
    if not upload["submitted"]:
        page = upload["links"].get("html") or f"https://zenodo.org/deposit/{upload['id']}"
        return f"### Draft of {version} on Zenodo\n\nNot published. Look at it: {page}\n"
    lines = [f"### {version} on Zenodo", "", f"- This version: https://doi.org/{upload['doi']}"]
    concept = upload.get("conceptdoi") or f"10.5281/zenodo.{upload['conceptrecid']}"
    lines.append(f"- All versions: https://doi.org/{concept}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("tag", help="the release's tag, e.g. v0.4.0")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true", help="publish it, not only a draft")
    mode.add_argument("--dry-run", metavar="DIR", type=Path, help="write the files here instead")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"v\d+\.\d+\.\d+", args.tag):
        parser.error(f"{args.tag} is not the tag of a final release (vX.Y.Z)")
    details = metadata(citation_of(args.tag), args.tag)
    name, content = archive(args.tag)
    if args.dry_run:
        args.dry_run.mkdir(parents=True, exist_ok=True)
        (args.dry_run / name).write_bytes(content)
        (args.dry_run / "metadata.json").write_text(json.dumps(details, indent=2) + "\n")
        print(f"wrote {args.dry_run / name} ({len(content):,} bytes) and metadata.json")
        return 0
    token = os.environ.get("ZENODO_TOKEN", "").strip()
    if not token:
        parser.error("ZENODO_TOKEN is not set (RELEASING.md > Zenodo)")
    try:
        upload = deposit(Zenodo(token), details, name, content, args.publish)
    except (ZenodoError, urllib.error.URLError) as error:
        print(f"Zenodo: {error}", file=sys.stderr)
        return 1
    text = report(upload, details["version"])
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as file:
            file.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
