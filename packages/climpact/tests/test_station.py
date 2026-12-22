import numpy as np
import pandas as pd
import pytest

from climpact.config import StationMetadata
from climpact.io.station import (
    StationFileError,
    missing_code_warnings,
    missing_codes,
    read_station_file,
    station_dataset,
)
from climpact.station import load_station

from .parity.catalogue import REFERENCE_DIR, STATION

SAMPLE = REFERENCE_DIR.parent / "input" / f"{STATION}.txt"
META = StationMetadata(name="test")


def write(tmp_path, text):
    path = tmp_path / "station.txt"
    path.write_text(text)
    return path


def test_sample_station_file():
    df = read_station_file(SAMPLE)
    assert len(df) == 29220
    assert df["date"].iloc[0] == pd.Timestamp("1936-01-01")
    assert df["date"].iloc[-1] == pd.Timestamp("2015-12-31")

    raw = np.loadtxt(SAMPLE)
    for i, column in enumerate(["prcp", "tmax", "tmin"], start=3):
        assert df[column].isna().sum() == (raw[:, i] == -99.9).sum()


def test_missing_values_header_and_commas(tmp_path):
    path = write(
        tmp_path,
        "Year,Month,Day,PRCP,TMAX,TMIN\n2000,1,1,0.5,25.1,15.2\n2000,1,2,-99.9,-99.9,14.0\n",
    )
    df = read_station_file(path)
    assert len(df) == 2
    assert df["prcp"].tolist()[0] == 0.5
    assert np.isnan(df["prcp"].iloc[1]) and np.isnan(df["tmax"].iloc[1])
    assert df["tmin"].iloc[1] == 14.0


def test_na_is_missing_as_in_r_read_table(tmp_path):
    # read.table's default na.strings = "NA": exactly "NA" is missing in any column; NaN
    # (any case) is a missing number too; Inf is a number (checked with R 4 in reference/r).
    path = write(
        tmp_path,
        "2000 1 1 NA 25 NaN\n2000 1 2 0.5 NA nan\n2000 1 3 0 Inf 10\nNA 1 4 0 20 10\n",
    )
    df = read_station_file(path)
    assert len(df) == 3  # an NA year is not a valid date, so the row is dropped
    assert df["prcp"].isna().tolist() == [True, False, False]
    assert df["tmax"].isna().tolist() == [False, True, False]
    assert df["tmin"].isna().tolist() == [True, True, False]
    assert np.isinf(df["tmax"].iloc[2])


def test_lower_case_na_is_an_error_as_in_r(tmp_path):
    path = write(tmp_path, "2000 1 1 na 25 15\n")
    with pytest.raises(ValueError):
        read_station_file(path)


def test_invalid_dates_are_dropped(tmp_path):
    path = write(tmp_path, "2001 2 28 0 20 10\n2001 2 29 0 21 11\n2001 3 1 0 22 12\n")
    df = read_station_file(path)
    assert df["date"].dt.strftime("%m-%d").tolist() == ["02-28", "03-01"]


def test_wrong_number_of_columns_is_an_error(tmp_path):
    path = write(tmp_path, "2001 1 1 0 20\n")
    with pytest.raises(ValueError, match="expected 6"):
        read_station_file(path)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("year,month\n\n2001 1 1 0 20\n", "line 3: 5 values, expected 6"),
        ("2001 1 1 0 20 10\n2001 1 2 0 N/A 10\n", "line 2: 'N/A' is not a number"),
        ("2001;1;1;0;20;10\n2001;1;2;0;20;10\n", "line 2: the values are separated by semicolons"),
        ("2001;1;1;0,5;20,1;10,2\n" * 2, "line 2: the values are separated by semicolons"),
        ("2001-01-01 0 20 10\n2001-01-02 0 20 10\n", "line 2: the date is in one column"),
        ("date,p,tx,tn\n31/01/2001,0,20,10\n", "line 2: the date is in one column"),
    ],
)
def test_an_unreadable_file_names_its_line_and_the_cause(tmp_path, text, message):
    """#444: line numbers are the file's, with blank lines and the header counted."""
    path = write(tmp_path, text)
    with pytest.raises(StationFileError) as raised:
        read_station_file(path)
    assert str(raised.value).startswith(f"{path}, {message}")
    assert ("climpact convert" in str(raised.value)) == ("column" in message or "semi" in message)


def test_a_spreadsheet_is_not_text_but_an_old_header_is(tmp_path):
    path = tmp_path / "s.txt"
    path.write_bytes(b"PK\x03\x04\x14\x00\xff\xfe")
    with pytest.raises(StationFileError, match="not a text file"):
        read_station_file(path)
    path.write_bytes("année mois jour p tx tn\n2001 1 1 0 20 10\n".encode("latin-1"))
    assert len(read_station_file(path)) == 1


def test_codes_for_missing_values_are_reported_and_used(tmp_path):
    """#444: -999 is data, as in R, so say so."""
    path = write(
        tmp_path,
        "2001 1 1 -99.9 -999 -9999\n2001 1 2 0 -999 -99\n2001 1 3 99.9 20 NA\n",
    )
    df = read_station_file(path)
    assert df["tmax"].tolist() == [-999, -999, 20]
    assert missing_codes(df) == [("tmax", -999, 2), ("tmin", -9999, 1), ("tmin", -99, 1)]
    assert missing_code_warnings(df)[0].startswith("tmax is -999 on 2 days, and is used as data")


def test_dataset_covers_full_years_and_last_duplicate_wins(tmp_path):
    path = write(tmp_path, "2000 3 1 1.0 20 10\n2000 3 1 2.0 22 12\n2001 6 30 0 18 8\n")
    ds = station_dataset(read_station_file(path), META)

    assert ds.time.values[0] == np.datetime64("2000-01-01")
    assert ds.time.values[-1] == np.datetime64("2001-12-31")
    assert ds.sizes["time"] == 366 + 365
    day = ds.sel(time="2000-03-01")
    assert float(day.pr) == 2.0
    assert float(day.tas) == 17.0  # (22 + 12) / 2
    assert int(ds.pr.notnull().sum()) == 2


def test_load_station_carries_metadata():
    meta = StationMetadata(name=STATION, latitude=-33.86, longitude=151.21)
    run = load_station(SAMPLE, meta)
    assert run.data.attrs["station_name"] == STATION
    assert run.data.attrs["latitude"] == -33.86
    assert not run.metadata.northern_hemisphere
    assert run.data.tasmax.attrs["units"] == "degC"
