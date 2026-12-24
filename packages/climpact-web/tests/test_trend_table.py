"""The trend table (#415): the trend grid's indices as a table for a paper, on its page and as
Word, Excel, LaTeX and CSV files."""

import csv
import io
import zipfile
from xml.etree import ElementTree

import pytest
from openpyxl import load_workbook
from test_batch import created, media, metadata  # noqa: F401
from test_batch_workspace import queued_batch
from test_indices_results import finished_analysis
from test_workspace_files import long_batch

from climpact_web.core import numbers
from climpact_web.stations import trend_table
from climpact_web.stations.trend_table import Cell, Column, Row, Table
from climpact_web.stations.workspace_files import TRENDS_COLUMNS

pytestmark = pytest.mark.django_db

SLOPE, LOWER, UPPER = TRENDS_COLUMNS[2:5]
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@pytest.fixture
def space(client):
    """Two stations with trends and one without results."""
    run = long_batch(client, "a", "b", bad=["c"])
    client.get(f"/w/{run.workspace.pk}/")  # the overview takes the batch's results in
    return run.workspace


def made(**changes) -> Table:
    """A small table by hand, its names awkward on purpose."""
    values = {
        "columns": [Column("TXx", "Hottest day", "°C", 2), Column("R95p", "Very wet", "mm", 1)],
        "rows": [
            Row(
                "=1+1 & [50%] <b>_x\x07",
                [
                    Cell(0.25, 0.09, 0.41, True, "+0.25", "0.09 to 0.41"),
                    Cell(-6.0, -33.9, 17.0, False, "−6.0", "−33.9 to 17.0"),
                ],
            ),
            Row(
                "[b]", [Cell(why="not calculated"), Cell(0.0, 0.0, 0.0, False, "0.0", "0.0 to 0.0")]
            ),
        ],
        "caption": "Trends, 1961–2020.",
        "notes": ["* The 95% confidence interval excludes zero.", "TXx, hottest day."],
    }
    return Table(**{**values, **changes})


def test_the_page_shows_the_grids_trends_as_a_table(client, space):
    overview = client.get(f"/w/{space.pk}/compare/").content.decode()
    link = overview.split(">Table for a paper<")[0].rsplit('href="', 1)[1].split('"')[0]
    assert link.startswith(f"/w/{space.pk}/compare/table?cols=TXx&amp;cols=TNn")

    html = client.get(link.replace("&amp;", "&")).content.decode()
    table = html.split('id="paper-table"')[1].split("</div>")[0]
    assert "Trends per decade in climate indices at 2 stations, " in table
    assert "with its 95% confidence interval" in table
    assert table.count('<th scope="row">') == 2 and "<small>" in table.split("</table>")[0]
    assert "* The 95% confidence interval excludes zero." in table
    assert "TXx, hottest day; TNn, coldest night" in table
    assert "Percentile indices use the base period" in table
    assert "https://doi.org/10.5281/zenodo.25517932" in table
    assert "Not in the table, without results: c" in html
    assert "js/copy-table.js" in html
    for kind in trend_table.FILES:
        assert f"/w/{space.pk}/compare/table.{kind}?cols=TXx" in html


def test_the_intervals_can_be_left_out(client, space):
    url = f"/w/{space.pk}/compare/table"
    html = client.get(f"{url}?cols=TXx&cols=SU&intervals=no").content.decode()
    table = html.split('id="paper-table"')[1].split("</div>")[0]
    assert "<small>" not in table.split("</table>")[0] and "(Sen&#x27;s slope)." in table
    assert "base period" not in table  # neither index is made from percentiles
    assert "Show the intervals" in html
    assert "table.docx?cols=TXx&amp;cols=SU&amp;intervals=no" in html
    text = client.get(f"{url}.csv?cols=TXx&cols=SU&intervals=no").content.decode()
    assert text.splitlines()[0] == (
        "station,TXx (°C/decade),TXx significant,SU (days/decade),SU significant"
    )


def test_the_numbers_are_the_grids_csv_rounded(client, space):
    base = f"/w/{space.pk}/compare"
    grid = client.get(f"{base}/trends.csv?cols=TXx&cols=PRCPTOT").content.decode()
    raw = {(r["station"], r["index"]): r for r in csv.DictReader(io.StringIO(grid))}
    text = client.get(f"{base}/table.csv?cols=TXx&cols=PRCPTOT").content.decode()
    rows = list(csv.DictReader(io.StringIO(text)))
    assert [r["station"] for r in rows] == ["a", "b"]
    for r in rows:
        for code, units, places in (("TXx", "°C", 2), ("PRCPTOT", "mm", 1)):
            want = raw[r["station"], code]
            for column, key in (
                (f"{code} ({units}/decade)", SLOPE),
                (f"{code} lower 95%", LOWER),
                (f"{code} upper 95%", UPPER),
            ):
                assert float(r[column]) == numbers.rounded(float(want[key]), places)
            assert r[f"{code} significant"] == want["significant"]


