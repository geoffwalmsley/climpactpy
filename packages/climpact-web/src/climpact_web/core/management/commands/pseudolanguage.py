"""``climpact-web manage pseudolanguage``: make the test language ``en-xa``."""

import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from climpact_web.core import catalogues

ACCENTS = str.maketrans(
    "AaBbCcDdEeFfGgHhIiJjKkLlMmNnOoPpRrSsTtUuVvWwYyZz",
    "ÅåƁƀÇçÐðÉéƑƒĜĝĤĥÎîĴĵĶķĻļṀṁÑñÖöÞþŔŕŠšŢţÛûṼṽŴŵÝýŽž",
)
# Left as written: placeholders, HTML tags and entities, and what looks like code.
KEPT = re.compile(rf"({catalogues.PLACEHOLDER.pattern}|<[^>]*>|&\w+;|\n)")
LONGER = 0.3  # Spanish, French and Portuguese run about this much longer than English


def pseudo(text: str) -> str:
    """``Save`` -> ``[Šåṽé ~]``: accented, about 30% longer, and bracketed, so that text
    cut off at the end shows."""
    parts = KEPT.split(text)
    out = "".join(p if i % 2 else p.translate(ACCENTS) for i, p in enumerate(parts))
    extra = max(1, round(LONGER * sum(len(p) for p in parts[::2])))
    pad = " ".join("~" * min(8, extra - i) for i in range(0, extra, 9))
    body = out.rstrip("\n")
    return f"[{body} {pad}]" + "\n" * (len(out) - len(body))


class Command(BaseCommand):
    help = (
        "Make the test language (en-xa) from the English messages: accented and about 30% "
        "longer, to find text the translation misses and layouts too tight for other "
        "languages. Use it with CLIMPACT_WEB_PREVIEW_LANGUAGES=en-xa. Not committed."
    )

    def add_arguments(self, parser):
        parser.add_argument("--out", type=Path, default=catalogues.LOCALE, help="locale folder")

    def handle(self, *args, out, **options):
        entries = {
            key: catalogues.Entry(key, [pseudo(t) for t in key[1:] if t is not None])
            for key in catalogues.english()
        }
        header = (
            "Content-Type: text/plain; charset=UTF-8\nPlural-Forms: nplurals=2; plural=n != 1;\n"
        )
        name = catalogues.locale_name(settings.PSEUDO_LANGUAGE)
        path = out / name / "LC_MESSAGES" / "django.mo"
        catalogues.write_mo(path, header, entries)
        self.stdout.write(f"Wrote {len(entries):,} messages to {path}")
