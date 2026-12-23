# Contributing

Thank you for looking. Reports of files that don't work and results that look wrong are as
useful as code. You don't need to know Python to send one.

## Reporting a problem

Open an [issue](https://github.com/geoffwalmsley/climpactpy/issues/new/choose) and choose the
form that fits. Issues are public, so **don't attach data you aren't allowed to share**: a
few lines with made-up values usually show the problem as well.

Report a security problem [privately](https://github.com/geoffwalmsley/climpactpy/security/advisories/new),
not in an issue. [SUPPORT.md](SUPPORT.md) says what answer to expect.

## Proposing an index or a feature

Open an "Idea" issue before writing code. Say what you would use it for and, for an index,
give its definition and a reference. There are two ways to add one:

- **In this project**, when it is an ET-SCI or ETCCDI index, or widely used in published
  work.
- **As a plugin**, a Python package of your own that adds quality checks, a homogeneity
  method or indices to `climpact`. It needs no change here, and you keep control of it.
  See [Modules and plugins](TECHNICAL.md#modules-and-plugins).

The files Climpact for R also writes must stay identical to R's. A change that alters them
needs a very good reason and a way to get R's result.

## Translating

The web app is in English only, and ready for a second language. Climate scientists who
write in Spanish, French or Portuguese are very welcome, to translate or to review:
[Translating the web app](docs/translating.md) says how.

## Setting up

You need Python 3.12 or later and [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/geoffwalmsley/climpactpy.git
cd climpactpy
uv sync
uv run climpact-web        # the web app, from your copy
```

The repository has two packages: the core in `packages/climpact` and the web app in
`packages/climpact-web`. The core never imports the web app.

## Checking your change

```sh
uv run ruff check . && uv run ruff format --check .
uv run pytest                      # everything, including the comparison with R
uv run pytest packages/climpact    # the core only
uv run pytest -m browser           # accessibility, if you changed a page (needs Chrome)
```

You don't need R: its reference outputs are in `reference/`. The test run ends with a
summary of how many of R's files are reproduced. Copy it into your pull request.

Two built files are committed and have to be rebuilt when their sources change:

- **The stylesheet**, after changing a template's classes or `core/tailwind/`:
  `scripts/fetch-tailwind.sh` once, then `scripts/build-css.sh`.
- **The message catalogue**, after changing text in the web app: `uv run climpact-web
  manage makemessages -l en --no-obsolete`, run in
  `packages/climpact-web/src/climpact_web` (needs GNU gettext).

## Sending a pull request

1. Work on a branch, on one issue at a time, and say `Closes #N` in the description.
2. Add a test that fails without your change.
3. Update [TECHNICAL.md](TECHNICAL.md) when you change how something is calculated, or add a
   difference from R. Add a line to [CHANGELOG.md](CHANGELOG.md).
4. For a change people can see, follow [DESIGN.md](DESIGN.md) and add a screenshot.
5. Keep each commit meaningful: pull requests are merged with their commits as they are.

CI runs the same checks on Python 3.12, 3.13, 3.14 and 3.15. The maintainer reviews and merges.

By contributing you agree that your work is released under the project's licence, the
[GNU GPL, version 3 or later](LICENSE).
