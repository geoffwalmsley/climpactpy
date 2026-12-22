"""Files that are not in Climpact's format, on Add stations (#396): which files they are,
the columns page (its questions, settings, cells that can't be read and stations), the
stations it makes, and what the workspace remembers."""

import io
import json
import re
import threading
import zipfile
from html import unescape

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from import_samples import (
    both_orders_csv,
    days,
    monthly_csv,
    parts,
    problems_csv,
    trace_csv,
    values,
    workbook,
)
from test_batch import HEADER, media, run_worker, station  # noqa: F401

from climpact_web.batch.models import BatchRun
from climpact_web.stations import imports
from climpact_web.stations.models import Station, Workspace

pytestmark = pytest.mark.django_db


def drop(client, files: dict, url="/add/"):
    """Drop files on Add stations and follow to the page that opens."""
    sent = [
        SimpleUploadedFile(n, d.encode() if isinstance(d, str) else d) for n, d in files.items()
    ]
    return client.post(url, {"files": sent}, follow=True)


def words(response) -> str:
    """The page as read: tags away, spaces joined."""
    html = re.sub(r"<(script|style).*?</\1>", "", response.content.decode(), flags=re.S)
    text = unescape(re.sub(r"<[^>]+>", " ", html))
    return re.sub(r"\s+([,.])", r"\1", re.sub(r"\s+", " ", text))


def form(response) -> dict:
    """What a browser sends for the page's form, without a button."""
    html = response.content.decode()
    html = html[html.index('id="import-form"') :]
    html = html[: html.index("</form>")]
    out: dict = {}

    def add(name, value):
        out.setdefault(unescape(name), []).append(unescape(value))

    for tag in re.findall(r"<input[^>]*>", html):
        name = re.search(r' name="([^"]*)"', tag)
        value = re.search(r' value="([^"]*)"', tag)
        kind = re.search(r' type="([^"]*)"', tag)[1]
        if not name or kind == "file" or (kind in ("radio", "checkbox") and " checked" not in tag):
            continue
        add(name[1], value[1] if value else "")
    for name, body in re.findall(r'<select[^>]* name="([^"]*)".*?>(.*?)</select>', html, re.S):
        chosen = re.search(r'value="([^"]*)" selected', body)
        first = re.search(r'value="([^"]*)"', body)
        add(name, (chosen or first)[1])
    return out


def send(client, response, intent="show", **changes):
    """Change controls (``__`` for ``-``) and send the form, as a browser without JavaScript."""
    data = form(response)
    for name, value in changes.items():
        data[name.replace("__", "-")] = value
    data["intent"] = intent
    return client.post(response.request["PATH_INFO"], data, follow=True)


def run_of(response) -> BatchRun:
    return BatchRun.objects.get(pk=response.request["PATH_INFO"].split("/")[4])


def rows_made(run, name) -> dict[str, list[float]]:
    """The file made, by date."""
    out = {}
    for line in (run.files_dir / name).read_text().splitlines():
        y, m, d, *rest = line.split()
        out[f"{y}-{int(m):02}-{int(d):02}"] = [float(v) for v in rest]
    return out


def on_columns(response) -> bool:
    return "/columns/" in response.request["PATH_INFO"]


# ---- which files --------------------------------------------------------------------------


def test_a_climpact_file_goes_straight_to_the_table(client):
    response = drop(client, {"a.txt": station()})
    assert not on_columns(response)
    run = run_of(response)
    assert "imports" not in run.report or not run.report["imports"]["files"]
    text = words(response)
    assert "1 station read" in text and "How the files not in" not in text


@pytest.mark.parametrize(
    "data",
    [
        b"1961 1 1 0.0 20.0 10.0\n1961 1 2 0.0 20.0\n1961 1 3 0.0 20.0 10.0\n",
        b"1961,1,1,0.0,20.0,10.0\n1961,1,2,x,20.0,10.0\n1961,1,3,0.0,20.0,10.0\n",
    ],
)
def test_a_climpact_file_with_a_mistake_keeps_its_report(client, data):
    assert not imports.is_other(data, ok=False)
    response = drop(client, {"a.txt": data})
    assert not on_columns(response) and "line 2" in words(response).lower()


