"""ScaleProduct -- several scales combined into one multi-index (port of the
class and accessors in R/product-class.R; `recast_product()` is R-only for
now).

A product HOLDS scales; its leaves are never materialised. Data on a product
carries one key column per axis, never a pasted composite.

Experimental, as in R: products may change or be removed in a later version.
"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

from ._utils import _preview, _stop
from .navigate import scale_coverage
from .scale_class import (
    NestedScale,
    _same,
    scale_frames,
    scale_vocab,
    scale_weights,
)

#: Arguments of `scale_product()`, which therefore cannot name an axis.
RESERVED_AXES = ("name", "desc", "keys", "joint_weights")


def _big(n: int | float) -> str:
    """R's `format(n, big.mark = ",", scientific = FALSE)` of a whole number."""
    return format(int(n), ",")


@dataclass(frozen=True, eq=False, repr=False)
class ScaleProduct:
    """Named axes (each a named NestedScale) and one data key column per axis.

    Experimental: this feature may change or be removed in a later version.

    Built with `scale_product()`. `repr()` is R's one-line `format()`,
    `str()` what R's `print()` shows, and `scale_summary()` R's `summary()`.
    Two products are equal when their axes, keys, joint weights and meta
    are.
    """

    axes: dict[str, NestedScale]
    keys: dict[str, str]
    joint_weights: Any = None
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        errs = _validate_product(self)
        if errs:
            _stop("<nestedscales::ScaleProduct> object is invalid:\n%s",
                  "\n".join("- " + e for e in errs))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ScaleProduct):
            return NotImplemented
        return (self.axes == other.axes and self.keys == other.keys
                and self.meta == other.meta
                and _same(self.joint_weights, other.joint_weights))

    __hash__ = None  # type: ignore[assignment]

    def __repr__(self) -> str:
        return "<ScaleProduct[%s] leaves=%s>" % (
            " x ".join(self.axes), _big(product_size(self)["total"]))

    def __str__(self) -> str:
        return _format_product(self)


def _format_product(x: ScaleProduct) -> str:
    """The lines R's `print()` writes for a product."""
    sz = product_size(x)
    meta = x.meta if isinstance(x.meta, Mapping) else {}
    out = ["ScaleProduct: %s" % (meta.get("name") or "<unnamed>")]
    if meta.get("desc"):
        out.append("Description: %s" % meta["desc"])
    out.append("Axes (%d):" % len(x.axes))
    w = max(len(a) for a in x.axes)
    for ax, s in x.axes.items():
        out.append("  %s : %s '%s'  %s  leaves %s  key: %s" % (
            ax.ljust(w), scale_vocab(s)["object"], s.meta.get("name") or "",
            "/".join(s.frames), _big(sz["axes"][ax]), x.keys[ax]))
    # R formats the per-axis counts as one vector: right-justified to a
    # common width
    counts = [_big(n) for n in sz["axes"].values()]
    width = max(len(c) for c in counts)
    out.append("Leaves: %s = %s  (not materialised)" % (
        " x ".join(c.rjust(width) for c in counts), _big(sz["total"])))
    cov = product_coverage(x)
    if any(c < 1 for c in cov.values()):
        out.append("Coverage: %s = %.1f%%" % (
            " x ".join("%s %.1f%%" % (a, 100 * c) for a, c in cov.items()),
            100 * math.prod(cov.values())))
    if x.joint_weights is not None:
        out.append("Joint weights: attached")
    return "\n".join(out)


def _validate_product(self: ScaleProduct) -> list[str]:
    errs: list[str] = []
    axes, keys = self.axes, self.keys
    if not isinstance(axes, Mapping):
        return ["`axes` must be a list of NestedScale objects"]
    if len(axes) < 2:
        errs.append("a product needs at least 2 axes")
    if any(not isinstance(k, str) or k == "" for k in axes):
        errs.append("every axis must be named")
    for nm, a in axes.items():
        if isinstance(a, ScaleProduct):
            errs.append("axis `%s` is itself a product; pass its axes directly "
                        "instead of nesting" % nm)
            continue
        if not isinstance(a, NestedScale):
            errs.append("axis `%s` is not a NestedScale object" % nm)
            continue
        if not a.meta.get("name"):
            errs.append("axis `%s` has no name; a product's axes must be named "
                        "scales (set meta$name)" % nm)
    if not isinstance(keys, Mapping):
        errs.append("`keys` must be a named character vector")
    elif not errs:
        if set(keys) != set(axes):
            errs.append("`keys` must have exactly one entry per axis")
        else:
            vals = list(keys.values())
            dup = list(dict.fromkeys(v for i, v in enumerate(vals) if v in vals[:i]))
            if dup:
                errs.append("axes resolve to the same key column: %s. Data on a "
                            "product carries one column per axis, so the columns "
                            "must differ -- pass `keys=` to name them."
                            % _preview(dup))
    if self.joint_weights is not None:
        errs.append("`joint_weights` is reserved and must be NULL")
    return errs


