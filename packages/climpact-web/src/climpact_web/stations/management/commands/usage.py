"""``climpact-web manage usage``: what the hosted site has counted, week by week (#379)."""

import csv

from django.conf import settings
from django.core.management.base import BaseCommand

from climpact_web.stations import usage
from climpact_web.stations.models import UsageCount

FEWEST = 5  # a smaller count is not given, so that nobody can be picked out


class Command(BaseCommand):
    help = (
        "Print the hosted site's weekly totals (CLIMPACT_WEB_USAGE_COUNTS). A count under "
        f'{FEWEST} is printed as "< {FEWEST}"; a week or measure without a line had none.'
    )

    def add_arguments(self, parser):
        parser.add_argument("--csv", action="store_true", help="print CSV instead of a table")

    def handle(self, *args, **options):
        if not settings.IS_HOSTED:  # not a query, as nothing is counted
            self.stderr.write("Nothing is counted on your own computer.")
            return
        if not usage.enabled():
            self.stderr.write("Counting is off (CLIMPACT_WEB_USAGE_COUNTS).")
        order = list(usage.MEASURES)
        rows = [
            (
                f"{r.week:%G-W%V}",
                usage.MEASURES[r.measure],
                r.problem,
                str(r.count) if r.count >= FEWEST else f"< {FEWEST}",
            )
            for r in sorted(
                UsageCount.objects.filter(measure__in=order, count__gt=0),
                key=lambda r: (r.week, order.index(r.measure), r.problem),
            )
        ]
        header = ("Week", "Measure", "Problem", "Count")
        if options["csv"]:
            csv.writer(self.stdout, lineterminator="\n").writerows([header, *rows])
            return
        if not rows:
            self.stdout.write("Nothing has been counted yet.")
            return
        widths = [max(map(len, column)) for column in zip(header, *rows, strict=True)]
        for *left, count in (header, *rows):
            cells = [cell.ljust(width) for cell, width in zip(left, widths, strict=False)]
            self.stdout.write("  ".join([*cells, count.rjust(widths[-1])]))
