"""``climpact-web manage translationstatus``: how complete each translation is."""

from django.core.management.base import BaseCommand

from climpact_web.core import catalogues


def _share(done: int, total: int) -> str:
    return f"{done:,} of {total:,} ({100 * done // total if total else 100}%)"


class Command(BaseCommand):
    help = (
        "Report how much of each language is translated, as Markdown: the messages and the "
        "guides of the first slice and of the rest, and the guides whose English has changed. "
        "Exits 1 only for a mistake (a lost placeholder, a django.mo older than its django.po), "
        "not for what is not translated yet. See docs/translating.md."
    )

    def handle(self, *args, **options):
        source = catalogues.english()
        first = [e for e in source.values() if e.first]
        guides = catalogues.guide_slugs()
        self.stdout.write("## Translations\n")
        self.stdout.write(
            f"English has {len(source):,} messages and {len(guides)} guides. The first slice is "
            f"{len(first):,} messages ({sum(e.words for e in first):,} words) and "
            f"{len(catalogues.FIRST_GUIDES)} guides.\n"
        )
        found = [catalogues.status(language) for language in catalogues.languages()]
        if not found:
            self.stdout.write("No translation has been started.")
            return
        self.stdout.write(
            "| Language | First slice: messages | guides | The rest: messages | guides | "
            "Guides to update |\n| --- | --- | --- | --- | --- | --- |"
        )
        for s in found:
            cells = [
                s.language,
                _share(*s.messages[True]),
                _share(*s.guides[True]),
                _share(*s.messages[False]),
                _share(*s.guides[False]),
                ", ".join(s.outdated_guides) or "none",
            ]
            self.stdout.write(f"| {' | '.join(cells)} |")
        problems = [f"- {s.language}: {p}" for s in found for p in s.problems]
        if problems:
            self.stdout.write("\n### To fix\n\n" + "\n".join(problems))
            raise SystemExit(1)
