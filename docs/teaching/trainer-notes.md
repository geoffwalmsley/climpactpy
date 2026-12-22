# Trainer's notes

Participants should not see this page before the end.

The aim is not to learn every button. It is three habits: **look at the data before the
index, read a trend with its range, and ask what happened to the station.**

## Timetable

| Minutes | Step | Watch for |
| --- | --- | --- |
| 25 | 1. Read the file | People who press on without reading the preview |
| 45 | 2. Check the quality | Hand out `register.md` after question 2.3 |
| 30 | 3. What the errors do | Hand out `station_a_corrected.csv` at point 4 |
| 15 | Break | |
| 35 | 4. Read the trends | Everybody puts the base period back at the end |
| 40 | 5. A clean file that misleads | Hand out `station_b_before_the_change.csv` after question 5.5 |
| 20 | 6. Write it up | Two or three people read theirs aloud |

That is 3 hours 30 minutes. If you are short of time, leave out the change of base period in
step 4. Don't leave out step 5.

Warn people not to open the CSV files in a spreadsheet and save them. With American settings,
Excel turns `02/01/1961` into 1 February. This is a good story to tell in step 1.

## The stations

**Station A** is Phoenix, Arizona, 1961 to 2020, with six errors planted. **Station B** is
Minneapolis-St Paul, Minnesota, with its minimum temperatures raised by 1.5 °C until 31 May
1992, as if it had moved from a warm town centre to an open airfield on 1 June. The real station
did not. People may recognise the coordinates; that does no harm.

## Step 1

- **1.1** In January: day, month, year. Row 14 has 13/01/1961, and there is no month 13. Climpact
  says so under **Dates**. Had no day been above 12, it would have asked.
- **1.2** Two things: blank cells, and −999, 24 times. Climpact asks you to check it.
- **1.3** The coldest day would be −999 °C, and every mean and percentile would be wrong. An
  unnoticed code for missing is one of the most common errors in climate files.

## Step 2

**2.1** 1996, with 12 days of temperature missing in February. A month with more than 3 missing
days gets no value, and then the year gets none either.

**2.2** The page says "Usable. 4 values look wrong", with 39 worth a look.

| Date | Where it is listed | What happened |
| --- | --- | --- |
| 9 July 1985 | TN ≥ TX, Low maximum, Large day-to-day change, daily range | 41.7 typed as 14.7: **two digits swapped** |
| 20 November 2003 | TN ≥ TX, daily range | **The maximum and minimum swapped** |
| 3 January 2005 | Out of range, Heavy rain days | 20.8 typed as 208: **the decimal point lost** |
| 8 March 2009 | Repeated date | **Typed twice**, the second time with the next day's values. Climpact uses the last row, which is the wrong one |
| 4 to 12 December 2011 | Same TX 6+ days | **A stuck thermometer**, or a value copied down. The minimum changes every day |
| 14 August 1990 | Low maximum | **Real**: 30.5 mm of rain fell, and cloud and rain keep a day cool |
| 8 September 2014 | Heavy rain days | **Real**: the wettest day on record |

One error can be on several lists. Two clues work nearly every time: the days on either side,
and the other two values of the same day.

**2.3** No. In a dry place most real storms look unusual, and only one of the 22 is an error.
Deleting them would delete the extremes that the indices measure.

**2.4** The register confirms the first five and clears the last two. Many people call 1990 or
2014 an error. Many miss December 2011, because each value alone looks normal.

**2.5** Nothing: a blank. The thermometers were away. Never fill a gap with a guess, a mean or a
zero.

## Step 3

| | With errors | Corrected |
| --- | --- | --- |
| Rx1day in 2005 (mm) | 208 | 23.6 |
| PRCPTOT in 2005 (mm) | 361.5 | 174.3 |
| The year with the wettest day on record | 2005 | 2014 (83.8 mm) |
| TXx in 1996 (°C) | none | none |
| Trend of Rx1day, per decade | +0.4, not significant | +0.2, not significant |
| Trend of TN90p, warm nights, per decade | +3.54, significant | +3.54, significant |

- **3.1** The record and the values of single years changed a lot: 2005 falls from the 3rd
  wettest year to the 32nd. The trends hardly move. Climpact's trend (Sen's slope) is the median
  of the slopes between every pair of years, so one wild year has little weight. A straight-line
  fit (least squares) to Rx1day would have gone from +0.6 to +2.1 mm per decade.
- **3.2** 208 mm in January 2005, about ten times the truth. Records and return periods are what
  a single error hurts most.
- **3.3** The rain was measured in February 1996, and the temperature was not. Each variable is
  judged by itself.

