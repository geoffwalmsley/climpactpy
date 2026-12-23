"""Settings for the local and hosted modes, read from the environment."""

import importlib.util
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured

import climpact_web

SETTINGS_FILE = Path(climpact_web.__file__).parent / "settings.py"

HOSTED = {
    "CLIMPACT_WEB_MODE": "hosted",
    "CLIMPACT_WEB_SECRET_KEY": "x" * 50,
    "CLIMPACT_WEB_ALLOWED_HOSTS": "climpact.example.org, www.climpact.example.org",
    "DATABASE_URL": "postgres://climpact:pw@db.example.org:5432/climpact",
    "CLIMPACT_WEB_STATIC_ROOT": "/srv/climpact-web/static",
}


@pytest.fixture
def load_settings(monkeypatch, tmp_path):
    """Run settings.py afresh, as a separate module, under the given environment."""

    def load(**env):
        for name in [*HOSTED, "CLIMPACT_WEB_DATA_DIR", "CLIMPACT_WEB_DEBUG"]:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("CLIMPACT_WEB_DATA_DIR", str(tmp_path / "data"))
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        spec = importlib.util.spec_from_file_location("settings_under_test", SETTINGS_FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    return load


def test_local_defaults(load_settings, tmp_path):
    s = load_settings()
    data = tmp_path / "data"
    assert s.MODE == "local" and not s.IS_HOSTED
    assert s.DEBUG is False
    assert s.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"
    assert s.DATABASES["default"]["NAME"] == data / "db.sqlite3"
    assert s.MEDIA_ROOT == data / "media"
    assert s.RUNS_DIR == data / "media" / "runs"
    assert s.ALLOWED_HOSTS == ["localhost", "127.0.0.1", "[::1]"]
    assert s.WHITENOISE_USE_FINDERS is True
    # Static files collected into the data folder by `climpact-web` (#82)
    assert s.STATIC_ROOT == data / "static"
    assert s.STORAGES["staticfiles"]["BACKEND"].endswith("storage.LocalStaticFilesStorage")
    assert s.SECRET_KEY
    assert not getattr(s, "SESSION_COOKIE_SECURE", False)
    # Reading the settings creates nothing
    assert not data.exists()


def test_local_reads_secret_key_file(load_settings, tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "secret_key").write_text("from-the-file\n")
    assert load_settings().SECRET_KEY == "from-the-file"


def test_hosted(load_settings):
    s = load_settings(**HOSTED)
    assert s.IS_HOSTED
    db = s.DATABASES["default"]
    assert db["ENGINE"] == "django.db.backends.postgresql"
    assert (db["HOST"], db["PORT"], db["NAME"], db["USER"]) == (
        "db.example.org",
        5432,
        "climpact",
        "climpact",
    )
    assert s.ALLOWED_HOSTS == ["climpact.example.org", "www.climpact.example.org"]
    assert s.SESSION_COOKIE_SECURE and s.CSRF_COOKIE_SECURE and s.SECURE_SSL_REDIRECT
    assert s.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")
    assert s.STORAGES["staticfiles"]["BACKEND"] == "climpact_web.core.storage.StaticFilesStorage"
    assert s.SECURE_HSTS_SECONDS == 0  # off unless the deployment sets it


def test_usage_counts(load_settings):
    """The weekly totals (#379) are off unless a hosted site turns them on."""
    assert load_settings(**HOSTED).USAGE_COUNTS is False
    assert load_settings(**HOSTED, CLIMPACT_WEB_USAGE_COUNTS="true").USAGE_COUNTS is True
    assert load_settings(CLIMPACT_WEB_USAGE_COUNTS="true").USAGE_COUNTS is False


def test_hosted_hsts(load_settings):
    """deploy/.env.example sets a year (#124); Django then sends includeSubDomains too."""
    s = load_settings(**HOSTED, CLIMPACT_WEB_HSTS_SECONDS="31536000")
    assert s.SECURE_HSTS_SECONDS == 31536000
    assert s.SECURE_HSTS_INCLUDE_SUBDOMAINS is True
    assert not getattr(s, "SECURE_HSTS_PRELOAD", False)


@pytest.mark.parametrize(
    "missing",
    [
        "CLIMPACT_WEB_SECRET_KEY",
        "CLIMPACT_WEB_ALLOWED_HOSTS",
        "DATABASE_URL",
        "CLIMPACT_WEB_STATIC_ROOT",
    ],
)
def test_hosted_requires(load_settings, missing):
    env = {k: v for k, v in HOSTED.items() if k != missing}
    with pytest.raises(ImproperlyConfigured, match=missing):
        load_settings(**env)


def test_bad_values(load_settings):
    with pytest.raises(ImproperlyConfigured, match="CLIMPACT_WEB_MODE"):
        load_settings(CLIMPACT_WEB_MODE="cloud")
    with pytest.raises(ImproperlyConfigured, match="CLIMPACT_WEB_DEBUG"):
        load_settings(CLIMPACT_WEB_DEBUG="maybe")


def test_upload_limit_setting(load_settings):
    s = load_settings(CLIMPACT_WEB_MAX_UPLOAD_MB="3")
    assert s.MAX_UPLOAD_BYTES == 3 * 1024 * 1024


def test_pattern_library_setting(load_settings):
    assert load_settings().PATTERN_LIBRARY is False
    assert load_settings(CLIMPACT_WEB_DEBUG="true").PATTERN_LIBRARY is True
    assert load_settings(CLIMPACT_WEB_PATTERN_LIBRARY="true").PATTERN_LIBRARY is True


def test_abuse_limit_settings(load_settings):
    """#125: Turnstile off without keys, the limits' defaults, and both keys or neither."""
    s = load_settings(**HOSTED)
    assert (s.TURNSTILE_SITE_KEY, s.TURNSTILE_SECRET_KEY) == ("", "")
    assert (s.MAX_ACTIVE_JOBS_PER_IP, s.MAX_DAILY_JOBS_PER_IP, s.MAX_QUEUED_JOBS) == (2, 50, 20)
    assert (s.MIN_FREE_DISK_GB, s.JOB_TIME_LIMIT_MINUTES) == (2, 60)
    with pytest.raises(ImproperlyConfigured, match="TURNSTILE"):
        load_settings(**HOSTED, CLIMPACT_WEB_TURNSTILE_SITE_KEY="site")
    s = load_settings(
        **HOSTED,
        CLIMPACT_WEB_TURNSTILE_SITE_KEY="site",
        CLIMPACT_WEB_TURNSTILE_SECRET_KEY="secret",
        CLIMPACT_WEB_MAX_ACTIVE_JOBS_PER_IP="0",
        CLIMPACT_WEB_JOB_TIME_LIMIT_MINUTES="15",
    )
    assert (s.TURNSTILE_SITE_KEY, s.MAX_ACTIVE_JOBS_PER_IP, s.JOB_TIME_LIMIT_MINUTES) == (
        "site",
        0,
        15,
    )


def test_the_folder_for_station_records_has_a_least_size(load_settings):
    """#398: the list and a record must fit."""
    assert (load_settings().STATIONS_CACHE_MB, load_settings().STATIONS_PROXY) == (1000, "")
    with pytest.raises(ImproperlyConfigured, match="at least 250"):
        load_settings(CLIMPACT_WEB_STATIONS_CACHE_MB="100")