def scale_product(*args: Any, name: str = "", desc: str = "",
                  keys: Mapping[str, str] | None = None, joint_weights: Any = None,
                  **axes: NestedScale) -> ScaleProduct:
    """Combine named scales into a product: `scale_product(time=cal, space=gs)`.

    Experimental: this feature may change or be removed in a later version.

    The axes are keyword arguments and their names become the axis names;
    `name`, `desc`, `keys` and `joint_weights` are arguments of this
    function, so an axis cannot have one of those names (`RESERVED_AXES`).
    Keys default to each axis's own leaf column; when two collide, the axis
    names.

    Examples
    --------
    >>> import nestedscales as ns
    >>> p = ns.scale_product(a=ns.scale_example(), b=ns.scale_example2())
    >>> p
    <ScaleProduct[a x b] leaves=28>
    >>> ns.product_size(p)
    {'axes': {'a': 7, 'b': 4}, 'total': 28}
    """
    if args:
        _stop("every axis must be named, e.g. "
              "scale_product(time = cal, space = gs)")
    if not isinstance(name, str) or not isinstance(desc, str):
        _stop("`name` and `desc` must be strings; %s are arguments of "
              "scale_product() and cannot be axis names",
              ", ".join("`%s`" % a for a in RESERVED_AXES))
    if not axes:
        _stop("pass the axes as named arguments, e.g. scale_product(time = cal)")
    own = {a: (s.leaf if isinstance(s, NestedScale) else None)
           for a, s in axes.items()}
    if keys is None:
        vals = [v for v in own.values() if v is not None]
        keys = ({a: a for a in axes} if len(set(vals)) != len(vals) else own)
    else:
        if not isinstance(keys, Mapping) or not all(
                isinstance(v, str) for v in keys.values()):
            _stop("`keys` must be a named character vector, one entry per axis")
        unknown = [k for k in keys if k not in axes]
        if unknown:
            _stop("`keys` names unknown axes: %s", _preview(unknown))
        keys = {**own, **keys}
    return ScaleProduct(axes=dict(axes), keys=dict(keys), joint_weights=joint_weights,
                        meta={"name": name, "desc": desc})


def _check_product(x: object, arg: str = "x") -> None:
    if not isinstance(x, ScaleProduct):
        _stop("`%s` must be a ScaleProduct object", arg)


def scale_axes(x: ScaleProduct, axis: str | None = None):
    """All axes (name -> scale), or one axis.

    Experimental: this feature may change or be removed in a later version.
    """
    _check_product(x)
    if axis is None:
        return dict(x.axes)
    if not isinstance(axis, str):
        _stop("`axis` must be a single axis name; one of: %s", ", ".join(x.axes))
    if axis not in x.axes:
        _stop('`axis` = "%s" is not an axis of this product; one of: %s', axis,
              ", ".join(x.axes))
    return x.axes[axis]


def product_keys(x: ScaleProduct) -> dict[str, str]:
    """Axis -> data key column.

    Experimental: this feature may change or be removed in a later version.
    """
    _check_product(x)
    return dict(x.keys)


def product_frames(x: ScaleProduct) -> dict[str, list[str]]:
    """Axis -> the frame names of its scale, coarsest first.

    Experimental: this feature may change or be removed in a later version.
    """
    _check_product(x)
    return {a: scale_frames(s) for a, s in x.axes.items()}


def product_weights(x: ScaleProduct) -> dict[str, list[str]]:
    """Axis -> the weight column names of its scale (possibly none).

    Experimental: this feature may change or be removed in a later version.
    """
    _check_product(x)
    return {a: scale_weights(s) for a, s in x.axes.items()}


