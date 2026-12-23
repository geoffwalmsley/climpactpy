from django.apps import AppConfig


class ExploreConfig(AppConfig):
    name = "climpact_web.explore"
    label = "explore"
    verbose_name = "Explore the world's stations"

    def ready(self) -> None:
        from climpact_web.explore import runners  # noqa: F401  registers its job
