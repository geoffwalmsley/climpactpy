# Translating the web app

The web app is in English. Many of the people Climpact is for work in Spanish, French or
Portuguese, so the app is ready for a second language. This page says how a translation is
made, checked and released.

**A translation is released only after a climate scientist who speaks the language fluently
has read it in the running app.** Wrong terms ("base period", "heatwave", "significant")
mislead people who then publish the numbers. A machine translation can be a first draft; it
is not released unread.

## What is translated

| | First | Later |
| --- | --- | --- |
| Pages | Workspaces, stations, Quality, Indices, sector comparison, landing page, help frame | Gridded runs |
| Index names and definitions | All | |
| Guides | [Station file](../packages/climpact-web/src/climpact_web/help/guides/en/station-file.md), its [format](../packages/climpact-web/src/climpact_web/help/guides/en/format-station-file.md), [quality control](../packages/climpact-web/src/climpact_web/help/guides/en/quality-control.md), [indices](../packages/climpact-web/src/climpact_web/help/guides/en/indices.md), [base period](../packages/climpact-web/src/climpact_web/help/guides/en/base-period.md), [trends](../packages/climpact-web/src/climpact_web/help/guides/en/trends.md) | The rest, and `index-notes.md` |

What is not translated yet shows in English. A guide says so at the top.

These stay in English:

- **CSV files, `climpact_run.json` and the workspace file.** Other programs read them, and
  most are identical to Climpact R's.
- **The plots (PNG and PDF) and the PDF report.** The core makes them, and it has no
  translations. The interactive charts are translated.
- **The command line**, and the core's error messages the app does not know.
- **Index codes** (`TXx`, `CDD`), as in the literature in every language.

`uv run climpact-web manage translationstatus` counts the messages and words of each part.

## Making a translation

You need a copy of the project ([Contributing](../CONTRIBUTING.md#setting-up)) and GNU
gettext. The examples are for Spanish, `es`. Run them in
`packages/climpact-web/src/climpact_web`.

1. **Agree on the terms** in the [glossary](glossary.md) before translating, and add to it as
   you go.
2. **Make the catalogue:** `uv run climpact-web manage makemessages -l es --no-obsolete`. It
   writes `locale/es/LC_MESSAGES/django.po`. Translate it with [Poedit](https://poedit.net)
   or any editor.
3. **Translate the guides:** copy `help/guides/en/trends.md` to `help/guides/es/trends.md`.
   Keep the names in braces, such as `{#base-period}`, and links such as `guide:trends`.
   Add `source:` under `title:`, with the English file's fingerprint; `translationstatus`
   prints it if it is missing, and later says when the English text has changed.
4. **Compile:** `uv run climpact-web manage compilemessages -l es`. Commit `django.mo` with
   `django.po`: the package is built from the repository as it is.
5. **Look at it:** `CLIMPACT_WEB_PREVIEW_LANGUAGES=es uv run climpact-web`, then choose the
   language in the header.
6. **Check it:** `uv run climpact-web manage translationstatus`. It fails for a lost
   placeholder (`%(name)s`) or a `django.mo` older than its `django.po`.

A translation can be merged in parts. While its language is not released, only a
site started with `CLIMPACT_WEB_PREVIEW_LANGUAGES` offers it, and search engines are asked
not to list its pages.

Some things to know:

- Leave `%(name)s`, `{name}` and HTML tags as they are. `%%` is a per cent sign.
- In `index-notes.md`, keep the headings and `Read with care:` in English. The app
  looks for them.
- Plain, short sentences, as in the English. Address the reader the way your weather service
  does, and the same way throughout.
- Numbers and dates follow the language by themselves (`−0,22` in Spanish).

## Releasing a language

1. The first part of the table above is complete.
2. The reviewer reads the app with their own station, from Add stations to the sector
   comparison, at the width of a phone too, and the six guides. Their corrections are made.
3. They agree in the pull request, and say how they want to be named. Translators and
   reviewers are credited in the release notes and on the help's About page.
4. The language is added to `RELEASED_LANGUAGES` in `settings.py`. The switcher then appears
   for everybody, and the sitemap lists the translated help.

After that, a pull request that changes English text does not wait for its translation. The
CI run's summary shows what is missing or out of date, and it is brought up to date before a
release.

## The test language

`en-xa` is English with accents, about 30% longer: `[Šåṽé ~]`. It shows text that
translators never see and layouts too tight for other languages.

```sh
uv run climpact-web manage pseudolanguage
CLIMPACT_WEB_PREVIEW_LANGUAGES=en-xa uv run climpact-web
```
