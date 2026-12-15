# nestedscales API

The language-neutral contract every binding implements. Each function
has the **same name and argument order** in every language, and is
called as a free function: `scale_frames(s)` in R and Julia,
`ns.scale_frames(s)` in Python, `nestedscales::scale_frames(s)` in C++.

Correctness is checked against the R package: `specs/goldens/generate.R`
writes the cases, and every binding replays them.

## Type mapping

| Concept | R | Python |
|----|----|----|
| scale | S7 `NestedScale` | frozen dataclass `NestedScale` |
| table | `data.frame` / lazy arrow | `pyarrow.Table` (accepts polars, pandas) |
| character vector | `character` | `list[str]` (a bare `str` is one element) |
| missing | `NULL` / `NA` | `None` |
| verdict with evidence | logical + attribute `offenders` / `sizes` | `Verdict(ok, offenders, sizes)`; truthy, `== bool` |
| error | [`stop()`](https://rdrr.io/r/base/stop.html) | `NestedScalesError` (a `ValueError`) |
| warning | [`warning()`](https://rdrr.io/r/base/warning.html) | `NestedScalesWarning` |
| summary | `summary(x)` of a scale or a product | `scale_summary(x)`: a `ScaleSummary` or a `ProductSummary` |
| print | `print(x)` | `str(x)`; `repr(x)` is the one-line [`format()`](https://rdrr.io/r/base/format.html) |
| reserved word as argument name | `class` | `cls` (`read_scale(cls=)`, `register_scale_class(cls)`) |
| arguments after `...` | named | keyword-only |
| subclass hook | S7 generic | `functools.singledispatch` |
| source / target argument | `source` / `target` | `source` / `target` |
| named vector argument (`rule = c(a = "sum")`) | named vector or list | `dict` |
| lazy input | arrow Dataset / dtplyr | `pyarrow.dataset.Dataset`, polars `LazyFrame` |
| `x[frame, member]` | `[.NestedScale` | `x[frame, member]` (`__getitem__`) |
| dense array | `array` with dimnames | `numpy.ndarray`; labels are [`scale_members()`](https://optimal2050.github.io/nestedscales/r/reference/scale_members.md) |

Code vocabularies (`scale_members`, children, parents) are in canonical
member order everywhere.

Row order. The data verbs return rows in an order that is part of the
contract, the same in every binding:

| Verb | Row order |
|----|----|
| `recast_scale`, `recast_from_leaves`, `recast_crosswalk(targets=)` | completed to the full target vocabulary: identifier groups in their order of first appearance in the data, target codes in member order (the order of `targets`), a missing-target row last |
| `recast_scale` with a share rule | the same, over the members of `source` |
| `recast_crosswalk` without `targets` | the observed targets, sorted by the identifier columns and then by the target code |
| `recast_to_leaves` | the rows of the data in their order, and for each the leaves of its member in leaftable order |
| `join_scale`, `convert_scale` | the rows of the data, unchanged |
| `as_scale_table` | member order |
| any of them on a lazy input without `collect = TRUE` | the observed rows only, in no defined order (R returns the query) |

Where a table is sorted by codes rather than by position – the structure
tables (`scale_family`, `scale_ancestry`, `scale_map`, `scale_share`),
the registries, and `recast_crosswalk` without `targets` – Python sorts
by code point and R in the session locale, so two bindings can differ in
the order of codes that mix cases or non-ASCII letters; compare such
rows as sets.

Error and warning messages are kept verbatim across bindings.

Choice arguments (`na_action`, `diagnostics`, `missing_sources`,
`tables`, `format`, `class`, a rule name) take an exact value or a
unique prefix of one, as R’s
[`match.arg()`](https://rdrr.io/r/base/match.arg.html) does, in every
function of both bindings. Anything else is an error that lists the
choices; Python’s names the argument.

Member codes are strings. Where a function takes member codes, a number
is read as its code (`1` as `"1"`), as the columns of a leaftable are.

Missing values follow R: an aggregate over a group containing a missing
value is missing, and a target whose sources are only partly present in
the data is missing (the partial-source law). A lazy input returns the
observed target members only unless `collect = TRUE`; a materialised
result is completed to the full target vocabulary.

Known differences:

- a filtered scale whose codes are too long to list is named with a hash
  of them; R uses
  [`rlang::hash()`](https://rlang.r-lib.org/reference/hash.html), which
  cannot be reproduced outside R, so such names differ between bindings;
- R’s YAML writer stores named numbers (`coverage`, `parent_totals`, a
  Calendar’s `tokens`) as bare sequences rounded to 7 digits; the Python
  reader maps them back onto the declared weights and recomputes
  coverage from the parent totals, and the Python writer stores named
  mappings at full precision;
- a YAML definition holds numbers at 7 significant digits when R writes
  it, which is coarser than the tolerance the coverage of a sample is
  checked with: Python restores a coverage that is within that rounding
  of the leaftable’s share of the parent total, and so reads YAML
  definitions of samples that R itself refuses;
- a value column that is not numeric is refused by Python before any
  computation (`value column(s) must be numeric`); in R the same call
  fails inside the aggregation;
- an infinite number in `meta`, or in a table written inline, is an
  error in Python
  ([`write_scale()`](https://optimal2050.github.io/nestedscales/r/reference/write_scale.md));
  R writes it as `null`;
- a scale function given a product reports it in both bindings; R’s
  message goes on to name
  [`product_leaves()`](https://optimal2050.github.io/nestedscales/r/reference/product_leaves.md),
  which Python does not have, and Python’s stops before that;
- Python reads the named levels of a pandas index as columns, ahead of
  the others; an unnamed index is not data.

## Functions

Status: **R** = in the R package; **Py** = in the Python binding.

Signatures are the agreed ones. Three renames landed in R 0.2.0 with no
deprecation aliases (the R package is pre-1.0), matching Python:

- `from` / `to` became `source` / `target` everywhere: frames, scales,
  crosswalk columns, navigation, and the leaf-pair columns. In
  [`recast()`](https://optimal2050.github.io/nestedscales/r/reference/recast.md),
  the scale argument is `scale` and the source frame `source`;
- the `clear_*` functions take `name` (registry names or keys) and
  `scope`;
- the backend helpers `.ms_*` became the `backend_*` functions below.

### Construct and inspect

| Function | Arguments | Returns | R | Py |
|----|----|----|----|----|
| `NestedScale` | `leaftable, frames, members, leaf="leaf", meta, attributes, aliases, labels` | the class; built with [`scale_from_leaftable()`](https://optimal2050.github.io/nestedscales/r/reference/scale_from_leaftable.md) | ✓ | ✓ |
| `scale_from_leaftable` | `leaftable, frames, leaf=NULL, weights=NULL, default_weight=NULL, members=NULL, name="", desc="", attributes=NULL, aliases=NULL, labels=NULL, ...` | scale | ✓ | ✓ |
| `scale_example` |  | scale (7 leaves) | ✓ | ✓ |
| `scale_example2` |  | scale (4 leaves) | ✓ | ✓ |
| `is_valid_frame` | `x` | logical per name | ✓ | ✓ |
| `scale_frames` | `x, finest=FALSE` | names, coarsest first | ✓ | ✓ |
| `scale_members` | `x, frame=NULL` | codes at a frame (default: leaves) | ✓ | ✓ |
| `scale_rank` | `x, frame` | 1 = coarsest; leaf column = n+1; else missing | ✓ | ✓ |
| `scale_leaf_frame` | `x` | the frame whose members are the leaves, or the leaf column | ✓ | ✓ |
| `scale_leaf_column` | `x` | name of the leaf column | ✓ | ✓ |
| `scale_leaftable` | `x` | table | ✓ | ✓ |
| `scale_weights` | `x` | weight column names | ✓ | ✓ |
| `scale_residuals` | `x, frame=NULL` | frame → codes, or codes | ✓ | ✓ |
| `scale_coverage` | `x, weight=NULL` | weight → fraction, or one fraction | ✓ | ✓ |
| `scale_vocab` | `x` | dimension words for messages | ✓ | ✓ |
| `scale_payload_slice` | `x, i` | `x` with payload subset | ✓ | ✓ |
| `scale_payload_collapse` | `x, map` | `x` with payload collapsed by `map` (old row → new row, missing = dropped); default identity | ✓ | ✓ |
| `scale_alias_property` | `name` | alias property for subclasses | ✓ | ✓ |
| `scale_id` | `x` | `"<name>@<hash>"`: the name and the first 8 hex digits of the MD5 of the canonical structure text (the same string in every binding) | ✓ | ✓ |
| `scale_tree` | `x` | table `part, parent, kind, shape, mark, verb, note`; `mark` = `fixed`, `derived`, `mutable` | ✓ | ✓ |
| `scale_payload_parts` | `x` | rows a subclass adds to [`scale_tree()`](https://optimal2050.github.io/nestedscales/r/reference/scale_tree.md) (subclass hook; default none) | ✓ | ✓ |
| `scale_set_props` | `x, check=FALSE, ...` | a copy of `x` with fields replaced, not validated unless asked; for subclass hooks | `S7::set_props(.check = FALSE)` | ✓ |
| `scale_validate` | `x` | `x`, validated | [`S7::validate()`](https://rconsortium.github.io/S7/reference/validate.html) | ✓ |
| `scale_is` | `x` | logical | ✓ | ✓ |
| `scale_class` |  | the class | ✓ | ✓ |
| `summary` / `scale_summary` | `x` | summary object of a scale (`name, desc, frames, unassigned, n_leaves, weights, weight_totals, default_weight, coverage, sampled, parent_name, nesting, attributes, aliases, labels, source, vocab`; the three member tables as row counts) or of a product (`name, desc, axes, total, coverage, joint_coverage, joint_weights`; `axes` a table `axis, scale, frames, leaves, key, coverage`) | ✓ | ✓ |

### Navigate

| Function | Arguments | Returns | R | Py |
|----|----|----|----|----|
| `scale_family` | `x, parent=NULL, child=NULL` | table `parent_frame, parent, child_frame, child` | ✓ | ✓ |
| `scale_ancestry` | `x` | same table, all frame pairs | ✓ | ✓ |
| `scale_nests` | `x, parent, child` | verdict, `offenders` | ✓ | ✓ |
| `scale_crosses` | `x, a, b` | verdict, `offenders` | ✓ | ✓ |
| `scale_is_uniform` | `x, frame, weight=NULL, tolerance=1e-9` | verdict, `sizes` | ✓ | ✓ |
| `scale_children` | `x, frame, member, target=NULL` | codes | ✓ | ✓ |
| `scale_parents` | `x, frame, member, target=NULL` | codes | ✓ | ✓ |
| `scale_descendants` | `x, frame, member, target=NULL` | table `frame, member` | ✓ | ✓ |
| `scale_ancestors` | `x, frame, member, target=NULL` | table `frame, member` | ✓ | ✓ |

### Rules

| Function | Arguments | Returns | R | Py |
|----|----|----|----|----|
| `SCALE_RULES` |  | `sum, weighted_mean, mean, copy, sd, share, logshare` | ✓ | ✓ |
| `register_scale_rule` | `param, rule, weight=NULL, scope=NULL` | the entry | ✓ | ✓ |
| `get_scale_rule` | `param, scope=NULL` | entry `rule, weight, scope`, or missing | ✓ | ✓ |
| `list_scale_rules` | `scope=NULL` | table `param, rule, weight, scope` | ✓ | ✓ |
| `clear_scale_rules` | `name=NULL, scope=NULL` | nothing | ✓ | ✓ |

A rule name may be a unique prefix (`"weighted"`), as with R’s
[`match.arg()`](https://rdrr.io/r/base/match.arg.html). A scoped lookup
falls back to the unscoped entry. A value column with no rule (explicit
or registered) is an error.

### Maps

| Function | Arguments | Returns | R | Py |
|----|----|----|----|----|
| `scale_leaf_pairs` | `x, source, target, weight=NULL, ...` | table `source, target, w` (subclass hook) | ✓ | ✓ |
| `scale_map` | `x, source, target, weight=NULL, by=character(), ...` | crosswalk | ✓ | ✓ |
| `scale_map_between` | `source, target, weight=NULL` | crosswalk | ✓ | ✓ |
| `register_scale_map` | `x, source, target, map` | registry key | ✓ | ✓ |
| `register_scale_map_between` | `source, target, map` | registry key | ✓ | ✓ |
| `get_scale_map` | `x, source, target` | map, or missing | ✓ | ✓ |
| `get_scale_map_between` | `source, target` | map, or missing | ✓ | ✓ |
| `list_scale_maps` |  | table `key` | ✓ | ✓ |
| `clear_scale_maps` | `name=NULL` | nothing | ✓ | ✓ |

A crosswalk has columns
`<source label>, <target label>, n_from, n_overlap, w, w_from` (plus any
`by` columns first). `n_from` and `n_overlap` are 32-bit integers, `w`
and `w_from` doubles. A missing target label marks leaves the target
does not cover. The split share of `sum` disaggregation is `w / w_from`;
with no weight column every leaf weighs 1, so it equals
`n_overlap / n_from`.

### Recast

| Function | Arguments | Returns | R | Py |
|----|----|----|----|----|
| `recast_scale` | `data, x, source=NULL, target, key=NULL, values=NULL, rule=NULL, weight=NULL, na_action="drop", parent=NULL, collect=NULL, diagnostics="auto", missing_sources="na", batch=NULL, batch_by=NULL, ids=NULL, ...` | table keyed at `target` (`source` for the share rules) | ✓ | ✓ |
| `recast_frames` | `data, x, frames=NULL, source=NULL, key=NULL, values=NULL, rule=NULL, ...` | table with `frame`, `member`, identifiers, values: one block of rows per frame | ✓ | ✓ |
| `recast_crosswalk` | `data, map, source, target, key=source, values=NULL, rule=NULL, ids=NULL, by=character(), targets=NULL, missing_sources="na", member="member", collect=NULL` | table keyed at `target` | ✓ | ✓ |
| `recast_to_leaves` | `data, x, source=NULL, key=NULL, values=NULL, rule=NULL, weight=NULL, attach_weight=TRUE, collect=NULL, ids=NULL` | table keyed at the leaves | ✓ | ✓ |
| `recast_from_leaves` | `data, x, target, key=NULL, values=NULL, rule=NULL, weight=NULL, na_rm=FALSE, na_action="drop", collect=NULL, ids=NULL` | table keyed at `target` | ✓ | ✓ |
| `recast` | `x, scale, ...` | dispatches on the scale | ✓ | ✓ |

A method of `recast` for a subclass is an S7 method on `(x, scale)` in
R. In Python it is registered with `recast.register(TheClass)` and
receives the scale first: `method(scale, x, ...)`.

A value column is numeric (integer, floating, decimal or logical).
`values` defaults to every numeric column other than the key, the frame
columns, the columns named in `ids` and the registered identifiers. An
identifier is registered with
`register_scale_rule(param, "identifier")`; `year` is one unless a rule
is registered for it. With `values` not given, one unnamed `rule` for
more than one such column is an error: the value columns are named in
`values`, or the numeric identifiers in `ids`. A column in both is an
error. `"identifier"` is a registry entry only and is not in
`SCALE_RULES`.

### Subset, collapse, attach

| Function | Arguments | Returns | R | Py |
|----|----|----|----|----|
| `filter_scale` | `x, frame, member, drop_empty_frames=FALSE` | scale (a sample) | ✓ | ✓ |
| `prune_scale` | `x, frame` | scale | ✓ | ✓ |
| `scale_share` | `x, frame, weight=NULL, within=NULL` | table | ✓ | ✓ |
| `join_scale` | `data, x, key=NULL, frame=NULL, attach=NULL, meta=FALSE, weight=NULL, as_factor=TRUE, collect=NULL, diagnostics="auto", labels=NULL` | `data` plus attached columns; `labels` adds `<name>.label` | ✓ | ✓ |
| `as_scale_array` | `data, x, value=NULL, frames=NULL, fill=NA, limit=1e7` | dense array | ✓ | one scale |
| `as_scale_table` | `a, x, value="value", frames=NULL, drop_na=TRUE` | table | ✓ | one scale |

`as_factor = TRUE` gives an R factor, and a dictionary column in Python.

### Attributes and aliases

Member attributes (a calorific value, an emission factor) and aliases
(alternative labels) are long tables on the scale keyed by
`(frame, member)`. Attributes are never weights and are never recast;
[`convert_scale()`](https://optimal2050.github.io/nestedscales/r/reference/convert_scale.md)
applies them row by row. A `kind` travels with every attribute row:
`property` is an invertible ratio, `factor` is one-way.

| Function | Arguments | Returns | R | Py |
|----|----|----|----|----|
| `SCALE_ATTRIBUTE_KINDS` |  | `property, factor` | ✓ | ✓ |
| `attach_attributes_scale` | `x, attributes, source=NULL, kind=NULL` | `x` with rows appended; an existing `(frame, member, attribute, source)` row is an error | ✓ | ✓ |
| `scale_attributes` | `x, attribute=NULL, frame=NULL, source=NULL, inherit=TRUE` | stored rows; with `frame=` one row per member and attribute, resolved along the hierarchy (`origin_frame`, `origin_member`) | ✓ | ✓ |
| `attach_aliases_scale` | `x, aliases, source=NULL` | `x` with rows appended | ✓ | ✓ |
| `scale_aliases` | `x, frame=NULL, source=NULL` | alias rows | ✓ | ✓ |
| `scale_match` | `x, labels, frame=NULL, source=NULL` | table `label, frame, member, method, candidates`; `method` = `exact`, `alias`, `ambiguous`, `none` | ✓ | ✓ |
| `attach_labels_scale` | `x, labels, variant=NULL, default=NULL, overwrite=FALSE` | `x` with display names added; table columns `frame, member, variant, label`, `member` = NA names the frame | ✓ | ✓ |
| `scale_labels` | `x, frame=NULL, variant=NULL` | label rows | ✓ | ✓ |
| `scale_label` | `x, members, frame, variant=NULL` | one display name per code; the code where there is none | ✓ | ✓ |
| `convert_scale` | `data, x, attribute, from_unit, to_unit, key=NULL, frame=NULL, values=NULL, source=NULL, na_action="error", collect=NULL` | `data` with value columns converted plus `<attribute>` and `<attribute>.origin_frame` | ✓ | ✓ |

### Backends

For dimension packages: accept the same inputs as the core verbs and
return results in the caller’s type.

| Function | Arguments | Returns | R | Py |
|----|----|----|----|----|
| `backend_of` | `data, arg="data"` | the backend (errors on an unsupported input) | ✓ | ✓ |
| `backend_is_lazy` | `backend` | logical | ✓ | ✓ |
| `backend_schema` | `data, backend=NULL` | column names and types, no scan | ✓ | ✓ |
| `backend_scan` | `data, backend=NULL, columns=NULL, filter=NULL` | the needed columns and rows, in memory | internal | `nestedscales.extend` |
| `backend_pull` | `table` | an in-memory table | ✓ | ✓ |
| `backend_restore` | `table, backend, collect=NULL` | the caller’s type | ✓ | ✓ |
| `backend_bind_rows` | `parts` (R also `use_dt`) | one table | ✓ | ✓ |
| `backend_distinct` | `data, columns, backend=NULL` | distinct rows of `columns`, first-appearance order, in memory | internal | `nestedscales.extend` |
| `backend_lazy` | `data, backend=NULL` | a dplyr carrier for a pipeline (R’s lazy lift; Python has no need for it) | ✓ | — |

`backend_scan` and `backend_distinct` are not exported by R (they are
internal there) and are not top-level exports in Python: they live in
`nestedscales.extend` (and in `nestedscales.backend`), see the next
section.

### For packages built on the engine

A dimension package subclasses the scale, registers methods on the hooks
(`scale_vocab`, `scale_payload_slice`, `scale_payload_collapse`,
`scale_payload_parts`, `scale_write_payload`, `scale_read_payload`,
`scale_leaf_pairs`, `recast`) and reuses pieces of the recast engine. In
R it does so with S7
(`S7::new_class(parent = scale_class(), package =, validator =)`) and
the package’s internal functions. In Python everything it needs is in
one public module, `nestedscales.extend`, which re-exports the hooks,
the `backend_*` functions and the member-table schemas, and adds:

| Function (`nestedscales.extend`) | Arguments | Returns | R counterpart |
|----|----|----|----|
| `scale_init` | `x, **fields` | nothing; stores the fields of an object under construction (a scale is frozen) | the S7 constructor |
| `scale_construct` | `x` | nothing; normalises and validates, as the core class and then as the subclass | the S7 constructor |
| `scale_errors` | `x` | the validation messages, none when valid | the validators, unraised |
| `register_scale_validator` | `cls, validator=None` | the validator; runs after the core’s and the parents’, also a decorator | `validator =` of [`S7::new_class()`](https://rconsortium.github.io/S7/reference/new_class.html) |
| `set_scale_package` | `cls, package` | `cls`; the `<package>::<Class>` of messages and definition headers | `package =` of [`S7::new_class()`](https://rconsortium.github.io/S7/reference/new_class.html) |
| `join_na` | `left, right, keys, join_type="left outer"` | a join in which missing keys match | `dplyr::left_join(na_matches = "na")` |
| `recast_complete` | `res, idc, out_keys, key, id_cols, values` | a result completed to the full target vocabulary, in contract row order | internal |
| `group_parts` | `rule, val, ww, na_rm` | the columns and aggregates of one value column under one rule | internal |
| `group_result` | `rule, g, na_rm` | the aggregate, from the grouped columns of `group_parts` | internal |
| `format_totals` | `values, digits=6` | the numbers formatted as one vector, as a summary prints them | internal |
| `ATTR_SCHEMA`, `ALIAS_SCHEMA`, `LABEL_SCHEMA` |  | the Arrow schemas of the member tables | the columns of [`scale_attributes()`](https://optimal2050.github.io/nestedscales/r/reference/scale_attributes.md), [`scale_aliases()`](https://optimal2050.github.io/nestedscales/r/reference/scale_aliases.md), [`scale_labels()`](https://optimal2050.github.io/nestedscales/r/reference/scale_labels.md) |
| `empty_attributes`, `empty_aliases`, `empty_labels` |  | a member table of no rows | internal |

### Store

| Function | Arguments | Returns | R | Py |
|----|----|----|----|----|
| `write_scale_dataset` | `data, x, path, partitioning=NULL, compression="zstd", overwrite=FALSE` | `path` | ✓ | ✓ |
| `open_scale_dataset` | `path` | `data` (lazy) + `scale` | ✓ | ✓ |
| `scale_dataset_info` | `path` | kind, axes, keys, files, bytes | ✓ | ✓ |

The store’s manifest is `_scales/manifest.json` (one definition header
per axis); a legacy `manifest.yaml` is still read.

### Definitions and catalogue

A definition is a language-neutral file: a JSON header
(`schema_version`, `class`, `name`, `leaf`, `frames`, `members`, `meta`,
`tables`, `payload`) with the leaftable, attribute, alias and label
tables inline (column-wise, typed) or, in a `<name>.scale/` bundle
directory, as Arrow IPC or CSV files. YAML is accepted as input and
optional output. The core ships no definitions and reads them from every
registered directory. Schema version 2 names the leaf column `leaf` in
the header and the code column of the attribute, alias and label tables
`member`; version 1 named them `key` and `unit`. Version 2 is written
and both are read.

A YAML header written by one binding is read by the other. The two YAML
libraries differ, and a reader allows for the other’s writer: a missing
value is `.na.character`, `.na.real`, `.na.integer` or `.na` from R and
`null` from Python; R writes a sequence of one element as a scalar (one
frame, a frame with one member, a table of one row); and where the
header holds strings (frames, member codes, names, the columns typed
`string`) a scalar is taken as the text that was written, whatever the
library would resolve it to (`1_000`, `0b11`, `y`). The Python writer
quotes every string that is not plainly a word.

In `meta`, a vector of length one is a scalar: R writes it unboxed, and
a Python list of one scalar is written as that scalar and reads back as
one.

| Function | Arguments | Returns | R | Py |
|----|----|----|----|----|
| `write_scale` | `x, path, format="json", tables="auto", overwrite=FALSE` | `path`; `.json`/`.yaml` = one file, otherwise a bundle directory | ✓ | ✓ |
| `read_scale` | `path, package=NULL, class="stored"` | the scale (a registered subclass, or the core with `class="core"`); `path` may be a catalogue id; Python spells the argument `cls` | ✓ | ✓ |
| `scale_catalog` |  | table `id, name, kind, leaf, frames, n_leaves, package, path` | ✓ | ✓ |
| `register_scale_dir` | `path, package=NULL` | registry key | ✓ | ✓ |
| `list_scale_dirs` |  | table `package, path` | ✓ | ✓ |
| `clear_scale_dirs` |  | nothing | ✓ | ✓ |
| `register_scale_class` | `class` | registry key (qualified class name); Python spells the argument `cls` | ✓ | ✓ |
| `list_scale_classes` |  | registered class names | ✓ | ✓ |
| `scale_write_payload` | `x, dir, header` | the header with payload entries (subclass hook; default identity) | ✓ | ✓ |
| `scale_read_payload` | `x, dir, header` | the subclass object (subclass hook; default identity) | ✓ | ✓ |

### Products

| Function | Arguments | Returns | R | Py |
|----|----|----|----|----|
| `ScaleProduct` | `axes, keys, joint_weights=NULL, meta` | the class; built with [`scale_product()`](https://optimal2050.github.io/nestedscales/r/reference/scale_product.md) | ✓ | ✓ |
| `scale_product` | `..., name="", desc="", keys=NULL, joint_weights=NULL` | product; the axes are named arguments, so `name`, `desc`, `keys` and `joint_weights` cannot be axis names (Python: `RESERVED_AXES`) | ✓ | ✓ |
| `scale_axes` | `x, axis=NULL` | axis → scale, or one scale | ✓ | ✓ |
| `product_keys` | `x` | axis → key column | ✓ | ✓ |
| `product_frames` | `x` | axis → frame names | ✓ | ✓ |
| `product_weights` | `x` | axis → weight column names | ✓ | ✓ |
| `product_size` | `x` | `axes` (leaves per axis) and `total`, whole numbers (integers in Python) | ✓ | ✓ |
| `product_coverage` | `x, weight=NULL` | axis → fraction | ✓ | ✓ |
| `scale_is_product` | `x` | logical | ✓ | ✓ |
| `scale_product_class` |  | the class | ✓ | ✓ |
| `recast_product`, `join_product`, `filter_product`, `product_leaves` |  |  | ✓ | — |

A product prints (`print` / `str`), formats in one line (`format` /
`repr`: `<ScaleProduct[a x b] leaves=28>`) and summarises (`summary` /
`scale_summary`) alike in both bindings. `scale_tree` takes a product
too.

### Python only

Types that stand for R values (see the type mapping): `Verdict`,
`ScaleSummary`, `ProductSummary`, `ScaleTree` (the `scale_tree` table
with its header; `lines(ascii=)` draws it), `ScaleDataset` (what
`open_scale_dataset` returns), `Backend` (what `backend_of` returns),
`NestedScalesError`, `NestedScalesWarning`. Functions for what R gets
from S7 or base R: `scale_summary`, `scale_set_props`, `scale_validate`.
The constant `RESERVED_AXES`. The module `nestedscales.extend`.

### R only for now

`reconcile_scale`, `cluster_scale`, `cluster_medoids`,
`cluster_contiguous`, `cluster_sweep`; `scale_distance` and its registry
(`SCALE_DISTANCES`, `register_scale_distance`, `get_scale_distance`,
`list_scale_distances`, `clear_scale_distances`); the data link
(`bind_scale`, `unbind_scale`, `scale_link`, `as_scale_member`,
`is_scale_member`); the product verbs listed above; `backend_lazy`.
