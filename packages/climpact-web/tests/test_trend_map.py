"""The trend grid's map (#412): one index's trend at every station where the stations are,
its marks those of the grid's cells, and the map as a PNG and an SVG."""

import re

import numpy as np
import pytest
from test_batch import media  # noqa: F401
from test_trend_grid import section
from test_workspace_files import long_batch

from climpact_web.stations import trend_grid, trend_map, workspace_files
from climpact_web.stations.models import Station
from climpact_web.stations.trend_map import Trend


def places(*where):
    return [
        {"name": f"S{i}", "url": f"#{i}", "latitude": lat, "longitude": lon}
        for i, (lat, lon) in enumerate(where)
    ]


def column(*slopes, significant=True):
    trends = [Trend(s, significant and bool(s), f"TXx {s}") for s in slopes]
    return {"code": "TXx", "title": "Hottest day", "units": "°C", "trends": trends}


# ---- where things are ------------------------------------------------------------------------


def test_every_station_is_inside_the_map():
    stations = places((-33.9, 151.2), (51.8, -1.3), (62.0, 129.7), (44.9, -93.2))
    found = trend_map.build(stations, [column(0.1, 0.2, 0.3, 0.4)])
    for p in found.places:
        assert 0 < p.x < trend_map.WIDTH and 0 < p.y < trend_map.HEIGHT
    # North is up and east is right.
    sydney, oxford, yakutsk, _minneapolis = found.places
    assert sydney.y > oxford.y > yakutsk.y and oxford.x < yakutsk.x


def test_a_map_across_180_degrees_is_not_the_whole_earth():
    found = trend_map.build(places((-17.5, 178.0), (-13.8, -171.8)), [column(0.1, 0.2)])
    fiji, samoa = found.places
    assert fiji.x < samoa.x
    assert found.view.per_x * trend_map.WIDTH < 30  # degrees


def test_stations_close_together_are_drawn_apart():
    """Two at one place and a third beside them: no mark covers another, each has a line to
    its place, and the same stations always give the same map."""
    where = places((51.77, -1.27), (51.77, -1.27), (51.771, -1.271), (55.9, -3.2))
    first, second = (trend_map.build(where, [column(0.1, 0.2, 0.3, 0.4)]) for _ in range(2))
    at = np.array([(p.at_x, p.at_y) for p in first.places])
    for i in range(4):
        for j in range(i):
            assert np.hypot(*(at[i] - at[j])) >= 2 * trend_map.MOST
    assert [p.moved for p in first.places] == [True, True, True, False]
    assert first.leaders.count("M") == 3 and first.any_moved
    assert first == second


@pytest.mark.parametrize("count", [40, 150])
def test_a_dense_network_stays_apart(count):
    rng = np.random.default_rng(1)
    where = places(*zip(rng.normal(47, 1, count), rng.normal(8, 2, count), strict=True))
    found = trend_map.build(where, [column(*rng.normal(0.2, 0.3, count))])
    xy = np.array([(p.at_x, p.at_y) for p in found.places])
    a, b = np.triu_indices(count, 1)
    radii = np.array([m.r for m in found.layers[0].marks])
    apart = np.hypot(*(xy[a] - xy[b]).T)
    # Triangles of radius r: their inner circles never meet, and nearly always nor do they.
    assert (apart > (radii[a] + radii[b]) / 2).all()
    assert (apart > radii[a] + radii[b]).mean() > 0.999


def test_a_name_covers_no_mark_and_no_other_name():
    rng = np.random.default_rng(2)
    where = places(*zip(rng.normal(0, 3, 30), rng.normal(20, 5, 30), strict=True))
    found = trend_map.build(where, [column(*[0.1] * 30)])
    boxes = []
    for p in found.places:
        if p.anchor:
            wide = trend_map.LETTER * len(p.name)
            left = {"start": 0, "end": wide, "middle": wide / 2}[p.anchor]
            boxes.append((p.text_x - left, p.text_x - left + wide, p.text_y - 10, p.text_y + 2))
    assert len(boxes) > 10
    for i, (a, b, c, d) in enumerate(boxes):
        assert a >= 0 and b <= trend_map.WIDTH
        for e, f, g, h in boxes[:i]:
            assert b <= e or f <= a or d <= g or h <= c


# ---- the marks ---------------------------------------------------------------------------------


