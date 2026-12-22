"""Message catalogues (``locale/<language>/LC_MESSAGES/django.po``) and translated guides:
how complete and how current each translation is (docs/translating.md, #385).

Used by the ``translationstatus`` and ``pseudolanguage`` commands and by the tests. The
``.po`` reader and the ``.mo`` writer are small and need no GNU gettext.
"""

from __future__ import annotations

import ast
import gettext
import hashlib
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

PACKAGE = Path(__file__).parents[1]
LOCALE = PACKAGE / "locale"
GUIDES = PACKAGE / "help" / "guides"

# What a new language has before it is released: the interface but the gridded pages, and
# these guides. The rest falls back to English, with a notice on the guides.
FIRST_GUIDES = (
    "station-file",
    "format-station-file",
    "quality-control",
    "indices",
    "base-period",
    "trends",
)
LATER_AREAS = ("gridded/",)

Key = tuple[str | None, str, str | None]  # context, message id, plural id

_KEYWORD = re.compile(r"^(msgctxt|msgid|msgid_plural|msgstr(?:\[\d+\])?)\s+(\".*\")\s*$")
_CONTINUATION = re.compile(r'^(".*")\s*$')
# %(name)s, %s, %d and {name}: what a translation must keep. "%%" is a per cent sign.
PLACEHOLDER = re.compile(r"%%|%\(\w+\)[#0\- +]?[\d.]*[a-zA-Z]|%[sdrf]|\{\w*\}")


@dataclass
class Entry:
    key: Key
    texts: list[str]  # msgstr, or msgstr[0], [1], ...
    files: list[str] = field(default_factory=list)
    fuzzy: bool = False

    @property
    def translated(self) -> bool:
        return not self.fuzzy and bool(self.texts) and all(self.texts)

    @property
    def words(self) -> int:
        return len(self.key[1].split())

    @property
    def first(self) -> bool:
        """Whether it is in the first slice of a translation."""
        return not self.files or any(not f.startswith(LATER_AREAS) for f in self.files)


def read_po(text: str) -> tuple[str, dict[Key, Entry]]:
    """The header and the entries of a ``.po`` file, without the obsolete (``#~``) ones."""
    header, entries = "", {}
    for block in re.split(r"\n\s*\n", text):
        fields: dict[str, str] = {}
        files, fuzzy, name = [], False, None
        for line in block.splitlines():
            if line.startswith("#:"):
                files += [item.rsplit(":", 1)[0] for item in line[2:].split()]
            elif line.startswith("#,"):
                fuzzy = "fuzzy" in line
            elif match := _KEYWORD.match(line):
                name = match[1]
                fields[name] = ast.literal_eval(match[2])
            elif (match := _CONTINUATION.match(line)) and name:
                fields[name] += ast.literal_eval(match[1])
        if "msgid" not in fields:
            continue
        texts = [v for k, v in sorted(fields.items()) if k.startswith("msgstr")]
        if not fields["msgid"]:
            header = texts[0] if texts else ""
            continue
        key = (fields.get("msgctxt"), fields["msgid"], fields.get("msgid_plural"))
        entries[key] = Entry(key, texts, files, fuzzy)
    return header, entries


def write_mo(path: Path, header: str, entries: dict[Key, Entry]) -> None:
    """The compiled catalogue of the translated ``entries``, as ``msgfmt`` writes it."""
    pairs = {"": header}
    for (context, text, plural), entry in entries.items():
        if entry.translated:
            ident = text if context is None else f"{context}\x04{text}"
            pairs[ident if plural is None else f"{ident}\0{plural}"] = "\0".join(entry.texts)
    items = sorted((k.encode(), v.encode()) for k, v in pairs.items())
    start = 7 * 4 + 16 * len(items)
    idents = b"".join(k + b"\0" for k, _ in items)
    texts = b"".join(v + b"\0" for _, v in items)
    tables: tuple[list[int], list[int]] = ([], [])
    offsets = [start, start + len(idents)]
    for item in items:
        for i, value in enumerate(item):
            tables[i].extend((len(value), offsets[i]))
            offsets[i] += len(value) + 1
    head = (0x950412DE, 0, len(items), 7 * 4, 7 * 4 + 8 * len(items), 0, start)
    numbers = (*head, *tables[0], *tables[1])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack(f"<{len(numbers)}I", *numbers) + idents + texts)


