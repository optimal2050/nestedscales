"""Subsetting and collapsing a NestedScale (port of R/filter.R).

A genuine subset is a SAMPLE and is book-kept as one: it knows what fraction
of its root parent it carries and can never impersonate that parent.
"""
from __future__ import annotations

import copy
import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

from ._utils import _as_codes, _preview, _stop, _warn
from .scale_class import (
    NestedScale,
    _check_frame,
    _check_scale,
    _class_key,
    _finite_sum,
    _payload_fields,
    _resolve_weight,
    _slice_member_tables,
    _strings,
    scale_payload_collapse,
    scale_payload_slice,
    scale_validate,
    scale_vocab,
    scale_weights,
)


def _sample_meta(x: NestedScale, meta: dict, kept: pa.Table, tag: str) -> dict:
    """Coverage of the ROOT parent, parent totals, and the mangled name."""
    wts = scale_weights(x)
    lt = x.leaftable
    totals = meta.get("parent_totals")
    if totals is None:
        totals = {w: _finite_sum(lt[w].to_pylist()) for w in wts}
    cov = {w: _finite_sum(kept[w].to_pylist()) / totals[w] for w in wts}
    base = meta.get("parent_name") or meta.get("name") or ""
    meta = dict(meta)
    meta.update(parent_totals=dict(totals), coverage=cov, parent_name=base,
                name=base + tag)
    return meta


def _warn_stale_payload(out: NestedScale, hook: Any, n_before: int,
                        verb: str) -> None:
    """Warn when a subclass has no method for `hook` and carries a field with
    one entry per FORMER leaf: nothing cut that field to the leaves that
    remain, so it no longer lines up with the leaftable."""
    cls = type(out)
    if cls is NestedScale or n_before == out.leaftable.num_rows:
        return
    if hook.dispatch(cls) is not hook.dispatch(NestedScale):
        return

    def per_leaf(v: Any) -> bool:
        if v is None or isinstance(v, (str, bytes, Mapping)):
            return False
        try:
            return len(v) == n_before
        except TypeError:
            return False

    stale = [p for p in _payload_fields(out) if per_leaf(getattr(out, p, None))]
    if stale:
        _warn("%s() changed the leaves of a <%s> (%d to %d), and the class has "
              "no %s() method: the field(s) %s still hold one entry per former "
              "leaf. Register a method that cuts them to the new leaftable.",
              verb, _class_key(cls), n_before, out.leaftable.num_rows,
              hook.__name__, _preview(stale))


def _rebuild(x: NestedScale, keep: Sequence[int], fr: Sequence[str],
             drop_empty_frames: bool = False, meta: dict | None = None) -> NestedScale:
    """A copy of `x` restricted to leaftable rows `keep`.

    Copying `x` itself keeps the concrete class and any subclass fields; the
    payload hook slices per-leaf payloads before the single validation.
    """
    lt = x.leaftable.take(pa.array(list(keep), pa.int64()))
    members = {}
    for f in fr:
        seen = {v for v in _strings(lt, f) if v is not None}
        members[f] = tuple(c for c in x.members[f] if c in seen)
    fr = list(fr)
    if drop_empty_frames:
        fr = [f for f in fr if members[f]]
        if not fr:
            _stop("every frame would be empty")
        members = {f: members[f] for f in fr}
    else:
        empty = [f for f in fr if not members[f]]
        if empty:
            _stop("frame(s) left with no codes: %s; pass drop_empty_frames = TRUE",
                  _preview(empty))
    out = copy.copy(x)
    for k, v in (("leaftable", lt), ("frames", tuple(fr)), ("members", members),
                 ("meta", dict(x.meta if meta is None else meta))):
        object.__setattr__(out, k, v)
    _set_member_tables(out)
    out = scale_payload_slice(out, list(keep))
    _warn_stale_payload(out, scale_payload_slice, x.leaftable.num_rows,
                        "filter_scale")
    return scale_validate(out)