def test_which_files_are_in_another_format():
    assert imports.is_other(trace_csv().encode(), ok=False)
    assert imports.is_other(workbook(), ok=False)
    plain = station().encode()
    assert not imports.is_other(plain, ok=True)
    # Six columns, but the names say that they are others.
    named = b"year,month,day,tmax,tmin,rain\n" + plain
    assert imports.is_other(named, ok=True)
    assert imports.is_other(b"year month day rain_in tmax tmin\n" + plain, ok=True)
    assert not imports.is_other(b"year month day pr tx tn\n" + plain, ok=True)


def test_a_file_without_daily_data_says_so(client):
    for name, data in {
        "notes.txt": "Nothing of use here\nor here\n",
        "page.csv": "<html>x",
    }.items():
        response = drop(client, {name: data})
        assert not on_columns(response)
        assert "Not read:" in words(response), name
    response = drop(client, {"old.xls": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600})
    assert "This is an old Excel file (.xls)" in words(response)
    response = drop(client, {"bad.xlsx": b"PK\x03\x04 broken"})
    assert "Not read:" in words(response) and not on_columns(response)


# ---- a question, for several files --------------------------------------------------------


def test_files_with_the_same_columns_are_set_once(client):
    files = {
        "taree_airport.csv": trace_csv(),
        "grafton_airport.csv": trace_csv("1970-02-01", 700, "Grafton"),
        "nsw_daily.xlsx": workbook(),
        "a.txt": station(),
    }
    page = drop(client, files)
    assert on_columns(page)
    text = words(page)
    assert "2 files with the same columns · 1 question" in text
    assert "nsw_daily.xlsx · no question" in text
    assert "What does “T” in the rain column mean?" in text
    assert "It is there 16 times in taree_airport.csv and 14 in grafton_airport.csv" in text
    assert "1 question to answer before these files can be read." in text
    assert "13/01/1965 in row 15 can be nothing else" in text
    assert "the row that settles the order of the date (15), the first “T” (43)" in text

    # Reading waits for the answer, and no answer is chosen beforehand.
    assert "answer-trace" not in form(page)
    refused = send(client, page, "read")
    assert refused.status_code == 400 and "1 question to answer" in words(refused)

    page = send(client, page, answer__trace="zero")
    text = words(page)
    assert "“T” in rain 0 mm Your answer" in text
    assert "Next: nsw_daily.xlsx, then the table of all your stations." in text
    page = send(client, page, "read")
    assert on_columns(page) and "nsw_daily.xlsx" in words(page)
    page = send(client, page, "read")
    assert not on_columns(page)
    text = words(page)
    assert "5 stations read" in text and "nsw_daily.xlsx › Kempsey" in text

    run = run_of(page)
    made = rows_made(run, "taree_airport.txt")
    assert made["1965-01-01"] == list(values(0))
    assert made["1965-01-03"][0] == -99.9  # blank
    assert made["1965-02-10"][0] == 0  # T
    assert made["1965-02-25"][1] == -99.9  # −999
    assert made["1965-01-13"] == list(values(12))
    grafton = rows_made(run, "Grafton.txt")
    assert grafton["1971-01-01"] == pytest.approx(
        [0.508, 22.2222, 12.2222], abs=1e-3
    )  # 0.02 in, 72 °F, 54 °F
    assert grafton["1971-02-09"][1] == -99.9  # M


def test_a_trace_as_an_amount(client):
    page = drop(client, {"taree.csv": trace_csv()})
    page = send(client, page, answer__trace="value")
    assert "1 question to answer" in words(page)  # the amount is still to say
    page = send(client, page, trace__value="0,1")
    assert "“T” in rain 0.1 mm Your answer" in words(page)
    page = send(client, page, "read")
    assert rows_made(run_of(page), "taree.txt")["1965-02-10"][0] == 0.1


def test_the_whole_way_without_showing_first(client):
    """Without JavaScript, an answer and "Read the file" in one go."""
    page = drop(client, {"taree.csv": trace_csv()})
    page = send(client, page, "read", answer__trace="missing")
    assert not on_columns(page)
    assert rows_made(run_of(page), "taree.txt")["1965-02-10"][0] == -99.9


