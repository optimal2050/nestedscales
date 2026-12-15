# Recast data to several frames in one table

Runs
[`recast_scale()`](https://optimal2050.github.io/nestedscales/r/reference/recast_scale.md)
once per frame and binds the results, so members of several frames share
one column: a parent and its children side by side, as in tables
published with subtotals.

## Usage

``` r
recast_frames(
  data,
  x,
  frames = NULL,
  source = NULL,
  key = NULL,
  values = NULL,
  rule = NULL,
  ...
)
```

## Arguments

- data:

  The data to recast, in any supported backend, with a column named by
  `key` plus one or more numeric value columns; other columns are
  preserved as identifiers.

- x:

  The
  [`NestedScale`](https://optimal2050.github.io/nestedscales/r/reference/NestedScale.md)
  the codes in `data` belong to.

- frames:

  Frame names of `x` to recast to, in the order the result should list
  them. `NULL` (default) takes every frame of the scale.

- source:

  Frame name the codes belong to. `NULL` (default) is inferred: `key`
  when it is a frame name, else the single frame name appearing among
  the data's columns.

- key:

  Name of the code column in `data`. Defaults to `source` when that
  column exists, otherwise the name of the scale's leaf column.

- values:

  Character vector of value columns to convert. Default: all numeric
  columns other than the key, the scale's frame columns, the columns in
  `ids` and the registered identifiers (`year`, and any column
  registered with `register_scale_rule(param, "identifier")`). With one
  unnamed `rule` and more than one such column the call is an error:
  name the value columns here, or the identifiers in `ids`.

- rule:

  One of
  [`SCALE_RULES`](https://optimal2050.github.io/nestedscales/r/reference/SCALE_RULES.md)
  applied to every value column, or a named vector with one entry per
  column; `NULL` (default) looks each column up with
  [`get_scale_rule()`](https://optimal2050.github.io/nestedscales/r/reference/get_scale_rule.md).
  A column with neither an explicit rule nor a registry entry is an
  ERROR – there is deliberately no fallback (a silently guessed rule is
  a silent unit error).

- ...:

  Passed to
  [`recast_scale()`](https://optimal2050.github.io/nestedscales/r/reference/recast_scale.md):
  `weight`, `ids`, `na_action`, `missing_sources`, `diagnostics`,
  `collect`, and what it passes on in turn. `target`, `parent` and
  `batch` are not accepted.

## Value

A table in the input's class with columns
`c("frame", "member", identifiers, values)`: one block of rows per
frame, in the order of `frames`. `member` is character and is not bound
to the scale, since it holds codes of more than one frame. Lazy in, lazy
out; a lazy result is a union of queries, whose row order the backend
decides.

## Details

Each block is exactly what
[`recast_scale()`](https://optimal2050.github.io/nestedscales/r/reference/recast_scale.md)
returns for that frame, so a frame above the source is aggregated and a
frame below it is split, both by the rule of each value column. The
source frame's own block is the data's rows for the members the scale
knows, unchanged. Rule `"share"` is refused: its result stays keyed at
the source frame. The data may not already have a column named `frame`
or `member`.

## Examples

``` r
s <- scale_example()
d <- data.frame(
  item = c("U1", "U2", "U3", "U4", "U5", "U6"),
  capacity = c(1, 2, 3, 4, 5, 6)
)

# Sector totals and the items they are made of, in one table
recast_frames(d, s, frames = c("sector", "item"), rule = "sum")
#>    frame member capacity
#> 1 sector      P       10
#> 2 sector      S       11
#> 3   item     U1        1
#> 4   item     U2        2
#> 5   item     U3        3
#> 6   item     U4        4
#> 7   item     U5        5
#> 8   item     U6        6
```
