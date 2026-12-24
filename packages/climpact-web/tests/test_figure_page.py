"""A figure for a paper (#413): the page under Compare an index, and that its files are the
ones ``climpact figure`` makes from the same results."""

import re

import pytest
from test_batch import created, media, metadata  # noqa: F401
from test_batch_workspace import queued_batch
from test_indices_results import finished_analysis
from test_workspace_files import long_batch

from climpact_web.batch.models import BatchRun
from climpact_web.help.indices import by_short

pytestmark = pytest.mark.django_db


@pytest.fixture
def space(client):
    """Two stations with trends and one without results."""
    run = long_batch(client, "a", "b", bad=["c"])
    client.get(f"/w/{run.workspace.pk}/")  # the overview takes the batch's results in
    return run.workspace


def test_the_core_spells_the_indices_as_the_app_does():
    from climpact.figures import index_code

    # Their names in the files have a number: rx3day, r30mm, 3month_spi, TX90-HWN.
    numbered = {"wsdid", "csdid", "hddheatn", "cddcoldn", "gddgrown", "rxdday", "rnnmm"}
    numbered |= {"txdtnd", "txbdtnbd", "hw", "hwEHF", "spei", "spi"}
    names = {short: info.name for short, info in by_short().items() if short not in numbered}
    assert {short: index_code(f"{short}_ANN") for short in names} == names


def test_the_page_draws_the_index_of_the_interval_plot(client, space):
    base = f"/w/{space.pk}/compare"
    compare = client.get(f"{base}/").content.decode()
    assert f'<a href="{base}/figure?cols=TXx">Figure for a paper</a>' in compare

    html = client.get(f"{base}/figure?cols=TXx").content.decode()
    query = "cols=TXx&amp;stations=a&amp;stations=b&amp;width=2"
    for kind in ("pdf", "svg", "png"):
        assert f'href="{base}/figure.{kind}?{query}" download' in html
    assert f'src="{base}/figure.svg?{query}&amp;shown"' in html
    assert 'alt="TXx at (a) a and (b) b.' in html and "Caption" in html
    chosen = re.findall(r'name="(cols|stations|width)" value="([^"]+)" checked', html)
    assert chosen == [("cols", "TXx"), ("stations", "a"), ("stations", "b"), ("width", "2")]


def test_the_files_are_those_of_the_command_line(client, space, tmp_path):
    from climpact.cli import main

    out = BatchRun.objects.get(workspace=space).job.output_dir
    folder = next(p for p in out.rglob("a") if (p / "indices").is_dir()).parent
    for kind, content_type in (("pdf", "application/pdf"), ("svg", "image/svg+xml")):
        url = f"/w/{space.pk}/compare/figure.{kind}?cols=TXx&cols=PRCPTOT&width=1"
        response = client.get(url)
        assert response.status_code == 200 and response["Content-Type"] == content_type
        assert response["Content-Disposition"].endswith(f'_figure.{kind}"')
        assert "Content-Disposition" not in client.get(f"{url}&shown")
        path = tmp_path / f"figure.{kind}"
        args = ["--station", "a", "b", "--index", "TXx", "PRCPTOT", "--width", "1"]
        assert main(["figure", str(path), "--out", str(folder), *args]) == 0
        assert path.read_bytes() == response.content


def test_what_does_not_fit_is_said_and_not_drawn(client, space):
    base = f"/w/{space.pk}/compare/figure"
    many = "&".join(f"cols={c}" for c in ("TXx", "TNn", "SU", "TR", "CDD", "CWD", "R95p"))
    html = client.get(f"{base}?{many}").content.decode()
    assert "That makes 14 panels" in html and "at most 12" in html
    assert "<img" not in html.split('id="figure-title"')[1] and "figure.pdf" not in html
    assert client.get(f"{base}.pdf?{many}").status_code == 404
    html = client.get(f"{base}?cols=TXx&cols=TNn&cols=SU&width=1").content.decode()
    assert "One column has room for 5 panels and this makes 6" in html


def test_the_page_waits_for_the_stations(client):
    space = queued_batch(client, "a", "b").workspace
    html = client.get(f"/w/{space.pk}/compare/figure").content.decode()
    assert "The figure appears once every station has been calculated." in html
    assert client.get(f"/w/{space.pk}/compare/figure.pdf").status_code == 404


def test_others_and_other_formats_have_no_figure(client, space):
    from django.test import Client

    assert Client().get(f"/w/{space.pk}/compare/figure").status_code == 404
    assert Client().get(f"/w/{space.pk}/compare/figure.svg").status_code == 404
    assert client.get(f"/w/{space.pk}/compare/figure.jpg").status_code == 404


def test_a_workspace_of_one_station_goes_to_its_indices(client):
    station, _job = finished_analysis(client)
    response = client.get(f"/w/{station.workspace.pk}/compare/figure")
    assert response.status_code == 302 and response["Location"] == station.url("results")