def _set_member_tables(out: NestedScale) -> None:
    """Cut the core's own tables to the members that remain. They are keyed
    by (frame, member), so this is a membership test, never a positional one."""
    at, al, lb = _slice_member_tables(out)
    object.__setattr__(out, "attributes", at)
    object.__setattr__(out, "aliases", al)
    object.__setattr__(out, "labels", lb)


def _reconstruct(x: NestedScale, leaftable: pa.Table, frames: Sequence[str],
                 members: dict, meta: dict,
                 map: Sequence[int | None] | None = None) -> NestedScale:
    """A copy of `x` on a NEW leaftable, keeping the concrete class.

    The companion of `_rebuild()` for operations that write a fresh table
    rather than keep a row subset. A subclass's positional payload goes
    through `scale_payload_collapse()` when rows merged (`map`: the new row
    of each former row, None = dropped). Validated once at the end.
    """
    out = copy.copy(x)
    for k, v in (("leaftable", leaftable), ("frames", tuple(frames)),
                 ("members", members), ("meta", dict(meta))):
        object.__setattr__(out, k, v)
    _set_member_tables(out)
    if map is not None:
        out = scale_payload_collapse(out, list(map))
        _warn_stale_payload(out, scale_payload_collapse, len(map), "prune_scale")
    return scale_validate(out)


def _sample_id(codes: Sequence[str]) -> str:
    """Identify a sample by its codes, hashing when they are too long to list.

    R hashes with `rlang::hash()`, which is not reproducible outside R, so a
    long sample's name differs between bindings.
    """
    if sum(len(c) for c in codes) + len(codes) <= 24:
        return "+".join(codes)
    h = hashlib.blake2b("\n".join(sorted(codes)).encode(), digest_size=4)
    return "%d~%s" % (len(codes), h.hexdigest())


def filter_scale(x: NestedScale, frame: str, member: str | Sequence[str],
                 drop_empty_frames: bool = False) -> NestedScale:
    """Keep only the leaves belonging to `member` at `frame`.

    A real subset records `coverage` (per weight, of the root parent),
    `parent_totals`, `parent_name`, and is renamed `"parent[frame:codes]"`.
    A filter that keeps every leaf is a no-op. The attribute, alias and label
    rows of the members that remain are kept. `member` is one code or
    several; a number is read as its code (`1` as `"1"`).

    A subclass cuts its own per-leaf fields in a `scale_payload_slice()`
    method; a subclass that has such a field and no method gets a
    `NestedScalesWarning`, as the field is then left as it was.

    Examples
    --------
    >>> import nestedscales as ns
    >>> sub = ns.filter_scale(ns.scale_example2(), "era", "E1")
    >>> sub.meta["name"], ns.scale_members(sub), ns.scale_coverage(sub)
    ('example2[era:E1]', ['p1', 'p2'], {'span': 0.4})
    """
    _check_scale(x)
    _check_frame(x, frame)
    member = _as_codes(member)
    known = set(x.members.get(frame, ()))
    unknown = [u for u in dict.fromkeys(member) if u not in known]
    if unknown:
        _stop("code(s) not found at %s `%s`: %s", scale_vocab(x)["frame"], frame,
              _preview(unknown))
    col = _strings(x.leaftable, frame)
    want = set(member)
    keep = [i for i, v in enumerate(col) if v in want]
    if not keep:
        _stop("no leaves remain after filtering")
    meta = dict(x.meta)
    if len(keep) < x.leaftable.num_rows:
        codes = list(dict.fromkeys(col[i] for i in keep))
        meta = _sample_meta(x, meta, x.leaftable.take(pa.array(keep)),
                            "[%s:%s]" % (frame, _sample_id(codes)))
    return _rebuild(x, keep, x.frames, drop_empty_frames, meta=meta)