## Step 4

With the base period 1971 to 2000, on the corrected file:

| Index | What it counts | Trend per decade | 95% interval | Significant? |
| --- | --- | --- | --- | --- |
| TXx | the hottest day of the year, °C | +0.32 | 0.15 to 0.48 | yes |
| TR | nights that stay above 20 °C | +10.83 | 8.00 to 13.33 | yes |
| TN90p | warm nights, % of days | +3.54 | 3.00 to 4.16 | yes |
| FD | days with frost | −0.71 | −1.18 to 0.00 | no |
| Rx1day | the wettest day of the year, mm | +0.2 | −1.4 to 2.0 | no |

- **4.1** For example: "Every ten years the city has had about 11 more nights that stay above
  20 °C. It now has about two months more of them each year than in the 1960s." The range (8 to 13) belongs in the report.
- **4.2** Not significant means that these data can't tell a change from chance. The range runs
  from −1.4 to +2.0 mm per decade, so a real rise or fall can hide in it. Say "no clear change",
  not "no change".
- **4.3** TN90p falls from +3.54 to +2.28 per decade, because the later base period is itself
  warmer, so fewer nights count as warm. With 1961 to 1990 it would be +4.90. TXx, TR, FD and
  Rx1day stay the same: they don't use the base period.
- **4.4** The base period first, then the years covered and the definition of the index.

**A point to raise.** These numbers don't say why. The city around the station
grew several times larger in these 60 years, and cities keep their nights warm. A trend is what happened at the
thermometer. The cause is another question.

## Step 5

**5.1** It is real. A storm that people there still call the "superstorm" flooded the Twin Cities
in the night of 23 July 1987
([Minnesota DNR](https://www.dnr.state.mn.us/climate/journal/870723_24_superstorm.html)). The
same week was very wet, and newspapers and neighbouring stations would confirm it. Set this
beside the 208 mm of Station A: the check flags both, and only a person can tell them apart.

**5.2** Most people say, reasonably, that warm nights, tropical nights and frost days show no
clear change. Only TNn rises. Don't correct them yet.

**5.3** Around 1972, 1992 and 1997.

**5.4** The one around May 1992. The station moved from the town hall to the airport on 1 June
1992, and the nights became colder overnight in the record, though not in the town. Two tests,
Pettitt and PMF, put the break in the right month. They make it 2.2 and 2.6 °C; the true step is
1.5 °C. The date is often better than the size.

**5.5** We don't know. The history says nothing, and they are in the file of the station that did
not move too. The maximum has one around 1997 as well, which a change of the minimum thermometer
alone would not give. The climate itself also has jumps. Compare with neighbouring stations: a
change that they share is weather, and one that only this station has is the station.

**5.6**

| Trend per decade | Station B | Station B not moved |
| --- | --- | --- |
| TNn | +0.89, significant | +1.26, significant |
| TN90p | +0.27, not significant | +1.58, significant |
| TR | 0.00, not significant | +2.07, significant |
| FD | −1.59, not significant | −4.29, significant |
| TXx | 0.00, not significant | 0.00, not significant |
| PRCPTOT | +31.0, significant | +31.0, significant |

The move hid the rise in warm nights and tropical nights and the fall in frost days: about four
fewer frost days each decade. It left alone the indices made from the maximum and the rain,
since only the minimum was changed. (In a real move the maximum and the rain often change too.)

**This is the main point of the day.** Six visible errors in Station A changed no trend that
matters. One quiet change in Station B, which no check of single values can see, changed the
answer.

**5.7** Keep the station's history, and look for more of it. Compare with neighbours. Use only the
years since the last break. Or have the series adjusted, with a tool made for it and neighbouring
stations; Climpact finds breaks but does not adjust data. If none of these is possible, say so in
the report.

## Step 6

A good answer for Station B: "The nights at Station B show no clear change in frost days since
1961 (−1.6 per decade, range −3.3 to +0.3). The station moved in June 1992, and the move made its
nights look colder, so warming may be hidden. The series should be compared with neighbouring
stations and adjusted before it is used."

Look for a number with its range, one honest limit, and a next step. Send back "the climate has
changed significantly" with nothing after it.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| "This workspace is not here" | The page was opened in another browser, or a private window was closed. Go back to the first browser, or start again: it takes 5 minutes |
| Somebody used **Replace file** for the corrected station | That works, but there is nothing to compare with. Add `station_a.csv` again with **Add stations** |
| Numbers that differ from these pages | Check the base period (1971–2000), the latitude and the file. If they are the same, [tell us](https://github.com/geoffwalmsley/climpactpy/issues) |
