"""Internal utilities: error and warning classes, message helpers.

Port of R/utils.R. Messages are kept verbatim so both bindings report the
same text.
"""
from __future__ import annotations

import warnings
from collections.abc import Iterable, Sequence


class NestedScalesError(ValueError):
    """Raised for every user-facing error (R: `.stop()`)."""


class NestedScalesWarning(UserWarning):
    """Issued for every user-facing warning (R: `.warn()`)."""


def _stop(msg: str, *args: object) -> None:
    raise NestedScalesError(msg % args if args else msg)


def _warn(msg: str, *args: object) -> None:
    warnings.warn(msg % args if args else msg, NestedScalesWarning, stacklevel=3)


def _preview(x: Iterable[object], n: int = 3) -> str:
    """Truncated comma-separated preview of a sequence."""
    x = [str(v) for v in x]
    if len(x) <= n:
        return ", ".join(x)
    return "%s, ... (%d total)" % (", ".join(x[:n]), len(x))


def _as_str_tuple(x: object) -> tuple:
    """A string or a sequence of strings as a tuple (R: a character vector).

    A bare string is one element, never split into characters, and so is any
    other value that cannot be iterated (a number). Non-string elements are
    kept as they are so the validator can name them.
    """
    if x is None:
        return ()
    if isinstance(x, (str, bytes)) or not isinstance(x, Iterable):
        return (x,)
    return tuple(x)


def _code(v: object) -> object:
    """One member code as R's `as.character()` spells it: a whole number
    without a decimal point, None kept."""
    if v is None or isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if hasattr(v, "item") and not isinstance(v, (int, float)):
        v = v.item()  # a numpy scalar
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _as_codes(x: object) -> tuple:
    """Member codes as a tuple of strings: one code or a sequence of them,
    coerced as the leaftable's frame columns are."""
    return tuple(_code(v) for v in _as_str_tuple(x))


def _match_choice(value: object, choices: Sequence[str], arg: str) -> str:
    """R's `match.arg(value)` over `choices`: an exact value, else a unique
    prefix; None is the first choice."""
    if value is None:
        return choices[0]
    if isinstance(value, str):
        if value in choices:
            return value
        hits = [c for c in choices if value and c.startswith(value)]
        if len(hits) == 1:
            return hits[0]
    _stop("`%s` should be one of: %s", arg, ", ".join(choices))


class _FrozenDict(dict):
    """A dict that refuses changes: the `meta` and `members` of a scale.

    Reads, `dict(x)`, `{**x}`, `x | other`, `.copy()` (a plain dict), JSON
    encoding and pickling behave as for a dict. Only the top level is
    read-only; values that are themselves containers are not copied.
    """

    __slots__ = ()

    def _refuse(self, *args: object, **kwargs: object) -> None:
        raise TypeError(
            "the `meta` and `members` of a scale are read-only; build a "
            "changed copy, e.g. scale_set_props(x, check=True, "
            "meta={**x.meta, ...})")

    __setitem__ = __delitem__ = __ior__ = _refuse  # type: ignore[assignment]
    clear = pop = popitem = setdefault = update = _refuse  # type: ignore[assignment]

    def copy(self) -> dict:
        return dict(self)

    def __reduce__(self) -> tuple:
        return (type(self), (dict(self),))


def _format_totals(values: Sequence[float], digits: int = 6) -> list[str]:
    """R's `format(values, big.mark = ",", digits = 6)`: the numbers as one
    vector, with the fewest decimals that show each to `digits` significant
    digits, in fixed notation unless the scientific one is narrower, and
    right-justified to a common width."""
    sig, exp = [], []
    for v in values:
        mant, e = ("%.*e" % (digits - 1, abs(v))).split("e")
        sig.append(len(mant.replace(".", "").rstrip("0")) or 1)
        exp.append(int(e))
    if not sig:
        return []
    neg = int(any(v < 0 for v in values))
    left = max(max(exp) + 1, 1)
    right = max(0, max(s - e - 1 for s, e in zip(sig, exp, strict=True)))
    fixed = neg + left + (right > 0) + right
    wide = max(exp) >= 100 or min(exp) <= -99
    sci = neg + (max(sig) > 1) + (max(sig) - 1) + 4 + (2 if wide else 1)
    if fixed <= sci:
        out = [f"{v:,.{right}f}" for v in values]
    else:
        out = ["%.*e" % (max(sig) - 1, v) for v in values]
    width = max(len(z) for z in out)
    return [z.rjust(width) for z in out]