def prune_scale(x: NestedScale, frame: str) -> NestedScale:
    """Collapse to a coarser frame: `frame` becomes the leaf layer.

    Weights are summed over the collapsed leaves and the other columns of the
    leaftable are dropped; the result is renamed `"name@frame"` with the
    parent in `meta["parent_name"]`, every other meta field kept. Leaves with
    no code at `frame` are dropped, and the loss shows in `coverage`. The
    concrete class is kept; a subclass merges its payload through
    `scale_payload_collapse()`, and one that has a per-leaf field and no
    such method gets a `NestedScalesWarning`.
    """
    _check_scale(x)
    _check_frame(x, frame)
    fr = list(x.frames)
    if frame not in fr:
        return x
    keep_fr = fr[:fr.index(frame) + 1]
    lt0 = x.leaftable
    covered = pc.is_valid(lt0[frame])
    lt = lt0.filter(covered)
    if lt.num_rows == 0:
        _stop("no leaves have a code at %s `%s`", scale_vocab(x)["frame"], frame)

    wts = scale_weights(x)
    rows = list(zip(*(_strings(lt, f) for f in keep_fr), strict=True))
    first: dict = {}
    totals: dict = {w: {} for w in wts}
    wvals = {w: lt[w].to_pylist() for w in wts}
    for i, r in enumerate(rows):
        first.setdefault(r, i)
        for w in wts:
            z = wvals[w][i]
            ok = z is not None and z == z
            totals[w][r] = totals[w].get(r, 0.0) + (float(z) if ok else 0.0)
    groups = list(first)
    akey = x.leaf
    cols: dict[str, Any] = {f: pa.array([g[j] for g in groups], pa.string())
                            for j, f in enumerate(keep_fr)}
    for w in wts:
        cols[w] = pa.array([totals[w][g] for g in groups], pa.float64())
    cols[akey] = cols[frame]
    out = pa.table(cols)

    meta = x.meta
    new_meta = dict(meta)
    if not pc.all(covered).as_py():
        new_meta = _sample_meta(x, new_meta, lt, "")
    new_meta["parent_name"] = meta.get("name") or ""
    new_meta["name"] = "%s@%s" % (meta.get("name") or "", frame)
    # members keep their canonical order; the frames below `frame` are gone
    members = {}
    for j, f in enumerate(keep_fr):
        seen = {g[j] for g in groups if g[j] is not None}
        members[f] = tuple(c for c in x.members[f] if c in seen)
    # the new row of every FORMER leaf (None = dropped), for the payload hook
    index = {g: i for i, g in enumerate(groups)}
    it = iter(rows)
    row_map = [index[next(it)] if ok else None for ok in covered.to_pylist()]
    return _reconstruct(x, out, keep_fr, members, new_meta, map=row_map)


def scale_share(x: NestedScale, frame: str, weight: str | None = None,
                within: str | None = None) -> pa.Table:
    """Weight shares of the members of `frame`, over the whole scale or within
    each member of the coarser frame `within`."""
    _check_scale(x)
    _check_frame(x, frame)
    weight = _resolve_weight(x, weight)
    lt = x.leaftable
    codes = _strings(lt, frame)
    w = [0.0 if z is None or z != z else float(z) for z in lt[weight].to_pylist()]
    if within is None:
        grp = [""] * lt.num_rows
    else:
        _check_frame(x, within, "within")
        grp = _strings(lt, within)
    agg: dict = {}
    for u, g, z in zip(codes, grp, w, strict=True):
        if u is None or g is None:  # R's aggregate() drops NA groups
            continue
        agg[(u, g)] = agg.get((u, g), 0.0) + z
    gtot: dict = {}
    for (_, g), z in agg.items():
        gtot[g] = gtot.get(g, 0.0) + z
    order = {c: i for i, c in enumerate(x.members[frame])}
    keys = sorted(agg, key=lambda k: (order[k[0]], k[1]))
    cols: dict[str, Any] = {frame: pa.array([k[0] for k in keys], pa.string())}
    if within is not None:
        cols[within] = pa.array([k[1] for k in keys], pa.string())
    cols[weight] = pa.array([agg[k] for k in keys], pa.float64())
    cols["share"] = pa.array([agg[k] / gtot[k[1]] for k in keys], pa.float64())
    return pa.table(cols)