def test_dates_that_fit_both_orders(client):
    page = drop(client, {"orara.csv": both_orders_csv()})
    text = words(page)
    assert "Is 02/01/2011 in January or in February?" in text
    assert "2 January 2011" in text and "1 February 2011" in text
    assert "PR only: no column for TX or TN · 132 days" in text
    read = send(client, page, "read", answer__date_order="mdy")
    made = rows_made(run_of(read), "orara.txt")
    assert made["2011-02-01"] == [2.1, -99.9, -99.9]


def test_another_file_settles_the_order_of_the_dates(client):
    clear = both_orders_csv() + "25/12/2011,0.0,KB\n"
    page = drop(client, {"a.csv": both_orders_csv(), "b.csv": clear})
    text = words(page)
    assert "0 questions" not in text and "Is 02/01/2011" not in text
    assert "As in b.csv, where 25/12/2011 can be nothing else" in text
    page = send(client, page, "read")
    assert rows_made(run_of(page), "a.txt")["2011-01-02"][0] == 2.1


# ---- workbooks ----------------------------------------------------------------------------


def test_stations_can_be_left_out(client):
    page = drop(client, {"nsw.xlsx": workbook()})
    assert "2 stations in this file" in words(page)
    assert form(page)["station"] == ["Grafton", "Kempsey"]
    page = send(client, page, station=["Kempsey"])
    assert "Read 1 station this way" in words(page)
    page = send(client, page, "read")
    assert list(run_of(page).report["files"]) == ["Kempsey.txt"]


def test_no_station_left_cannot_be_read(client):
    page = drop(client, {"nsw.xlsx": workbook()})
    page = send(client, page, station=[])
    assert 'aria-disabled="true"' in page.content.decode()


def test_a_workbook_with_two_sheets_of_data_asks_which(client):
    page = drop(client, {"two.xlsx": workbook(second_sheet=True)})
    assert "Which sheet is the data in?" in words(page)
    page = send(client, page, answer__sheet="Other")
    text = words(page)
    assert "Of 2 sheets with data. Your choice" in text and "299 days" in text


# ---- a row a month, a file a variable -----------------------------------------------------


def test_a_row_for_each_month(client):
    page = drop(client, {"dorrigo.csv": monthly_csv()})
    text = words(page)
    assert "This file has a row for each month and a column for each day." in text
    assert "3 rows of the file make one month." in text
    page = send(client, page, "read")
    made = rows_made(run_of(page), "dorrigo.txt")
    assert len(made) == 1095 and made["1961-02-28"] == list(values(58))


def test_files_that_hold_a_variable_each(client):
    page = drop(client, parts())
    text = words(page)
    assert "Are these 3 files one station?" in text
    assert "ulong_rain.csv has PR, ulong_tmax.csv has TX and ulong_tmin.csv has TN." in text
    assert "your answer" in text
    page = send(client, page, answer__join="join")
    assert "Read 1 station this way" in words(page) and "your answer" not in words(page)
    joined = send(client, page, "read")
    run = run_of(joined)
    assert list(run.report["files"]) == ["ulong.txt"]
    assert rows_made(run, "ulong.txt")["1971-01-05"] == list(values(4))
    assert "ulong_rain.csv + 2 files" in words(joined)
    assert len(run.report["files"]["ulong.txt"]["converted"]["from"]) == 3


def test_files_kept_apart_are_a_station_each(client):
    page = send(client, drop(client, parts()), "read", answer__join="apart")
    assert list(run_of(page).report["files"]) == [
        "ulong_rain.txt",
        "ulong_tmax.txt",
        "ulong_tmin.txt",
    ]


