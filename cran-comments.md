## Update

This is an update of 'nestedscales' from 0.3.0 to 0.4.0.

It follows 0.3.0 after a short interval because it closes a way to get a
wrong result without a message: when the value columns were not named, one
conversion rule was applied to every numeric column of a table, including
numeric columns that identify rows (a plant number, a vintage). Such a call
now stops and asks for the value columns or the identifier columns.

Changes, listed in NEWS.md:

* The conversion functions stop when one unnamed rule would apply to more
  than one numeric column. No package on CRAN depends on 'nestedscales'.
* New: an `ids` argument that names numeric identifier columns, a way to
  register a column as an identifier, and `recast_frames()`, which converts
  a table to several levels in one call.

## R CMD check results

0 errors | 0 warnings | 0 notes

The package is pure R with no compiled code and no system requirements.

## Test environments

* Windows 11, R 4.6.2 (local, `--as-cran`)
* win-builder, R-devel
* R-hub: linux (R-devel), ubuntu-release, macos-arm64 (R-devel)
