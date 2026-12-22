title: line 5 did not have 6 elements
summary: A line of the station file does not have six values. The number is the line to look at. The same step gives other messages for dates, commas and text it cannot read.
hint: scan() expected 'a real', got … · more columns than column names

## What it means {#meaning}

Climpact reads a station file as six columns separated by spaces: year, month, day,
precipitation, maximum temperature, minimum temperature. When a line cannot be read that
way, it stops with "Error reading table data in file" and the reason:

| Message | What is in the file |
| --- | --- |
| `line 5 did not have 6 elements` | Line 5 has a value missing, or one too many |
| `more columns than column names` | More than six values in the first lines. Often decimal commas: `3,7` is read as two values |
| `scan() expected 'a real', got 'N/A'` | Text where a number belongs. The message shows the text it found |
| `scan() expected 'a real', got '1961-1-2'` | The date is in one column. Climpact needs year, month and day in three |
| `scan() expected 'a real', got '1961;1;2;…'` | Semicolons between the values, as in a CSV file from Excel in many countries |
| `scan() expected 'a real', got '"1961"'` | Quotation marks around the values |

## How to fix the file {#fix}

- **Open it in a text editor**, not in a spreadsheet, and go to the line in the message.
- **A missing value is -99.9**, not a blank: `1961 1 5 -99.9 3.7 -0.6`.
- **Write decimals with a point**: 3.7, not 3,7.
- **Separate the values with spaces or tabs**, without quotation marks.
- If every line has the same problem, change it where the file was made. In a spreadsheet,
  put year, month and day in their own columns and save as text (tab delimited).

The [station file format](guide:format-station-file) has an example to compare with.

## One mistake that gives no message {#missing-codes}

A missing value written as -999 or -9999 is read as a temperature of -999 °C. No message
appears, and indices such as the coldest day are wrong. Look for these values under values
too large in the quality checks, and replace them with -99.9.

## In this app {#here}

[Add stations](url:stations:add) reads the same files, and these problems need the same
corrections. It lists every problem with its line, not only the first, and warns about -999,
-9999 and similar values. `climpact run` gives the same warning.

If your data are in a spreadsheet or a CSV export, [`climpact convert`](guide:command-line#convert)
can make the station file for you. It reads dates in one column, semicolons, decimal commas
and other missing-value codes.