def test_joined_files_with_a_value_for_the_same_day(client):
    rows = ["Date,Rain mm", *(f"{d},{i / 10}" for i, d in enumerate(days("1971-01-01", 60)))]
    late = ["Date,Rain mm", *(f"{d},{i + 5.0}" for i, d in enumerate(days("1971-02-20", 60)))]
    page = drop(client, {"early.csv": "\n".join(rows), "late.csv": "\n".join(late)})
    page = send(client, page, "read", set__join="join")
    text = words(page)
    assert page.status_code == 400
    assert "Two files have a value for the same day. Which one is used?" in text
    assert "The first is PR on 1971-02-20." in text
    page = send(client, page, "read", answer__prefer="late.csv")
    assert not on_columns(page)
    made = rows_made(run_of(page), "early.txt")
    assert made["1971-02-20"][0] == 5.0 and made["1971-02-19"][0] == 4.9


# ---- cells that can't be read -------------------------------------------------------------


def test_cells_that_cannot_be_read_name_row_and_column(client):
    page = drop(client, {"grafton.csv": problems_csv()})
    text = words(page)
    assert "2 cells in grafton.csv can't be read" in text
    assert "Row 214, column Rain mm: “see note” is not a number" in text
    assert "Row 402, column Min temp C: “14..2” is not a number" in text
    page = send(client, page, "missing:see note")
    assert "1 cell in grafton.csv can't be read" in words(page)
    page = send(client, page, "missing:14..2")
    page = send(client, page, "read")
    run = run_of(page)
    assert rows_made(run, "grafton.txt")["1965-08-01"][0] == -99.9
    mapping = run.report["files"]["grafton.txt"]["converted"]["from"][0]["mapping"]
    assert {"see note", "14..2"} <= set(mapping["missing"])


def test_a_corrected_file_takes_the_place_of_the_one_before(client):
    page = drop(client, {"grafton.csv": problems_csv()})
    page = send(client, page, set__prcp_unit="0.1mm")
    fixed = problems_csv().replace("see note", "1.0").replace("14..2", "14.2")
    data = {**form(page), "intent": "corrected",
            "files": SimpleUploadedFile("grafton (1).csv", fixed.encode())}  # fmt: skip
    page = client.post(page.request["PATH_INFO"].split("columns/")[0], data, follow=True)
    text = words(page)
    assert on_columns(page) and "can't be read" not in text and "grafton (1).csv" in text
    assert form(page)["set-prcp_unit"] == ["0.1mm"]


# ---- settings -----------------------------------------------------------------------------


def test_a_setting_changes_what_is_read(client):
    page = drop(client, {"grafton.csv": problems_csv(150)})
    page = send(client, page, set__prcp_unit="0.1mm", set__temp_unit="F")
    text = words(page)
    assert "Your choice" in text and "tenths of a mm and °F changed to mm and °C" not in text
    page = send(client, page, "read")
    first = rows_made(run_of(page), "grafton.txt")["1965-01-01"]
    assert first == pytest.approx([0.04, -5.5556, -10.8333], abs=1e-3)


def test_a_column_is_given_to_another_role(client):
    page = drop(client, {"grafton.csv": problems_csv(150)})
    page = send(client, page, col__2="tmin", col__3="tmax")  # change places
    sent = form(page)
    assert (sent["col-2"], sent["col-3"]) == (["tmin"], ["tmax"])
    page = send(client, page, col__1="tmin")  # the rain's column: TN moves there
    sent = form(page)
    assert (sent["col-1"], sent["col-2"], sent["col-3"]) == (["tmin"], ["none"], ["tmax"])
    page = send(client, page, col__0="none")
    assert "Which column is the date?" in words(page)


def test_other_codes_for_missing(client):
    page = drop(client, {"grafton.csv": problems_csv(150).replace(",0.0,", ",-7,")})
    page = send(client, page, set__missing="other")
    assert "codes" in form(page)
    page = send(client, page, codes="-7 x")
    page = send(client, page, "read")
    assert rows_made(run_of(page), "grafton.txt")["1965-01-02"][0] == -99.9


def test_a_change_sent_by_htmx_returns_the_body(client):
    page = drop(client, {"taree.csv": trace_csv()})
    data = {**form(page), "answer-trace": "zero"}
    part = client.post(page.request["PATH_INFO"], data, headers={"HX-Request": "true"})
    html = part.content.decode()
    assert part.status_code == 200 and "<html" not in html and 'id="import-body"' in html
    assert 'data-blocked="false"' in html
    assert part.headers["Cache-Control"]


