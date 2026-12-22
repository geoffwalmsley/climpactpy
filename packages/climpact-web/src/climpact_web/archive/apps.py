from django.apps import AppConfig


class ArchiveConfig(AppConfig):
    name = "climpact_web.archive"
    label = "archive"
    verbose_name = "Station records from NOAA"

    def ready(self) -> None:
        from climpact_web.archive import runners  # noqa: F401  registers its jobs
        from climpact_web.archive.cache import tidy
        from climpact_web.archive.service import refresh_list_if_due
        from climpact_web.jobs.registry import HOURLY
        from climpact_web.jobs.retention import register_purger

        register_purger(tidy)
        HOURLY.append(refresh_list_if_due)
