"""For packages built on the engine.

A dimension package -- a calendar, a geography -- subclasses `NestedScale`,
registers methods on the hooks and reuses pieces of the recast engine. This
module is the one place such a package imports from besides the package
itself: every name here is public and stable, and nothing a subclassing
package needs has to be taken from a module or a method whose name starts
with an underscore.

Defining a subclass
    `scale_init()` sets the fields of an object under construction (a
    scale is frozen, so a subclass `__init__` cannot assign them);
    `scale_construct()` then normalises and validates it;
    `register_scale_validator()` adds the checks of the subclass;
    `set_scale_package()` names the package in messages and in definition
    files; `scale_errors()` lists what is wrong with an object without
    raising; `register_scale_class()` lets `read_scale()` give the class
    back; `scale_alias_property()` names an inherited field in the words of
    the dimension.

Hooks (each a `functools.singledispatch` function; register a method with
`hook.register(TheClass)`)
    `scale_vocab`, `scale_payload_slice`, `scale_payload_collapse`,
    `scale_payload_parts`, `scale_write_payload`, `scale_read_payload`,
    `scale_leaf_pairs`; `recast.register` for the bare `recast()` verb.
    Inside a hook, `scale_set_props()` makes the changed copy and
    `scale_validate()` checks one.

Data backends
    `backend_of`, `backend_is_lazy`, `backend_schema`, `backend_scan`,
    `backend_pull`, `backend_restore`, `backend_bind_rows`,
    `backend_distinct` and the `Backend` they pass around: accept the
    inputs the core verbs accept and return the caller's type.

Engine pieces
    `join_na()` (a join in which missing keys match), `recast_complete()`
    (a result completed to the full target vocabulary, in the contract's
    row order), `group_parts()` and `group_result()` (the aggregates of
    one value column under one rule).

Member tables
    `ATTR_SCHEMA`, `ALIAS_SCHEMA`, `LABEL_SCHEMA` and `empty_attributes()`,
    `empty_aliases()`, `empty_labels()`.

Example: a subclass with a field of its own, a validator and a package name.

>>> import pyarrow as pa
>>> import nestedscales as ns
>>> from nestedscales import extend
>>> class Ledger(ns.NestedScale):
...     def __init__(self, leaftable, frames, members, currency="EUR"):
...         extend.scale_init(self, leaftable=leaftable, frames=frames,
...                           members=members, leaf=frames[-1],
...                           meta={"name": "ledger"}, currency=currency)
...         extend.scale_construct(self)
>>> _ = extend.set_scale_package(Ledger, "ledgers")
>>> @extend.register_scale_validator(Ledger)
... def _ledger_errors(x):
...     ok = isinstance(x.currency, str) and len(x.currency) == 3
...     return [] if ok else ["`currency` must be a 3-letter code"]
>>> lt = pa.table({"book": ["a", "a", "b"], "account": ["a1", "a2", "b1"]})
>>> members = {"book": ["a", "b"], "account": ["a1", "a2", "b1"]}
>>> led = Ledger(lt, ["book", "account"], members)
>>> led.currency, ns.scale_members(led, "book")
('EUR', ['a', 'b'])
>>> try:
...     Ledger(lt, ["book", "account"], members, currency="euro")
... except ns.NestedScalesError as e:
...     print(e)
<ledgers::Ledger> object is invalid:
- `currency` must be a 3-letter code
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import pyarrow as pa

from ._utils import NestedScalesError, NestedScalesWarning, _format_totals, _stop
from .backend import (
    Backend,
    backend_bind_rows,
    backend_distinct,
    backend_is_lazy,
    backend_of,
    backend_pull,
    backend_restore,
    backend_scan,
    backend_schema,
)
from .definition import register_scale_class, scale_read_payload, scale_write_payload
from .map import scale_leaf_pairs
from .recast import (
    _group_parts,
    _group_result,
    _join_na,
    _recast_complete,
    recast,
)
from .scale_class import (
    _PACKAGES,
    _VALIDATORS,
    ALIAS_SCHEMA,
    ATTR_SCHEMA,
    LABEL_SCHEMA,
    NestedScale,
    _check_scale,
    empty_aliases,
    empty_attributes,
    empty_labels,
    scale_alias_property,
    scale_payload_collapse,
    scale_payload_slice,
    scale_set_props,
    scale_validate,
    scale_vocab,
)
from .tree import scale_payload_parts

# Defining a subclass ---------------------------------------------------------

_OPTIONAL_FIELDS = {"meta": dict, "attributes": lambda: None,
                    "aliases": lambda: None, "labels": lambda: None}


def _check_subclass(cls: object, arg: str = "cls") -> None:
    if not (isinstance(cls, type) and issubclass(cls, NestedScale)):
        _stop("`%s` must be a class that inherits from NestedScale", arg)
    if cls is NestedScale:
        _stop("`%s` must be a subclass of NestedScale, not NestedScale itself", arg)


def scale_init(x: NestedScale, **fields: Any) -> None:
    """Set the fields of a scale that is being constructed.

    For the `__init__` of a subclass: a scale is a frozen object, so plain
    assignment to `self` is refused, and this function is how a constructor
    stores `leaftable`, `frames`, `members`, `leaf`, `meta`, `attributes`,
    `aliases`, `labels` and the fields the subclass adds. The values are
    stored as given; `scale_construct()` coerces and checks them. `meta`
    defaults to an empty dict and the three member tables to empty tables
    when the constructor does not set them; `leaf` defaults to `"leaf"`.

    It is not a way to change a finished scale: for that, `scale_set_props()`
    returns a changed copy.
    """
    _check_scale(x)
    for k, v in fields.items():
        object.__setattr__(x, k, v)
    for k, default in _OPTIONAL_FIELDS.items():
        if k not in vars(x):
            object.__setattr__(x, k, default())


def scale_construct(x: NestedScale) -> None:
    """Finish the construction of a subclass object: normalise its fields,
    then validate it as the core class and as its own.

    Called last in the `__init__` of a subclass, after `scale_init()`. The
    order is S7's: the object is first validated as a `NestedScale`, so a
    failure of the core checks names the core class; then every check runs
    (the core's and those registered with `register_scale_validator()`,
    parents first) and a failure names the subclass. Raises
    `NestedScalesError` listing every problem.
    """
    _check_scale(x)
    x._construct()


def scale_errors(x: NestedScale) -> list[str]:
    """What is wrong with a scale: the messages of every check, the core's
    first and then those of the validators registered for its classes,
    parents first. Empty for a valid scale. Nothing is raised and `x` is
    not changed.
    """
    _check_scale(x)
    return list(x._errors())


def register_scale_validator(cls: type,
                             validator: Callable[[Any], Sequence[str]] | None = None
                             ) -> Callable:
    """Register the checks of a subclass.

    `validator(x)` returns a list of messages, empty when the object is
    sound; it runs after the core checks and after the validators of the
    parent classes, on every construction and every `scale_validate()`.
    One validator per class: registering again replaces it. Used directly,
    `register_scale_validator(Cls, fn)`, or as a decorator,
    `@register_scale_validator(Cls)`. Returns the validator.
    """
    _check_subclass(cls)
    if validator is None:
        return lambda fn: register_scale_validator(cls, fn)
    if not callable(validator):
        _stop("`validator` must be a function of the object")
    _VALIDATORS[cls] = validator
    return validator


def set_scale_package(cls: type, package: str) -> type:
    """Name the package a subclass belongs to.

    The name is the prefix of the qualified class name, `<package>::<Class>`,
    that validation messages show and that `write_scale()` records in a
    definition, so it has to be the name the R package of the same
    dimension uses. Without it the top-level module of the class is used.
    Call it before `register_scale_class()`. Returns `cls`.
    """
    _check_subclass(cls)
    if not isinstance(package, str) or package == "":
        _stop("`package` must be a single non-empty string")
    _PACKAGES[cls] = package
    return cls


# Engine pieces ---------------------------------------------------------------

def join_na(left: pa.Table, right: pa.Table, keys: Sequence[str],
            join_type: str = "left outer") -> pa.Table:
    """Join two tables on `keys` so that missing keys match each other
    (dplyr's `na_matches = "na"`); a plain Arrow join never matches a null.

    `keys` are columns of both tables; `join_type` is one of pyarrow's. The
    order of the rows of the result is not defined.
    """
    return _join_na(left, right, keys, join_type)


def recast_complete(res: pa.Table, idc: pa.Table, out_keys: Sequence[str | None],
                    key: str, id_cols: Sequence[str],
                    values: Sequence[str]) -> pa.Table:
    """Complete a recast result to the full target vocabulary, in the row
    order of the contract.

    `res` has the columns `key`, `id_cols` and `values`, with one row per
    observed (identifier group, target code); `idc` holds the identifier
    groups in the order they are to appear (`backend_distinct()` of the
    data), and `out_keys` the target codes in member order, a None last
    when the missing-target row is kept. The result has one row per group
    and code -- groups in the order of `idc`, codes in the order of
    `out_keys` -- with nulls where `res` had no row, and the columns `key`,
    `id_cols`, `values`.
    """
    return _recast_complete(res, idc, out_keys, key, id_cols, values)


def group_parts(rule: str, val: pa.ChunkedArray, ww: pa.ChunkedArray,
                na_rm: bool) -> tuple[dict, list]:
    """The columns and aggregates that compute one value column under one
    rule in a grouped aggregation, the first half of `group_result()`.

    `rule` is `"sum"`, `"mean"`, `"weighted_mean"`, `"copy"` or `"sd"`;
    `val` the values as float64 and `ww` the weights, row by row; `na_rm`
    drops nulls and NaN instead of making the group null. Returns
    `(columns, specs)`: `columns` maps a short name to an array to add to
    the table being grouped (under a prefix of the caller's choice), and
    `specs` lists `(column, function, options)` for
    `pyarrow.TableGroupBy.aggregate()`, the column named without the
    prefix.
    """
    return _group_parts(rule, val, ww, na_rm)


def group_result(rule: str, g: dict, na_rm: bool) -> pa.ChunkedArray:
    """The aggregate of one value column from the grouped columns that
    `group_parts()` asked for.

    `g` maps `"<column>_<function>"` (the names of `specs`, without the
    caller's prefix) to the aggregated arrays. Returns the float64 result,
    one entry per group.
    """
    return _group_result(rule, g, na_rm)


def format_totals(values: Sequence[float], digits: int = 6) -> list[str]:
    """Numbers formatted as one vector the way a summary prints them.

    The result is what R's `format(values, big.mark = ",", digits = 6)`
    gives: a common number of decimals, fixed notation unless the scientific
    one is narrower, thousands separated by commas, right-justified to one
    width.
    """
    return _format_totals(values, digits)


__all__ = [
    # defining a subclass
    "NestedScale", "NestedScalesError", "NestedScalesWarning",
    "scale_init", "scale_construct", "scale_errors",
    "register_scale_validator", "set_scale_package", "register_scale_class",
    "scale_alias_property", "scale_set_props", "scale_validate",
    # hooks
    "scale_vocab", "scale_payload_slice", "scale_payload_collapse",
    "scale_payload_parts", "scale_write_payload", "scale_read_payload",
    "scale_leaf_pairs", "recast",
    # data backends
    "Backend", "backend_of", "backend_is_lazy", "backend_schema", "backend_scan",
    "backend_pull", "backend_restore", "backend_bind_rows", "backend_distinct",
    # engine pieces
    "join_na", "recast_complete", "group_parts", "group_result",
    "format_totals",
    # member tables
    "ATTR_SCHEMA", "ALIAS_SCHEMA", "LABEL_SCHEMA", "empty_attributes",
    "empty_aliases", "empty_labels",
]