def test_only_what_was_changed_is_kept(client):
    page = send(client, drop(client, {"taree.csv": trace_csv()}), answer__trace="zero")
    one = next(iter(run_of(page).report["imports"]["layouts"].values()))
    assert one["set"] == {"trace": "zero"} and one["columns"] == {}


def test_a_setting_that_leads_nowhere_can_be_changed_back(client):
    page = drop(client, {"grafton.csv": problems_csv(150)})
    page = send(client, page, set__delimiter="|")
    assert page.status_code == 200
    page = send(client, page, set__delimiter=",")
    assert "Next: the table of your stations." in words(page)


def test_unknown_values_are_ignored(client):
    page = drop(client, {"grafton.csv": problems_csv(150)})
    page = send(client, page, set__delimiter="x", set__prcp_unit="feet", col__9="date",
                set__header_row="-3", col__1="nothing")  # fmt: skip
    one = next(iter(run_of(page).report["imports"]["layouts"].values()))
    assert one["set"] == {}


# ---- waiting, leaving out, coming back ----------------------------------------------------


def test_files_wait_until_their_columns_are_set(client):
    page = drop(client, {"a.txt": station(), "taree.csv": trace_csv()})
    run = run_of(page)
    review = f"/w/{run.workspace_id}/add/{run.pk}/"
    text = words(client.get(review))
    assert "1 station read, 1 file waiting" in text
    assert "1 file needs its columns." in text and "Columns needed" in text
    assert "1 file is left out until its columns are set." in text

    # The others can be added now; the file is not lost.
    data = {"file-0": "a.txt", "name-0": "A", "lat-0": "-30", "lon-0": "150", "intent": "add"}
    added = client.post(review, data, follow=True)
    assert Station.objects.get().station_name == "A"
    left = run_of(added)
    assert left.pk != run.pk and "Columns needed" in words(added)
    page = client.get(f"/w/{left.workspace_id}/add/{left.pk}/columns", follow=True)
    page = send(client, page, "read", answer__trace="zero")
    assert "1 station read" in words(page)


def test_leave_the_files_out(client):
    page = drop(client, {"a.txt": station(), "taree.csv": trace_csv()})
    page = send(client, page, "leave")
    run = run_of(page)
    assert not on_columns(page) and list(run.report["files"]) == ["a.txt"]
    assert not (imports.folder(run) / "taree.csv").exists()


def test_what_was_read_can_be_changed_and_downloaded(client):
    page = send(client, drop(client, {"taree.csv": trace_csv()}), "read", answer__trace="zero")
    text = words(page)
    assert "How the files not in Climpact's format were read" in text
    assert "Date (day/month/year), PR “Rainfall (mm)”, TX “Maximum temperature”" in text
    assert "mm and °C · decimal comma · −999 missing · T read as 0 mm" in text
    html = page.content.decode()
    zipped = client.get(re.search(r'href="([^"]*files\.zip)"', html)[1])
    archive = zipfile.ZipFile(io.BytesIO(b"".join(zipped.streaming_content)))
    assert sorted(archive.namelist()) == ["taree.conversion.json", "taree.txt"]
    about = json.loads(archive.read("taree.conversion.json"))
    assert about["sources"][0]["file"] == "taree.csv"

    columns = client.get(re.search(r'href="([^"]*/columns/\w+)"', html)[1])
    page = send(client, columns, "read", answer__trace="missing")
    assert rows_made(run_of(page), "taree.txt")["1965-02-10"][0] == -99.9


def test_the_workspace_remembers_a_layout(client):
    page = send(client, drop(client, {"taree.csv": trace_csv()}), "read", answer__trace="zero")
    space = Workspace.objects.get()
    assert len(space.imports) == 1
    to = f"/w/{run_of(page).workspace_id}/add/"
    again = drop(client, {"casino.csv": trace_csv("1980-01-01", 500, "Casino")}, to)
    assert not on_columns(again)
    assert "as this workspace has read such files before" in words(again)
    assert rows_made(run_of(again), "casino.txt")["1980-02-10"][0] == 0
    # A code it has not seen: looked at again, with the settings kept.
    new = trace_csv("1980-01-01", 500).replace("Y;22,3", "Y;-9999", 1)
    page = drop(client, {"lismore.csv": new}, to)
    assert on_columns(page) and form(page)["answer-trace"] == ["zero"]


