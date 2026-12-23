"""Climpact for Python: indices of daily climate extremes, a port of Climpact for R.

The public API, on one page: https://github.com/geoffwalmsley/climpactpy/blob/main/docs/python.md
"""

from importlib import import_module as _import_module

__version__ = "0.3.0"

# Register the climdex missing-data method with xclim.
from climpact import missing as _missing  # noqa: E402, F401

# The public API (#384): name -> its module. Loaded on first use, so the command line and
# the web app don't import what they don't need.
_PUBLIC = {
    "calculate": "api",
    "Results": "api",
    "IndexParams": "config",
    "CustomIndex": "config",
    "Season": "config",
    "QCParams": "config",
    "ModuleSelection": "modules",
    "IndexModule": "modules",
    "StationRun": "station",
    "FileFormat": "io.output_files",
    "with_file_format": "io.output_files",
    "sen_trend": "trends",
    "mann_kendall_p": "trends",
}
__all__ = ["__version__", *_PUBLIC]


def __getattr__(name: str):
    if name not in _PUBLIC:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(_import_module(f"climpact.{_PUBLIC[name]}"), name)


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
