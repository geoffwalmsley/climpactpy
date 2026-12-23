from django.conf import settings

import climpact_web
from climpact_web.core.navigation import (
    destination,
    index_reference_current,
    index_reference_url,
    nav_items,
    page_help,
)


def site(request):
    """Values every page template uses."""
    upload = destination("station").url
    return {
        # "Upload your data" at the end of the header (#475): everywhere but on Add stations,
        # where it would lead to the page itself.
        "header_upload_url": upload if request.path != upload else None,
        "climpact_web_version": climpact_web.__version__,
        "show_language_switcher": len(settings.LANGUAGES) > 1,
        "is_hosted": settings.IS_HOSTED,
        # Only the hosted site is for search engines (#319): local mode sends noindex.
        "robots_noindex": not settings.IS_HOSTED,
        "nav_items": nav_items(request),
        "page_help": page_help(request),
        "index_reference_url": index_reference_url(),
        "index_reference_current": index_reference_current(request),
    }