def test_metadata_names_the_file_or_the_station(client):
    metadata = HEADER + "Grafton\t-29.7\t152.9\t1\t1\t18\t18\t10\t3\t30\t2\t24\n"
    metadata += "taree.csv\t-31.9\t152.5\t1\t1\t18\t18\t10\t3\t30\t2\t24\n"
    page = drop(client, {"nsw.xlsx": workbook(), "taree.csv": trace_csv(), "meta.txt": metadata})
    while on_columns(page):
        more = {"answer__trace": "zero"} if "What does “T”" in words(page) else {}
        page = send(client, page, "read", **more)
    html = page.content.decode()
    assert 'value="-29.7"' in html and 'value="-31.9"' in html
    assert "did not come" not in html


# ---- the record ---------------------------------------------------------------------------


@pytest.mark.parametrize("count", [1, 2])
def test_a_station_records_how_its_file_was_made(client, count):
    data = workbook({n: ("1971-01-01", 800) for n in ("Grafton", "Kempsey")[:count]})
    page = send(client, drop(client, {"nsw.xlsx": data}), "read")
    typed = {"intent": "add"}
    run = run_of(page)
    for i, name in enumerate(run.report["files"]):
        typed |= {f"file-{i}": name, f"name-{i}": name[:-4], f"lat-{i}": "-30", f"lon-{i}": "150"}
    client.post(page.request["PATH_INFO"], typed)
    made = Station.objects.order_by("station_name").first()
    record = made.origin["converted"]
    assert record["sha256"] == made.file_hash
    assert record["from"][0]["file"] == "nsw.xlsx"
    assert record["from"][0]["mapping"]["prcp_unit"] == "in"
    if count == 2:  # the batch keeps its folder: the originals are not kept
        assert not imports.folder(run).exists()
    assert not run.folder.exists() or count == 2


def test_the_record_goes_with_the_station(client):
    from climpact_web.stations import workspace_file, workspace_files

    data = workbook({"Grafton": ("1971-01-01", 800)})
    page = send(client, drop(client, {"nsw.xlsx": data}), "read")
    typed = {"intent": "add", "file-0": "Grafton.txt", "name-0": "G", "lat-0": "-30",
             "lon-0": "150"}  # fmt: skip
    client.post(page.request["PATH_INFO"], typed)
    made = Station.objects.get()

    # In the workspace file, and back.
    space = made.workspace
    saved = b"".join(client.get(f"/w/{space.pk}/workspace.zip").streaming_content)
    opened = workspace_file.read(io.BytesIO(saved))
    assert opened.stations[0].converted_from == made.origin["converted"]["from"]
    client.post("/w/open/", {"file": SimpleUploadedFile("w.zip", saved)})
    again = Station.objects.exclude(pk=made.pk).get()
    assert again.origin["converted"]["from"] == made.origin["converted"]["from"]

    # In the provenance of its results, until the file is another one.
    entry = workspace_files.Entry.__new__(workspace_files.Entry)
    entry.__dict__.update(station=made, out_of_date=False, job=None)
    assert workspace_files._made_from(entry)["converted_from"][0]["file"] == "nsw.xlsx"
    made.file_hash = "0" * 64
    assert "converted_from" not in workspace_files._made_from(entry)


# ---- a corrected file, on the File sheet (#465) -------------------------------------------


def added(client, files: dict) -> Station:
    """A station added from one file in another format."""
    page = drop(client, files)
    if on_columns(page):
        page = send(client, page, "read")
    (name,) = run_of(page).report["files"]
    typed = {"intent": "add", "file-0": name, "name-0": "Grafton", "lat-0": "-30", "lon-0": "150"}
    client.post(page.request["PATH_INFO"], typed)
    return Station.objects.get()


def replace(client, station: Station, name: str, data: str | bytes):
    raw = data.encode() if isinstance(data, str) else data
    url = f"{station.url()}inputs/file"
    return client.post(url, {"station_file": SimpleUploadedFile(name, raw)}, follow=True)


