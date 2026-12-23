# Exercise: from a station file to a trend you can defend

You have the daily records of two stations. Someone wants to know: **have the extremes
changed there?** You will read the files, check them, calculate the indices, and decide what
you can say.

You need Climpact open in your browser, and the files `station_a.csv`, `station_b.csv` and
`station_b_history.csv`. Words in **bold** are on the screen. Write your answers down: you will
need them at the end.

Three short names are used everywhere: **PR** is daily rain, **TX** the daily maximum
temperature and **TN** the daily minimum.

## Step 1. Read the file (25 minutes)

1. On the first page press **Get started**, then **Choose files**, and choose `station_a.csv`.
2. The page **Which column is which?** shows your file on the left, and how Climpact reads it
   in the middle.

**Questions**

- 1.1 Is `02/01/1961` in January or in February? How does Climpact know?
- 1.2 What does the file use for a missing value? How many times?
- 1.3 What would go wrong if −999 were read as a temperature?

3. Press **Read the file this way**. Give the station the latitude **33.43** and the longitude
   **-112.0**, and keep the name Station A. Press **Add 1 station and check it**.

## Step 2. Check the quality (45 minutes)

The **Quality** page opens. Climpact only points at values. It never changes them: you decide.

1. Read the sentence at the top, and look at **Coverage**.
2. Select each line under **Look wrong**, then each line under **Worth a look**. Beside the list
   you see the values, and the days around the one you select.

**Questions**

- 2.1 Which year has too many missing days? What will that do to its indices?
- 2.2 Fill in this table. For each value, decide: an error, or real weather? What do you think
  happened? What would you look at to be sure?

| Date | Where it is listed | What is odd | Error or real? | Your explanation |
| --- | --- | --- | --- | --- |
| 9 July 1985 | | | | |
| 20 November 2003 | | | | |
| 3 January 2005 | | | | |
| 8 March 2009 | | | | |
| 4 to 12 December 2011 | | | | |
| 14 August 1990 | | | | |
| 8 September 2014 | | | | |

- 2.3 There are 22 values under **Heavy rain days**. Should you delete them?

**Stop here.** Your trainer now gives you the paper register. Compare it with your table.

- 2.4 Which of your decisions would you change?
- 2.5 What should be in the file for 1 to 12 February 1996?

## Step 3. See what the errors do (30 minutes)

First calculate the file with its errors.

1. Press **Go to indices**. After a few seconds the table shows 80 indices, each with its
   trend.
2. Open **Rx1day**, the wettest day of each year, and then **PRCPTOT**, the total rain of the wet
   days. Write down the values for 2005, and the year of the **Record** on Rx1day.
3. Find the value of **TXx**, the hottest day, for 1996.

Now the corrected file. Your trainer gives you `station_a_corrected.csv`, with the register's
values.

4. Press **Add stations** and add the file, with the name **Station A corrected** and the same
   latitude and longitude. The columns are the same, so Climpact doesn't ask about them again.
5. Look at the same values, and then at **Trends across stations**. It is on the workspace's **Overview**: the link at the top left.

| | With errors | Corrected |
| --- | --- | --- |
| Rx1day in 2005 (mm) | | |
| PRCPTOT in 2005 (mm) | | |
| The year with the wettest day on record | | |
| TXx in 1996 (°C) | | |
| Trend of Rx1day, per decade | | |
| Trend of TN90p, warm nights, per decade | | |

**Questions**

- 3.1 Which results did the errors change a lot? Which hardly at all? Why?
- 3.2 A newspaper asks for the wettest day on record. What would you have said with the first
  file?
- 3.3 Why is there no TXx for 1996 in either file, but there is a PRCPTOT?

## Step 4. Read the trends (35 minutes)

Use **Station A corrected**. A trend is given as the change in ten years, with a range: the
**95% interval**. When the range includes zero, the data can't tell the trend from chance, and
the trend is "not significant".

1. Find these in the table and fill it in.

| Index | What it counts | Trend per decade | 95% interval | Significant? |
| --- | --- | --- | --- | --- |
| TXx | | | | |
| TR | | | | |
| TN90p | | | | |
| FD | | | | |
| Rx1day | | | | |

**Questions**

- 4.1 Say the trend of TR in one sentence that a mayor would understand.
- 4.2 "Rx1day is not significant, so heavy rain has not changed." What is wrong with that
  sentence?

2. TN90p compares each night with what was normal in the **base period**, which is 1971–2000. On
   the **Overview** open **Workspace settings**, edit the base period to **1991 to 2020**,
   and apply. Every station is calculated again. Look at the same five indices.

**Questions**

- 4.3 Which trends changed, and which stayed the same? Why?
- 4.4 You compare your station with a published study. What must you check first?

3. Put the base period back to **1971 to 2000**.

## Step 5. A clean file that misleads (40 minutes)

1. Add `station_b.csv`, with the name **Station B**, the latitude **44.88** and the longitude
   **-93.23**.
2. Go through its **Quality** page as you did in step 2.

**Questions**

- 5.1 One value looks wrong: 232.4 mm of rain on 23 July 1987. Is it? What do the days around it
  tell you, and what would you look for?
- 5.2 Look at the trends of **TNn**, **TN90p**, **TR** and **FD**. What would you say about the
  nights at this station?

3. On Station B's Quality page, look under **Possible breaks**, and select **TN monthly**.

- 5.3 Around which years might something have changed?

4. Open **Workspace settings**, then edit **Break detection**. Under **Station history** choose
   `station_b_history.csv`, and apply. Go back to **TN monthly**.

- 5.4 Which break does the history explain? What happened, and did it make the nights look
  warmer or colder?
- 5.5 What about the other breaks? What could you do to find out?

**Stop here.** Your trainer now gives you `station_b_before_the_change.csv`: the same station,
if it had never moved.

5. Add it with the name **Station B not moved** and the same latitude and longitude. Compare the
   two in **Trends across stations**.

| Trend per decade | Station B | Station B not moved |
| --- | --- | --- |
| TNn | | |
| TN90p | | |
| TR | | |
| FD | | |
| TXx | | |
| PRCPTOT | | |

**Questions**

- 5.6 Which trends did the move hide? Which did it leave alone, and why?
- 5.7 With your own stations nobody gives you the second file. What can you do?

## Step 6. Write it up (20 minutes)

Write three sentences for your director about **one** of the stations:

1. what has changed, with its number and range;
2. what the data can't tell you;
3. what should be done before the result is used for a decision.

Read them to your neighbour. Would they stand up to a question from a journalist?
