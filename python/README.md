# nestedscales (Python)

Python binding of the R package
[nestedscales](https://github.com/optimal2050/nestedscales): multi-level
discrete scales for modelling. A scale records its finest members (the
leaves) and their membership in coarser levels (frames) -- nested,
cross-cutting or partially covered -- and data is recast between levels
through the leaves, with an explicit, direction-aware rule per value column.
This binding follows the R package at version 0.4.0.

A *frame* is one level of a scale, a *member* one item of a frame, a *leaf* a
member of the finest layer and one row of the leaftable, and the *leaf
column* the column of the leaftable that identifies the leaves. "Unit" means
a unit of measure only.

```python
import pyarrow as pa
import nestedscales as ns

s = ns.scale_example()
print(s)

d = pa.table({"item": ["U1", "U2", "U3", "U4", "U5", "U6"],
              "capacity": [1.0, 2, 3, 4, 5, 6]})
ns.recast_scale(d, s, source="item", target="sector", rule="sum")  # aggregate
y = pa.table({"sector": ["P", "S"], "capacity": [10.0, 20]})
ns.recast_scale(y, s, source="sector", target="class", rule="sum",
                weight="size")                                     # split by weight
ns.join_scale(d, s, attach=True)                                  # attach codes

ns.scale_id(s)           # "example@c24a3e23", the same string as in R
print(ns.scale_tree(s))  # the parts of the scale: fixed, derived or mutable
```

## One API, several languages

Every function has the **same name and argument order** as in R, and is a
free function (`ns.scale_frames(s)`, not `s.frames()`). `API.md` at the
repository root is the shared specification. Python-specific spellings:

* R's `summary(x)` is `scale_summary(x)`, for a scale and for a product, and
  `print(x)` is `str(x)`; `repr(x)` is R's one-line `format(x)`;
* R's `x@leaf` is `x.leaf`; `read_scale(class=)` is `read_scale(cls=)`;
* the arguments R takes after `...` are keyword-only, as in
  `scale_product(a=..., b=..., name="grid")`;
* a subclass hook is a `functools.singledispatch` function where R has an S7
  generic;
* a logical with an `offenders`/`sizes` attribute is a `Verdict`, which is
  truthy and compares equal to a bool;
* a data frame is a `pyarrow.Table`, also where a function lists something
  (`scale_catalog()`, `list_scale_dirs()`, `list_scale_rules()`).

A choice argument (`na_action`, `diagnostics`, `tables`, `cls`, a rule name)
takes one of its values or a unique prefix of one, as R's `match.arg()` does,
in every function. A member code may be given as a number and is read as its
string (`1` as `"1"`), as the columns of a leaftable are.

Error and warning messages are the R package's, verbatim. Correctness is
checked against R: `specs/goldens/generate.R` writes several hundred cases
from the R source, and the test suite replays every one.

## A scale is immutable

Every verb returns a new object. The fields of a `NestedScale` cannot be
assigned; the tables are Arrow tables, `frames` and the entries of `members`
are tuples, and `meta` and `members` are read-only dicts: `s.meta["name"] =
"x"` raises `TypeError`. A copy is a plain dict (`dict(s.meta)`, `{**s.meta}`,
`s.meta.copy()`), and a changed scale is made from one:

```python
t = ns.scale_set_props(s, check=True, meta={**s.meta, "source": "survey"})
```

The protection is one level deep. A container stored as a value of `meta` (a
dict, a list, a table) is held as given and is not to be changed in place.
Two scales are equal when they are of the same class and every field is
equal, the fields a subclass adds included.

## Labels, identity, tree

A scale carries three optional member tables keyed by `(frame, member)`:
attributes (`attach_attributes_scale()`, `scale_attributes()`), aliases
(`attach_aliases_scale()`, `scale_aliases()`, `scale_match()`) and labels.
Labels are display names in named variants: `attach_labels_scale()` adds
rows and sets the default variant, `scale_labels()` reads the table,
`scale_label()` looks names up and returns the code where there is no label,
and `join_scale(labels=)` attaches them as `"<name>.label"`. A label row
with a null `member` names the frame itself. Subsets keep the rows of the
members that remain.

`scale_id()` is the identity of a scale, `"<name>@<hash>"`: the hash covers
the leaf column, the frames and the leaf-to-frame memberships, and is the
same in R and Python for the same scale. `scale_tree()` lists the parts of a
scale or a product and marks each `fixed` (it enters the identity),
`derived` or `mutable`.

## Data backends

The engine computes on `pyarrow`. Inputs may be a `pyarrow.Table`, pandas,
polars or a dict of columns, and results come back in the caller's type. A
`pyarrow.dataset.Dataset` or polars `LazyFrame` is lazy: only the needed
columns are scanned, `batch=`/`batch_by=` push a filter into the scan, and
without `collect=True` the result holds the observed target members only, as in
R.

The named levels of a pandas index are read as columns, ahead of the others
(the result of `set_index()` or of a `groupby()`); an unnamed index is a row
counter and is dropped. A value column is numeric: integer, floating, decimal
or boolean. A column of strings named in `values=` is an error, never parsed.

The row order of a result is part of the contract (`API.md`): a recast result
lists the identifier groups in their order of first appearance and the target
codes in member order, `recast_to_leaves()` follows the rows of the data, and
`join_scale()` and `convert_scale()` leave the rows where they were.

## Stores shared with R

`write_scale_dataset()` / `open_scale_dataset()` read and write the R
package's store -- hive-partitioned Arrow IPC data plus a JSON manifest and
Arrow leaftables (a legacy YAML manifest is still read) -- so data and its
scales move between R and Python unchanged. `write_scale()` / `read_scale()`
exchange single definition files and bundles (JSON header; inline, Arrow or
CSV tables); `scale_catalog()` lists every registered definition and
`read_scale()` opens one by its id. Definitions are written with schema
version 2 (the header field `leaf`, the table column `member`) and versions 1
and 2 are read. A scale held in `meta` is written as a reference, its name
and `scale_id()`, and reads back as `{"_scale": {"name": ..., "id": ...}}`.

A definition with a YAML header written by R is read as well: R's spellings
of a missing value (`.na.character`, `.na.real`), a sequence of one element
written as a scalar, and codes that a YAML reader would otherwise take for
numbers. `meta` may hold strings, numbers (numpy scalars included), booleans,
lists, dicts and tables. As in R, a list of one scalar is written as that
scalar and reads back as a scalar; an infinite number cannot be written and
is an error.

## For packages built on the engine

`nestedscales.extend` is the public module for a package that builds its own
dimension on the engine. It holds everything such a package needs, under
names that are part of the contract, so that nothing has to be imported from
a private module or called through a method whose name starts with an
underscore:

| Group | Names |
|---|---|
| defining a subclass | `NestedScale`, `NestedScalesError`, `NestedScalesWarning`, `scale_init(x, **fields)`, `scale_construct(x)`, `scale_errors(x)`, `register_scale_validator(cls, validator=None)`, `set_scale_package(cls, package)`, `register_scale_class(cls)`, `scale_alias_property(name)`, `scale_set_props(x, check=False, **props)`, `scale_validate(x)` |
| hooks | `scale_vocab`, `scale_payload_slice`, `scale_payload_collapse`, `scale_payload_parts`, `scale_write_payload`, `scale_read_payload`, `scale_leaf_pairs`, `recast` |
| data backends | `Backend`, `backend_of`, `backend_is_lazy`, `backend_schema`, `backend_scan`, `backend_pull`, `backend_restore`, `backend_bind_rows`, `backend_distinct` |
| engine pieces | `join_na(left, right, keys, join_type="left outer")`, `recast_complete(res, idc, out_keys, key, id_cols, values)`, `group_parts(rule, val, ww, na_rm)`, `group_result(rule, g, na_rm)`, `format_totals(values, digits=6)` |
| member tables | `ATTR_SCHEMA`, `ALIAS_SCHEMA`, `LABEL_SCHEMA`, `empty_attributes()`, `empty_aliases()`, `empty_labels()` |

A scale is frozen, so the constructor of a subclass stores its fields with
`scale_init()` and finishes with `scale_construct()`, which normalises the
fields and validates the object, first as a `NestedScale` and then as the
subclass. The checks of the subclass are a function registered with
`register_scale_validator()`; it returns a list of messages and runs after
the core checks and after the validators of the parent classes.
`set_scale_package()` gives the `<package>::<Class>` name that messages and
definition files carry, which has to be the name the R package of the same
dimension uses.

```python
import pyarrow as pa
import nestedscales as ns
from nestedscales import extend


class Ledger(ns.NestedScale):
    def __init__(self, leaftable, frames, members, currency="EUR"):
        extend.scale_init(self, leaftable=leaftable, frames=frames,
                          members=members, leaf=frames[-1],
                          meta={"name": "ledger"}, currency=currency)
        extend.scale_construct(self)


extend.set_scale_package(Ledger, "ledgers")


@extend.register_scale_validator(Ledger)
def _ledger_errors(x):
    ok = isinstance(x.currency, str) and len(x.currency) == 3
    return [] if ok else ["`currency` must be a 3-letter code"]


led = Ledger(pa.table({"book": ["a", "a", "b"], "account": ["a1", "a2", "b1"]}),
             ["book", "account"],
             {"book": ["a", "b"], "account": ["a1", "a2", "b1"]})
```

`backend_scan()` and `backend_distinct()` are in this module (and in
`nestedscales.backend`) and are not top-level exports, as R keeps them
internal; the other `backend_*` functions are exported from the package as
well.

## Subclasses

A dimension package subclasses `NestedScale` and registers methods on the
hooks, each a `functools.singledispatch` function:

| Hook | Called | Default |
|---|---|---|
| `scale_vocab(x)` | for the words of messages | the neutral vocabulary |
| `scale_payload_slice(x, i)` | after a row subset (`filter_scale()`, `x[frame, member]`); `i` = 0-based kept rows | `x` |
| `scale_payload_collapse(x, map)` | after a collapse (`prune_scale()`); `map` = new row of each former row, None = dropped | `x` |
| `scale_write_payload(x, dir, header)` | by `write_scale()`, after the core tables | `header` |
| `scale_read_payload(x, dir, header)` | by `read_scale()`, with the core scale; registered for the subclass | `x` |
| `scale_payload_parts(x)` | by `scale_tree()` | nothing |
| `scale_leaf_pairs(x, source, target, weight)` | by `scale_map()` | from the leaftable |
| `recast.register(Class)` | by the bare `recast(x, scale, ...)`; the method receives `(scale, x, ...)`, the scale first | `recast_scale()` |

A slice or collapse method receives the object with its core fields already
replaced and not yet validated, changes what it must with
`scale_set_props(x, **fields)` (a copy that keeps the concrete class; any
field may be named, the leaf column included) and returns it; the engine
validates once at the end. `register_scale_class()` makes `read_scale()`
return the subclass, and `scale_alias_property()` names an inherited field
in the words of the dimension.

A field with one entry per leaf (a geometry, a table of positions) has to be
cut when the leaves change, which is what the slice and collapse methods are
for. A subclass that carries such a field and has no method for the hook gets
a `NestedScalesWarning` from `filter_scale()` or `prune_scale()`, since the
field is then left with the entries of the former leaves.

The leaftable may carry numeric columns that are not weights: only the
columns named in `meta["weights"]` are weights, with `meta["default_weight"]`
the one used when none is named. A weight may be zero on some leaves but not
on all of them. A subset records `meta["coverage"]` and
`meta["parent_totals"]` per weight name, and `prune_scale()` sums the weight
columns and drops the other columns.

## Scope

Ported: the scale class, construction, navigation, rules, maps, the whole
recast engine (`recast_scale`, `recast_frames`, `recast_crosswalk`, `recast_to_leaves`,
`recast_from_leaves`), filter/prune/share/join, attributes, aliases and
labels, `scale_id()` and `scale_tree()`, definition files and the catalogue,
1-D arrays, the dataset store, and the `ScaleProduct` container. R only for
now: the data link (`bind_scale()`, `scale_link()`, the `scale_member`
vector), `recast_product()` and the other product verbs, `reconcile_scale()`,
distances and clustering. The R package marks as experimental, which means
they may change or be removed: attributes with `convert_scale()`, products,
arrays and stored datasets; the same holds here.

## Provenance

The R package is the original implementation. This Python binding was
translated from it with the AI coding assistant Claude Code, function by
function, and is checked against results generated from the R sources
(`specs/goldens/`). Human review and contributions are very welcome; issues and pull
requests go to <https://github.com/optimal2050/nestedscales>.

## Development

```sh
python -m venv .venv && .venv/Scripts/python -m pip install -e ".[test,polars,pandas]"
.venv/Scripts/python -m pytest -q
Rscript specs/goldens/generate.R      # from the repository root, to refresh goldens
```

The suite also runs the examples in the docstrings. The golden cases are in
the repository (`specs/goldens/`), not in the package: when the tests run
from elsewhere, the environment variable `NESTEDSCALES_GOLDENS` names the
directory that holds them, and the modules that replay them are skipped when
it is not found. `NESTEDSCALES_RSCRIPT` names the `Rscript` used for the
round trips through R (default: the one on the path); they are skipped when R
or the R packages they need are not available.
