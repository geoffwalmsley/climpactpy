from django.apps import AppConfig


class StationsConfig(AppConfig):
    name = "climpact_web.stations"
    label = "stations"
    verbose_name = "Stations and workspaces"

    def ready(self) -> None:
        from climpact_web.jobs.registry import DOWNLOADED, FINISHED
        from climpact_web.jobs.retention import register_keeper, register_purger
        from climpact_web.stations import usage
        from climpact_web.stations.retention import kept_jobs, purge_expired_workspaces

        register_purger(purge_expired_workspaces)
        register_keeper(kept_jobs)
        FINISHED.append(usage.calculated)  # the hosted site's weekly totals (#379)
        DOWNLOADED.append(usage.job_file_downloaded)
