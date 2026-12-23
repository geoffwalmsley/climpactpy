# Teaching pack: from a station file to a trend you can defend

A half-day exercise (3 hours 30 minutes) for people who keep or use daily station records, such
as staff of a national weather service. Nobody needs to program. It works with the network
turned off.

People take a station record from a spreadsheet to climate indices and trends. They find
the errors in it, see what the errors do, and meet a problem that the usual quality checks
do not show.

| File | For |
| --- | --- |
| [exercise.md](exercise.md) | the participants: the steps and the questions |
| [trainer-notes.md](trainer-notes.md) | you: the timetable, the answers and the points to draw out |
| [register.md](register.md) | the participants, but only after step 2: what the "paper register" says |
| [data/](data/) | the station files |

**The station files are altered on purpose. Use them for teaching only.** They were made from
real records, and must not be used as data for either place.

## What you need

- A computer for each person or pair, with a browser.
- Climpact for Python, **a version later than 0.3.0** (0.3.0 can't read these files as they
  are in the web app). `climpact-web --version` gives the version.
- The three files of step 1 and step 5 on each computer: `station_a.csv`, `station_b.csv` and
  `station_b_history.csv`. Keep `station_a_corrected.csv` and
  `station_b_before_the_change.csv` back until the exercise asks for them.
- `exercise.md` on paper or on the screen, and `register.md` on paper.

You read `trainer-notes.md` and do the whole exercise once yourself, on one of the computers
you will use. Allow two hours.

## Installing without the internet

Climpact works offline once it is installed. There are two ways to prepare a room. Do either
**before the day**, and test it with the network turned off.

### On every computer

You need one computer with the internet, of the same kind as those in the room: the same
system (such as 64-bit Windows) and the same version of Python. Mixed rooms need one folder
for each kind.

1. Get the Python installer from [python.org](https://www.python.org/downloads/), version 3.12
   or later, and install it. On Windows, tick **Add python.exe to PATH**.
2. Download Climpact and everything it needs into a folder, about 150 MB:

   ```sh
   python -m pip download climpact-web -d climpact-offline
   ```

3. Copy to a USB stick: the Python installer, the `climpact-offline` folder and this pack.
4. On each computer in the room, install Python from the stick. Then, in the folder that holds
   `climpact-offline`:

   ```sh
   python -m venv climpact
   climpact\Scripts\python -m pip install --no-index --find-links climpact-offline climpact-web
   climpact\Scripts\climpact-web
   ```

   On macOS and Linux, write `python3` for the first `python`, and `climpact/bin/` for
   `climpact\Scripts\`. An installed copy takes about 700 MB.

The last command starts Climpact and opens it in the browser. Leave its window open: closing
it stops Climpact.

### On one computer, for the whole room

If you can't install anything on the other computers, one can serve them all over a Wi-Fi
router that has no internet connection:

```sh
climpact-web --host 0.0.0.0 --port 8000
```

The others open `http://<the computer's address>:8000`, for example
`http://192.168.1.10:8000`. Each browser has its own workspaces, and nobody sees another
person's.

- The computer's firewall may ask whether to let the connections in. Say yes for this network.
- Do this only on a network you control. There is no password, and the connection is not
  encrypted. Use the files of this pack, not real data that is confidential.
- Stations are calculated one after another. The quality checks come back in seconds; the
  indices took about 10 seconds a station on a fast laptop, so 20 people who press the button
  together wait up to 4 minutes, and longer on an older computer. Turn off **Plots and PDF reports** when you add a station to
  make it shorter, or let people work in pairs.
- People must keep to one browser, and not a private window: the workspace belongs to it.

## Changing the pack

Use your own stations if you can: people learn more from a record they know. `make_files.py`
shows how the errors were planted, and `python docs/teaching/make_files.py` makes the files
again. If you change them, the numbers in the trainer's notes change too.

`exercise.md`, `register.md`, `trainer-notes.md` and this page are under the
[Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/) licence (CC BY
4.0). You may translate, shorten, change and share them, also for paid courses, if you say
that they come from Climpact for Python and that you changed them. The rest of the repository,
`make_files.py` included, is under the GPL.

The station files were made from records of the US National Weather Service in
[GHCN-Daily](https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily)
(NOAA), which are in the public domain.

If you teach with it, please [open an issue](https://github.com/geoffwalmsley/climpactpy/issues)
and say what worked and what didn't.