def product_size(x: ScaleProduct) -> dict[str, Any]:
    """Leaves per axis (`axes`) and the size of the never materialised
    product (`total`), both whole numbers.

    Experimental: this feature may change or be removed in a later version.
    """
    _check_product(x)
    n = {a: s.leaftable.num_rows for a, s in x.axes.items()}
    return {"axes": n, "total": math.prod(n.values())}


def product_coverage(x: ScaleProduct, weight: str | None = None) -> dict[str, float]:
    """Axis -> the fraction of its root parent's weight that the axis still
    carries (`scale_coverage()`), 1 for an axis that was never subset.

    `weight` names the weight column to read on every axis; None takes each
    axis's default weight, and an axis without weights covers 1. The joint
    coverage of the product is the product of the entries.

    Experimental: this feature may change or be removed in a later version.
    """
    _check_product(x)
    out = {}
    for a, s in x.axes.items():
        w = weight or s.meta.get("default_weight") or (
            scale_weights(s)[0] if scale_weights(s) else None)
        out[a] = 1.0 if w is None else scale_coverage(s, w)
    return out


def scale_is_product(x: object) -> bool:
    """Is `x` a ScaleProduct?"""
    return isinstance(x, ScaleProduct)


def scale_product_class() -> type[ScaleProduct]:
    """The ScaleProduct class, for `isinstance()` checks and dispatch."""
    return ScaleProduct


# Summary ---------------------------------------------------------------------

_AXIS_ROWS = pa.schema([("axis", pa.string()), ("scale", pa.string()),
                        ("frames", pa.int32()), ("leaves", pa.int32()),
                        ("key", pa.string()), ("coverage", pa.float64())])


@dataclass(frozen=True, eq=False)
class ProductSummary:
    """The quantitative view of a product (R: `summary()` ->
    `summary_ScaleProduct`).

    `axes` is a table with one row per axis: `axis`, `scale` (the name of
    its scale), `frames` (how many), `leaves`, `key` and `coverage`.
    `total` is the size of the product, `coverage` the per-axis coverage,
    `joint_coverage` their product, and `joint_weights` whether joint
    weights are attached.
    """

    name: str
    desc: str
    axes: pa.Table
    total: int
    coverage: dict[str, float]
    joint_coverage: float
    joint_weights: bool

    def __eq__(self, other: object) -> bool:
        if type(other) is not type(self):
            return NotImplemented
        return all(_same(getattr(self, f.name), getattr(other, f.name))
                   for f in dataclasses.fields(self))

    __hash__ = None  # type: ignore[assignment]

    def __str__(self) -> str:
        out = ["<summary of ScaleProduct%s>" % (" '%s'" % self.name
                                                 if self.name else "")]
        if self.desc:
            out.append("  desc:           %s" % self.desc)
        out.append("  axes:           %d" % self.axes.num_rows)
        for r in self.axes.to_pylist():
            out.append("    %s -> '%s'  %d frames, %s leaves, key `%s`%s" % (
                r["axis"], r["scale"], r["frames"], _big(r["leaves"]), r["key"],
                "  [%.1f%% covered]" % (100 * r["coverage"])
                if r["coverage"] < 1 else ""))
        out.append("  leaves:         %s" % _big(self.total))
        if self.joint_coverage < 1:
            out.append("  joint coverage: %.1f%%" % (100 * self.joint_coverage))
        if self.joint_weights:
            out.append("  joint weights:  attached")
        return "\n".join(out)


def _product_summary(x: ScaleProduct) -> ProductSummary:
    _check_product(x)
    sz, cov = product_size(x), product_coverage(x)
    meta = x.meta if isinstance(x.meta, Mapping) else {}
    axes = pa.table({
        "axis": list(x.axes),
        "scale": [s.meta.get("name") or "" for s in x.axes.values()],
        "frames": [len(s.frames) for s in x.axes.values()],
        "leaves": [sz["axes"][a] for a in x.axes],
        "key": [x.keys[a] for a in x.axes],
        "coverage": [float(cov[a]) for a in x.axes],
    }, schema=_AXIS_ROWS)
    return ProductSummary(
        name=meta.get("name") or "", desc=meta.get("desc") or "", axes=axes,
        total=sz["total"], coverage=cov,
        joint_coverage=float(math.prod(cov.values())),
        joint_weights=x.joint_weights is not None)