def export(first_rain="0.0", names="Date,Rain mm,Max temp C,Min temp C") -> str:
    rows = [names]
    for i, day in enumerate(days("1971-01-01", 900)):
        pr, tx, tn = values(i)
        rows.append(f"{day:%d/%m/%Y},{first_rain if i == 0 else pr},{tx},{tn}")
    return "\n".join(rows) + "\n"


def test_a_corrected_export_replaces_the_file_in_one_step(client):
    made = added(client, {"grafton.csv": export("208")})
    assert made.file_name == "grafton.txt"
    page = replace(client, made, "grafton v2.csv", export("20.8"))
    assert "The new file is loaded" in words(page)
    made.refresh_from_db()
    first = made.station_file.read_text().split("\n")[0]
    assert first.split() == ["1971", "1", "1", "20.8", "22.0", "12.5"]
    assert made.file_name == "grafton_v2.txt" and made.station_name == "Grafton"
    record = made.origin["converted"]
    assert record["sha256"] == made.file_hash
    assert record["from"][0]["file"] == "grafton v2.csv"
    # Nothing is left waiting, in the database or on disk.
    folder = BatchRun(workspace=made.workspace).folder.parent
    assert {str(r.pk) for r in BatchRun.objects.all()} >= {p.name for p in folder.glob("*")}


def test_a_corrected_workbook_replaces_the_file(client):
    made = added(client, {"nsw.xlsx": workbook({"Grafton": ("1971-01-01", 800)})})
    before = made.file_hash
    replace(client, made, "nsw.xlsx", workbook({"Grafton": ("1971-01-01", 900)}))
    made.refresh_from_db()
    assert made.file_hash != before and made.summary["days"] == 900
    assert made.origin["converted"]["sha256"] == made.file_hash


def test_a_file_that_asks_something_is_not_guessed_at(client):
    """Other columns, a new code for missing or two stations: Add stations asks."""
    made = added(client, {"grafton.csv": export()})
    before = made.file_hash
    others = {
        "columns.csv": export(names="Day,Precip in,High F,Low F"),
        "code.csv": export("-9999"),
        "two.xlsx": workbook({n: ("1971-01-01", 800) for n in ("Grafton", "Kempsey")}),
    }
    for name, data in others.items():
        page = replace(client, made, name, data)
        assert f"{name} was not loaded" in words(page), name
        assert "Add stations" in words(page), name
        made.refresh_from_db()
        assert made.file_hash == before
        assert made.origin["converted"]["from"][0]["file"] == "grafton.csv"


def test_a_climpact_file_still_replaces_one_from_an_export(client):
    from climpact_web.stations import workspace_file

    made = added(client, {"grafton.csv": export()})
    replace(client, made, "plain.txt", station())
    made.refresh_from_db()
    assert made.file_name == "plain.txt"
    assert workspace_file._converted(made) == {}  # the record was of the file before


def test_the_sheet_says_which_files_it_reads(client):
    made = added(client, {"grafton.csv": export()})
    sheet = client.get(f"{made.url()}inputs/file")
    assert "with the same columns as before is read the same way" in words(sheet)
    assert sheet.context["sheet"]["form"].fields["station_file"].widget.attrs["accept"] == (
        imports.ACCEPT
    )
    made.workspace.imports = {}
    made.workspace.save()
    assert "the same columns" not in words(client.get(f"{made.url()}inputs/file"))


def test_another_session_cannot_see_the_files(client):
    from django.test import Client

    page = drop(client, {"taree.csv": trace_csv()})
    address = page.request["PATH_INFO"]
    other = Client()
    for path in (address, address + "/files.zip", address.rsplit("/", 1)[0]):
        assert other.get(path).status_code == 404
    assert other.post(address, {"intent": "leave"}).status_code == 404


def test_large_files_are_read_one_at_a_time():
    small, large = imports.in_turn([1000, 2000]), imports.in_turn([1000, 5_000_000])
    other = []
    with small, large:
        thread = threading.Thread(target=lambda: other.append(imports._large.acquire(timeout=0.1)))
        thread.start()
        thread.join()
    assert other == [False]