def test_a_mark_says_direction_size_and_significance():
    where = places((0, 0), (0, 10), (0, 20), (0, 30), (0, 40))
    trends = [
        Trend(1.0, True, "up"),
        Trend(-0.25, False, "down"),
        Trend(0.0, False, "level"),
        Trend(None, False, "no results"),
        Trend(-1.0, True, "down more"),
    ]
    col = {"code": "TXx", "title": "Hottest day", "units": "°C", "trends": trends}
    la = trend_map.build(where, [col]).layers[0]
    assert [m.state for m in la.marks] == [
        "increase",
        "decrease-hollow",
        "flat",
        "none",
        "decrease",
    ]
    up, down, flat, _none, down_more = la.marks
    assert up.r == down_more.r > down.r > flat.r
    # An increase points up the page: its first corner is above its other two.
    corners = [[float(v) for v in xy.split()] for xy in re.split("[MLz]", up.path) if xy]
    assert corners[0][1] < corners[1][1] == corners[2][1]
    assert la.summary == (
        "TXx: an increase at 1 stations (1 significant), a decrease at 2 (1 significant), "
        "no change at 1, no trend at 1."
    )
    # The key has round sizes, and only the marks the map has beside the triangles.
    assert [k.text for k in la.sizes] == ["0.5", "1"]
    assert [k["state"] for k in la.key][-2:] == ["flat", "none"]
    assert len(trend_map.build(where[:2], [column(0.1, 0.2)]).layers[0].key) == 4


def test_no_map_without_two_places():
    assert trend_map.build(places((0, 0), (None, 3)), [column(0.1, 0.2)]) is None
    found = trend_map.build(places((0, 0), (None, 3), (1, 1)), [column(0.1, 0.2, 0.3)])
    assert found.missing == ["S1"] and len(found.layers[0].marks) == 2


def test_the_text_of_the_file_is_at_least_7_points():
    points = trend_map.FONT * trend_map.INCHES * 72 / trend_map.WIDTH
    assert points >= 7


# ---- on the page ---------------------------------------------------------------------------------


@pytest.fixture
def space(client, db, media):  # noqa: F811
    run = long_batch(client, "a", "b", bad=["c"])
    client.get(f"/w/{run.workspace.pk}/")  # records how the batch went
    for name, lat, lon in (("a", -33.86, 151.21), ("b", -31.95, 115.86), ("c", -12.46, 130.84)):
        Station.objects.filter(workspace=run.workspace, station_name=name).update(
            latitude=lat, longitude=lon
        )
    return run.workspace


def grid_of(space):
    owner = space.stations.first().owner
    return trend_grid.grid(workspace_files.entries(space, owner), None, None)


def test_the_map_has_the_grids_trends(client, space):
    """Every station's mark, for every column, says what its cell says."""
    grid = grid_of(space)
    assert [la.code for la in grid.map.layers] == [c.code for c in grid.columns]
    for k, la in enumerate(grid.map.layers):
        for row, mark in zip(grid.rows, la.marks, strict=True):
            cell = row.cells[k]
            assert mark.label == f"{row.name}: {cell.label}" and mark.url == cell.url
            assert mark.significant == cell.state.startswith(("increase", "decrease"))
            if mark.significant:
                assert mark.direction == cell.state.split("-")[0]
            elif cell.text.startswith(("+", "−")) and mark.direction != "flat":
                assert mark.direction == ("increase" if cell.text[0] == "+" else "decrease")
            if not row.has_results:
                assert mark.direction == "none"

    html = section(client.get(f"/w/{space.pk}/").content.decode())
    figure = html.split('class="trend-map"')[1].split("</figure>")[0]
    drawn = re.findall(r'<g data-trend-map="([^"]+)"( hidden)?>', figure)
    assert [code for code, _h in drawn] == [c.code for c in grid.columns]
    assert [code for code, hidden in drawn if not hidden] == [grid.selected]
    # The drawing is for the eye; the words and the table are for everyone.
    assert 'viewBox="0 0 880 420" aria-hidden="true"' in figure
    assert "The trend grid above has the same trends as a table." in figure
    assert figure.count('<th scope="row">') == 3 and "33.86°\xa0S" in figure
    # Another column selected, and Compare an index has the map too.
    html = client.get(f"/w/{space.pk}/compare/?index=SU").content.decode()
    assert '<g data-trend-map="SU">' in section(html)
    assert '<g data-trend-map="TXx" hidden>' in section(html)


def test_the_map_as_a_file(client, space):
    base = f"/w/{space.pk}/compare/TXx/map"
    png = client.get(f"{base}.png")
    assert png["Content-Type"] == "image/png" and png.content.startswith(b"\x89PNG")
    assert png["Content-Disposition"].endswith('_TXx_trend_map.png"')
    width = int.from_bytes(png.content[16:20], "big")
    assert width == round(trend_map.INCHES * trend_map.DPI)
    svg = client.get(f"{base}.svg")
    assert svg["Content-Type"] == "image/svg+xml" and b"<svg" in svg.content
    assert svg.content == client.get(f"{base}.svg").content  # the same map, the same file
    assert client.get(f"/w/{space.pk}/compare/nonsense/map.png").status_code == 404
    assert client.get(f"{base}.pdf").status_code == 404


def test_no_map_on_the_page_without_coordinates(client, space):
    Station.objects.filter(workspace=space).update(latitude=None, longitude=None)
    html = section(client.get(f"/w/{space.pk}/").content.decode())
    assert "trend-grid" in html and "trend-map" not in html
    assert client.get(f"/w/{space.pk}/compare/TXx/map.png").status_code == 404