def _compiled(path: Path) -> dict:
    with path.open("rb") as f:
        return gettext.GNUTranslations(f)._catalog


def english() -> dict[Key, Entry]:
    return read_po((LOCALE / "en" / "LC_MESSAGES" / "django.po").read_text(encoding="utf-8"))[1]


def guide_slugs() -> list[str]:
    return sorted(p.stem for p in (GUIDES / "en").glob("*.md"))


def source_of(slug: str) -> str:
    """What a translated guide records as ``source:``, to tell when the English changes."""
    return hashlib.sha256((GUIDES / "en" / f"{slug}.md").read_bytes()).hexdigest()[:12]


def languages() -> list[str]:
    """The languages with a catalogue or guides, but for English and the test language."""
    found = {p.name.lower().replace("_", "-") for p in LOCALE.iterdir() if p.is_dir()}
    found |= {p.name for p in GUIDES.iterdir() if p.is_dir()}
    return sorted(found - {"en", settings.PSEUDO_LANGUAGE})


def locale_name(language: str) -> str:
    """``pt-br`` -> ``pt_BR``, the folder's name."""
    base, _, region = language.partition("-")
    return f"{base}_{region.upper()}" if region else base


@dataclass
class Status:
    """How much of a language is translated. ``problems`` are mistakes, which fail CI; what
    is not translated yet is not one."""

    language: str
    messages: dict[bool, tuple[int, int]]  # first slice or not -> translated, all
    guides: dict[bool, tuple[int, int]]
    missing_guides: list[str]
    outdated_guides: list[str]
    problems: list[str]


def status(language: str) -> Status:
    source = english()
    folder = LOCALE / locale_name(language) / "LC_MESSAGES"
    po, mo = folder / "django.po", folder / "django.mo"
    entries: dict[Key, Entry] = {}
    problems = []
    if po.is_file():
        header, entries = read_po(po.read_text(encoding="utf-8"))
        problems += _placeholder_problems(entries)
        problems += _compiled_problems(mo, header, entries)
    messages = {}
    for first in (True, False):
        keys = [k for k, e in source.items() if e.first is first]
        messages[first] = (sum(k in entries and entries[k].translated for k in keys), len(keys))

    missing, outdated = [], []
    slugs = guide_slugs()
    for slug in slugs:
        path = GUIDES / language / f"{slug}.md"
        if not path.is_file():
            missing.append(slug)
            continue
        recorded = re.search(r"^source:\s*(\w+)\s*$", path.read_text(encoding="utf-8"), re.M)
        if recorded is None:
            problems.append(f"guide {slug}: no 'source:' line ({source_of(slug)})")
        elif recorded[1] != source_of(slug):
            outdated.append(slug)
    guides = {}
    for first in (True, False):
        part = [s for s in slugs if (s in FIRST_GUIDES) is first]
        guides[first] = (sum(s not in missing for s in part), len(part))
    return Status(language, messages, guides, missing, outdated, problems)


def _placeholder_problems(entries: dict[Key, Entry]) -> list[str]:
    """Translations that do not keep the message's placeholders: Python and Django would
    stop, or show the wrong value. A plural form may leave out one that is only a number."""
    out = []
    for (_context, text, plural), entry in entries.items():
        if not entry.translated:
            continue
        wanted = set(PLACEHOLDER.findall(plural or text))
        for translated in entry.texts:
            found = set(PLACEHOLDER.findall(translated))
            lost = set() if plural else wanted - found
            if (found - wanted - {"%%"}) or (lost - {"%%"}):
                out.append(f"message {text[:60]!r}: placeholders differ in {translated[:60]!r}")
    return out


def _compiled_problems(mo: Path, header: str, entries: dict[Key, Entry]) -> list[str]:
    if not mo.is_file():
        return [f"{mo.name} is missing: run compilemessages"]
    fresh = mo.with_name(".check.mo")
    try:
        write_mo(fresh, header, entries)
        same = _compiled(fresh) == _compiled(mo)
    finally:
        fresh.unlink(missing_ok=True)
    return [] if same else [f"{mo.name} is older than django.po: run compilemessages"]
