"""Construction (port of R/scale-construct.R)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

from ._backend import as_table
from ._utils import _as_str_tuple, _preview, _stop, _warn
from .frames import RESERVED_COLS
from .scale_class import NestedScale, _is_numeric, _strings


def _blank_to_na(col: pa.ChunkedArray) -> pa.ChunkedArray:
    """Character, with blank or whitespace-only strings as null.

    Real scale tables use "" and NA interchangeably for "no code at this
    frame". Non-blank values are kept untrimmed.
    """
    col = pc.cast(col, pa.string())
    blank = pc.equal(pc.utf8_trim_whitespace(col), "")
    return pc.if_else(pc.fill_null(blank, False), pa.scalar(None, pa.string()), col)


def _check_code_column(lt: pa.Table, col: str, what: str) -> None:
    """Refuse a column of lists, structs or other nested values: a code
    column holds one value per leaf."""
    ty = lt.schema.field(col).type
    if pa.types.is_dictionary(ty):
        ty = ty.value_type
    if pa.types.is_nested(ty) or pa.types.is_binary(ty) \
            or pa.types.is_large_binary(ty):
        _stop("the %s column `%s` of `leaftable` is of type %s; it must hold "
              "one code per leaf (strings or numbers)", what, col, ty)


def _nests_in(lt: pa.Table, fine: str, coarse: str) -> bool:
    """Every code of `fine` sits inside exactly one code of `coarse`."""
    if lt[fine].null_count or lt[coarse].null_count:
        return False
    seen: dict = {}
    for f, c in zip(_strings(lt, fine), _strings(lt, coarse), strict=True):
        if seen.setdefault(f, c) != c:
            return False
    return True


def scale_from_leaftable(
    leaftable: Any,
    frames: str | Sequence[str],
    leaf: str | None = None,
    weights: str | Sequence[str] | None = None,
    default_weight: str | None = None,
    members: Mapping[str, Sequence[str]] | None = None,
    name: str = "",
    desc: str = "",
    attributes: Any = None,
    aliases: Any = None,
    labels: Any = None,
    **meta: Any,
) -> NestedScale:
    """Build a NestedScale from a flat table of leaves.

    `leaftable` has one row per leaf, one column per name in `frames`
    (coarsest first) and optionally numeric weight columns. Blank strings in
    frame columns become null: that leaf has no code at that frame.

    `leaf` names the leaf column, the column that identifies the leaves; it
    defaults to a column called `"leaf"` when there is one, else to the
    finest frame. `weights` defaults to every numeric column that is neither
    a frame, the leaf column, nor a reserved name; naming a subset leaves the
    other numeric columns in the leaftable as plain columns. `members`
    defaults to first-appearance order. `attributes`, `aliases` and `labels`
    are the member tables (see `attach_attributes_scale()`,
    `attach_aliases_scale()`, `attach_labels_scale()`). Extra keyword
    arguments are merged into `meta` (e.g. `source`).

    A table of any supported type is taken (pyarrow, polars, pandas, a dict
    of columns). The named levels of a pandas index are read as columns; an
    unnamed index is dropped. Codes are stored as strings whatever the type
    of the column, a whole number without a decimal point.

    Examples
    --------
    >>> import nestedscales as ns
    >>> s = ns.scale_from_leaftable(
    ...     {"region": ["N", "N", "S"], "city": ["a", "b", "c"],
    ...      "pop": [1.0, 3.0, 4.0]},
    ...     frames=["region", "city"], name="cities")
    >>> print(s)
    NestedScale: cities
    Frames (2, coarsest first):
      - region (2)
        - city (3)
    Leaves: 3
    Weights: pop (default: pop)
    >>> ns.scale_members(s, "region")
    ['N', 'S']
    >>> ns.scale_children(s, "region", "N")
    ['a', 'b']
    """
    from .labels import _as_labels

    lt = as_table(leaftable, "leaftable")
    frames = _as_str_tuple(frames)
    if len(frames) == 0 or not all(isinstance(f, str) for f in frames):
        _stop("`frames` must be a non-empty character vector")
    missing = [f for f in frames if f not in lt.column_names]
    if missing:
        _stop("`leaftable` is missing frame column(s): %s", _preview(missing))

    # Frame columns to character, blanks to null
    for f in frames:
        _check_code_column(lt, f, "frame")
        lt = lt.set_column(lt.column_names.index(f), f, _blank_to_na(lt[f]))

    # Leaf column
    if leaf is None:
        leaf = "leaf" if "leaf" in lt.column_names else frames[-1]
    if not isinstance(leaf, str) or leaf == "":
        _stop("`leaf` must be a single non-empty string")
    if leaf not in lt.column_names:
        _stop('`leaf` column "%s" not found in `leaftable`', leaf)
    if leaf not in frames:
        _check_code_column(lt, leaf, "leaf")
        lt = lt.set_column(lt.column_names.index(leaf), leaf,
                           pc.cast(lt[leaf], pa.string()))
    if any(u is None or u == "" for u in lt[leaf].to_pylist()):
        _stop('the leaf column "%s" has missing or empty values; every leaf '
              "needs an identifier", leaf)

    # Weights
    if weights is None:
        skip = {*frames, *RESERVED_COLS, leaf}
        weights = [c for c in lt.column_names
                   if c not in skip and _is_numeric(lt, c)]
    weights = list(_as_str_tuple(weights))
    bad = [w for w in weights if w not in lt.column_names]
    if bad:
        _stop("weight column(s) not found in `leaftable`: %s", _preview(bad))
    if default_weight is None and weights:
        default_weight = weights[0]
    # a decimal weight is a number; the engine computes in doubles
    for w in weights:
        if pa.types.is_decimal(lt.schema.field(w).type):
            lt = lt.set_column(lt.column_names.index(w), w,
                               pc.cast(lt[w], pa.float64()))

    # Members
    if members is None:
        members = {f: [v for v in dict.fromkeys(_strings(lt, f)) if v is not None]
                   for f in frames}
    elif not isinstance(members, Mapping):
        _stop("`members` must map each frame to its codes")
    empty = [f for f in frames if len(_as_str_tuple(members.get(f))) == 0]
    if empty:
        _stop("frame(s) with no codes at all: %s", _preview(empty))

    # Coarse-to-fine ordering: tests CONTAINMENT, not code counts. Only the
    # reverse containment -- each coarse code inside one fine code -- means the
    # list is upside down; cross-cutting frames nest in neither direction.
    inverted = [b for a, b in zip(frames[:-1], frames[1:], strict=True)
                if _nests_in(lt, a, b) and not _nests_in(lt, b, a)]
    if inverted:
        _warn("`frames` should be ordered coarsest first, but %s CONTAINS the "
              "frame before it. Aggregation direction is taken from this order.",
              _preview(inverted))

    return NestedScale(
        leaftable=lt, frames=frames, members=dict(members), leaf=leaf,
        meta={"name": name, "desc": desc, "weights": weights,
              "default_weight": default_weight, **meta},
        attributes=attributes, aliases=aliases, labels=_as_labels(labels))


def scale_example() -> NestedScale:
    """A small example scale with three awkward real-world features.

    * a code ("G1") reused at two frames, so lookups must name the frame;
    * a non-nesting pair -- group "GB" draws members from two classes;
    * a member ("OTH") with no code at any coarser frame.
    """
    df = {
        "sector": ["P", "P", "P", "P", "S", "S", None],
        "class": ["G1", "G1", "G2", "G2", "S1", "S1", None],
        "group": ["G1", "G1", "GB", "GB", "GB", "GC", None],
        "item": ["U1", "U2", "U3", "U4", "U5", "U6", "OTH"],
        "size": [100.0, 200.0, 300.0, 400.0, 500.0, 600.0, 1000.0],
        "count": [10.0, 90.0, 30.0, 70.0, 50.0, 50.0, 0.0],
    }
    return scale_from_leaftable(
        pa.table(df), frames=["sector", "class", "group", "item"],
        name="example",
        desc="Synthetic example: reused code, non-nesting frame pair, and an "
             "unassigned leaf")


def scale_example2() -> NestedScale:
    """A second small, well-behaved example scale (frames era/period)."""
    df = {
        "era": ["E1", "E1", "E2", "E2"],
        "period": ["p1", "p2", "p3", "p4"],
        "span": [1.0, 3.0, 2.0, 4.0],
    }
    return scale_from_leaftable(
        pa.table(df), frames=["era", "period"], name="example2",
        desc="Synthetic second dimension, for product examples")
