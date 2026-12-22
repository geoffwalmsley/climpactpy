"""The help as documentation for search engines (#319, the HelpFlow board).

Every help page has a unique title (its template's), a description (``page_meta``) and,
in hosted mode, a canonical link built from ``CLIMPACT_WEB_PUBLIC_URL`` (else the
request's origin). The help's search, its section pages (the drawer's) and a filtered
index list are ``noindex``, the filtered list with a canonical link to the plain one.
``/sitemap.xml`` lists every indexable help page and ``/robots.txt`` keeps crawlers out of
the workspaces, jobs, uploads and gridded runs.

Only the hosted site is indexed: local mode (``climpact-web`` on someone's computer) sends
``noindex`` on every page (``core.context_processors.site``), serves no sitemap and a
``robots.txt`` that disallows everything.

**Languages** (#385). Each released language has its own address, ``/help/…`` in English and
``/es/help/…`` in Spanish. A page names its translations (``hreflang``), in its head and in
the sitemap. A guide that is not translated is shown in English at the translated address,
which is then left out of the sitemap and has the English page as its canonical address. A
language in preview (``CLIMPACT_WEB_PREVIEW_LANGUAGES``) is ``noindex``.
"""

from __future__ import annotations

from django.conf import settings
from django.http import Http404, HttpResponse
from django.urls import reverse, translate_url
from django.utils.html import escape
from django.utils.translation import get_language, override
from django.views.decorators.http import require_safe

# The private areas: workspaces and their stations and batches, jobs, uploads, gridded runs.
DISALLOWED = ("/station/", "/batch/", "/w/", "/jobs/", "/gridded/", "/help/search/")


def absolute(request, path: str) -> str:
    if settings.PUBLIC_URL:
        return settings.PUBLIC_URL + path
    return request.build_absolute_uri(path)


def released() -> list[str]:
    return [code for code, _name in settings.RELEASED_LANGUAGES]


def alternates(request, path: str, languages: list[str]) -> list[dict]:
    """The page at ``path`` (an address in the current language) in each of ``languages``,
    and for readers of any other (``x-default``: English); empty with one language."""
    if len(languages) < 2:
        return []
    pages = [
        {"lang": code, "url": absolute(request, translate_url(path, code))} for code in languages
    ]
    return [*pages, {"lang": "x-default", "url": pages[0]["url"]}]


def page_meta(
    request,
    description: str,
    *,
    index: bool = True,
    canonical: str | None = None,
    guide: str | None = None,
):
    """The ``page_meta`` of a help page: its description, whether search engines may index
    it, and (hosted mode) its canonical address, ``canonical`` or the page's own path, and
    its translations. ``guide`` is the Markdown page shown, which may not be translated."""
    from climpact_web.help.guides import translations

    language = get_language()
    if language not in released():
        index = False
    meta = {"description": " ".join(str(description).split()), "noindex": not index}
    if not settings.IS_HOSTED:
        return meta
    languages = translations(guide) if guide else released()
    if index and language not in languages:
        canonical = translate_url(request.path, settings.LANGUAGE_CODE)
    elif index and not canonical:
        meta["alternates"] = alternates(request, request.path, languages)
    if index or canonical:
        meta["canonical"] = absolute(request, canonical or request.path)
    return meta


def help_pages() -> list[tuple[str, list[str]]]:
    """Every indexable help page, as its English address and the released languages it is in,
    in the order of the help's contents."""
    from climpact_web.help.contents import REFERENCE
    from climpact_web.help.guides import (
        ERROR_PREFIX,
        ERRORS,
        GUIDE_ORDER,
        REFERENCE_GUIDES,
        guide_url,
        translations,
    )
    from climpact_web.help.indices import catalogue
    from climpact_web.help.reference import index_url

    with override(settings.LANGUAGE_CODE):
        written = {
            guide_url(slug): translations(slug) for slug in (*GUIDE_ORDER, *REFERENCE_GUIDES)
        }
        urls = [reverse("help:index")]
        urls += [guide_url(slug) for slug in GUIDE_ORDER]
        for item in REFERENCE:
            urls.append(item.url)
            if item.key == "index-reference":
                urls += [index_url(info) for info in catalogue()]
            urls += [child.url for child in item.children]
        urls.append(reverse("help:errors"))
        urls += [guide_url(ERROR_PREFIX + slug) for slug in ERRORS]
        urls.append(reverse("help:topics"))
        return [(url, written.get(url, released())) for url in urls if url]


def help_urls() -> list[str]:
    """The English address of every indexable help page."""
    return [url for url, _languages in help_pages()]


@require_safe
def sitemap(request):
    if not settings.IS_HOSTED:
        raise Http404
    entries = []
    with override(settings.LANGUAGE_CODE):
        for url, languages in help_pages():
            pages = alternates(request, url, languages)
            links = "".join(
                f'<xhtml:link rel="alternate" hreflang="{p["lang"]}" href="{escape(p["url"])}"/>'
                for p in pages
            )
            # One entry for each translation, each with the links to all of them.
            for page in pages[:-1] or [{"url": absolute(request, url)}]:
                entries.append(f"<url><loc>{escape(page['url'])}</loc>{links}</url>")
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        f'xmlns:xhtml="http://www.w3.org/1999/xhtml">{"".join(entries)}</urlset>\n'
    )
    return HttpResponse(body, content_type="application/xml")


@require_safe
def robots(request):
    if not settings.IS_HOSTED:
        return HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")
    others = [code for code in released() if code != settings.LANGUAGE_CODE]
    lines = ["User-agent: *", "Allow: /help/"]
    lines += [f"Disallow: {path}" for path in DISALLOWED]
    lines += [f"Disallow: /{code}/help/search/" for code in others]
    lines += ["", f"Sitemap: {absolute(request, '/sitemap.xml')}", ""]
    return HttpResponse("\n".join(lines), content_type="text/plain")