def test_the_files_download(client, space):
    for kind, (_write, content_type) in trend_table.FILES.items():
        response = client.get(f"/w/{space.pk}/compare/table.{kind}?cols=TXx")
        assert response.status_code == 200 and response["Content-Type"] == content_type
        assert response["Content-Disposition"].endswith(f'_trends_table.{kind}"')
    assert client.get(f"/w/{space.pk}/compare/table.pdf").status_code == 404


def test_the_table_waits_for_the_stations(client):
    space = queued_batch(client, "a", "b").workspace
    html = client.get(f"/w/{space.pk}/compare/table").content.decode()
    assert "The table appears once every station has been calculated." in html
    assert 'id="paper-table"' not in html
    assert client.get(f"/w/{space.pk}/compare/table.docx").status_code == 404


def test_a_workspace_of_one_station_has_no_table(client):
    station, _job = finished_analysis(client)
    response = client.get(f"/w/{station.workspace.pk}/compare/table")
    assert response.status_code == 302 and response["Location"] == station.url("results")


def test_another_visitors_table_is_not_found(client, space):
    from django.test import Client

    assert Client().get(f"/w/{space.pk}/compare/table").status_code == 404
    assert Client().get(f"/w/{space.pk}/compare/table.csv").status_code == 404


def test_the_word_file_is_a_table_with_a_repeating_header():
    with zipfile.ZipFile(io.BytesIO(trend_table.docx(made()))) as z:
        parts = {n: ElementTree.fromstring(z.read(n)) for n in z.namelist()}
    assert "[Content_Types].xml" in parts and "word/styles.xml" in parts
    body = parts["word/document.xml"]
    (table,) = body.iter(f"{W}tbl")
    rows = table.findall(f"{W}tr")
    assert len(rows) == 3 and rows[0].find(f"{W}trPr/{W}tblHeader") is not None
    words = [["".join(t.text for t in p.iter(f"{W}t")) for p in r.iter(f"{W}p")] for r in rows]
    assert words[0] == ["Station", "TXx", "(°C)", "R95p", "(mm)"]
    assert words[1] == ["=1+1 & [50%] <b>_x", "+0.25*", "0.09 to 0.41", "−6.0", "−33.9 to 17.0"]
    assert words[2] == ["[b]", "–", "0.0", "0.0 to 0.0"]
    # Three rules: over and under the header, and under the last row.
    assert rows[0].find(f".//{W}tcBorders/{W}top") is not None
    assert rows[1].find(f".//{W}tcBorders") is None
    assert rows[2].find(f".//{W}tcBorders/{W}bottom") is not None
    # Upright for a few indices, on its side for many.
    assert body.find(f".//{W}pgSz").get(f"{W}orient") is None
    many = made(columns=made().columns * 4, rows=[Row("a", made().rows[0].cells * 4)])
    with zipfile.ZipFile(io.BytesIO(trend_table.docx(many))) as z:
        body = ElementTree.fromstring(z.read("word/document.xml"))
    assert body.find(f".//{W}pgSz").get(f"{W}orient") == "landscape"


def test_the_excel_file_has_numbers_and_no_formulas():
    book = load_workbook(io.BytesIO(trend_table.xlsx(made(rows=made().rows[1:]))))
    assert book.active["B5"].value == "–"
    t = made()
    t.rows[0].name = "=1+1"
    sheet = load_workbook(io.BytesIO(trend_table.xlsx(t))).active
    assert sheet["A5"].value == "=1+1" and sheet["A5"].data_type == "s"
    assert [sheet.cell(3, k).value for k in (1, 2, 5)] == ["Station", "TXx", "R95p"]
    assert sheet["B5"].value == 0.25 and sheet["B5"].number_format.startswith(r"+0.00\*;")
    assert (sheet["C5"].value, sheet["D5"].value) == (0.09, 0.41)
    assert sheet["E5"].value == -6 and "*" not in sheet["E5"].number_format
    assert sheet["B5"].font.bold and not sheet["E5"].font.bold


def test_the_latex_is_escaped():
    text = trend_table.latex(made(rows=[Row("[a] 50% & b_c", made().rows[0].cells)]))
    assert r"{[}a] 50\% \& b\_c & +0.25* & $-$6.0 \\" in text
    assert r"\caption{Trends, 1961--2020.}" in text
    assert r"& (°C) & (mm) \\".replace("°", r"$^{\circ}$") in text
    for rule in (r"\toprule", r"\midrule", r"\bottomrule"):
        assert text.count(rule) == 1
    assert r"\scriptsize 0.09 to 0.41" in text
    assert r"\scriptsize" not in trend_table.latex(made(intervals=False))
