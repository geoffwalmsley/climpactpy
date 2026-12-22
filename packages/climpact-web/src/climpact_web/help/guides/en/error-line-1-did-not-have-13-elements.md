title: line 1 did not have 13 elements
summary: The batch metadata file has a line with too many or too few columns. Most often a file name has a space in it.
hint: line 1 did not have 12 elements · Disconnected from the server

## What it means {#meaning}

When you process several stations, Climpact reads a metadata file with 12 columns, separated
by spaces or tabs. The message is about that file, not about your station files.

| Message | What is in the metadata file |
| --- | --- |
| `line 1 did not have 13 elements` | One of the first lines has 13 values. A name such as `new york.txt` counts as two |
| `line 2 did not have 12 elements` | A value is missing on that line |
| `line 1 did not have 12 elements` | A value is missing, or the file has commas between the values |
| `scan() expected 'a real', got 'york.txt'` | A file name with a space in it |
| `scan() expected 'a real', got '52,5'` | A decimal comma in the latitude or longitude |
| `scan() expected 'an integer', got '3.5'` | A decimal where a whole number belongs |

**The line in the message is not always the line that is wrong.** With 13, look for the line
that is too long; line 1 may be correct. Lines are counted from the first station, without
the line of column names.

**"Disconnected from the server"** in the batch page can have the same cause: Climpact
reads the metadata file at that point, and an error there ends the session. Check the
metadata file first.

## How to fix the file {#fix}

- **Rename station files that have a space in their name**, for example to `new_york.txt`,
  and change the name in the metadata file too.
- **Give every line all 12 values**, in the order of the
  [metadata file format](guide:format-batch-metadata). Don't leave one blank.
- **Use spaces or tabs, not commas**, and a point for decimals.
- **Keep the line of column names.** Without it, the first station is taken for the names
  and is left out, with no message.

## If it runs but a station has no results {#no-results}

Climpact skips a station when the name in the metadata file differs from the name of the
file, even in one capital letter. It still ends with "no errors detected". Compare the two
names.

If the whole batch stops at one station with `invalid 'col.names' specification`, that
station has [too little data in the base period](guide:error-less-than-a-year-of-tmax-data).

## In this app {#here}

[Add stations](url:stations:add) takes the same metadata file together with the station
files, and shows what it read for each station before anything is calculated. The file
needs the same 12 columns. On the command line, `climpact batch` names the line that is wrong
and says how many values it has. A station whose file is not found is reported, and one bad
station does not stop the others. See [Batch processing](guide:batch).
