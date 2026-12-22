title: there is no package called …
summary: An R package that Climpact for R needs is not installed. The message names it. Install that package, then start Climpact again.
hint: package or namespace load failed for 'SPEI'

## What it means {#meaning}

Climpact for R uses about thirty R packages. One is missing, or its installation failed
earlier without being noticed. The name to look at is the **last** one in the message:

`package or namespace load failed for 'SPEI' … there is no package called 'lmomco'`

Here SPEI is installed. The missing package is lmomco, which SPEI needs.

## How to fix it {#fix}

1. In R, install the package that is named: `install.packages("lmomco")`.
2. **Read the output to the end.** If it says `had non-zero exit status`, the package was not
   installed, and the lines above say why.
3. Load it to be sure: `library(lmomco)`. No message means that it works.
4. Start Climpact again. If it names another package, repeat.

**On Linux**, packages are often built on your computer and need system libraries first,
such as netCDF for ncdf4. The gridded scripts also need PROJ and UDUNITS: on Ubuntu,
`libproj-dev` and `libudunits2-dev`.

**PCICt and climdex.pcic** answer "is not available for this version of R", because CRAN, R's
package archive, no longer has them. Climpact's installer script
(`server/climpact.master.installer.r`) still asks CRAN for PCICt. Install that first, from
the older versions CRAN keeps, then run the script again:

```
install.packages("https://cran.r-project.org/src/contrib/Archive/PCICt/PCICt_0.5-4.4.tar.gz",
                 repos = NULL, type = "source")
```

**climdex.pcic.ncdf** must be the version that comes with Climpact. The same script installs it,
on Linux and macOS only.

**After an R update** the packages of the old version are not found. Install them again.

## Without R {#here}

This app does not use R. Nothing has to be installed to use it in the browser. On your own
computer, [one command installs it](guide:command-line#install) with everything it needs.
It reads the same station files, metadata files and netCDF grids: see
[Coming from RClimDex or Climpact for R](guide:coming-from-r).
