"""The data-backend layer (R: the `backend_*` functions of R/backend.R).

A package built on the engine uses these to accept the same inputs as the
core verbs and to hand results back in the caller's type. The functions R
exports are exported from the package as well; `backend_scan()` and
`backend_distinct()`, which R keeps internal, are reached through
`nestedscales.extend` (or this module).
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

from . import _backend
from ._backend import Backend


def backend_of(data: Any, arg: str = "data") -> Backend:
    """Classify a data argument; error when it is not a supported table.

    `arg` is the argument name the error message uses.
    """
    return _backend.backend_of(data, arg)


def backend_is_lazy(backend: Backend) -> bool:
    """Is this a lazy backend (pyarrow Dataset, polars LazyFrame)?"""
    return backend.lazy


def backend_schema(data: Any, backend: Backend | None = None) -> pa.Schema:
    """Column names and types, without scanning a lazy input."""
    return _backend.schema_of(data, backend or backend_of(data))


def backend_scan(data: Any, backend: Backend | None = None,
                 columns: Sequence[str] | None = None,
                 filter: pc.Expression | None = None) -> pa.Table:
    """Materialise the needed columns (and rows) of a data argument, pushing
    the projection and filter into the scan of a lazy input.

    `columns=None` reads every column; `filter` is a `pyarrow.compute`
    expression. Not exported by R, where it is internal.
    """
    return _backend.scan(data, backend or backend_of(data), columns, filter)


def backend_pull(table: Any) -> pa.Table:
    """Any supported table, collected into a `pyarrow.Table`."""
    return _backend.as_table(table, "table")


def backend_restore(table: pa.Table, backend: Backend,
                    collect: bool | None = None) -> Any:
    """A result in the caller's type: pandas, polars, a LazyFrame (unless
    `collect`), or a `pyarrow.Table`."""
    return _backend.restore(table, backend, collect)


def backend_bind_rows(parts: Sequence[pa.Table]) -> pa.Table:
    """Row-bind tables, unifying their schemas."""
    return _backend.bind_rows(parts)


def backend_distinct(data: Any, columns: Sequence[str],
                     backend: Backend | None = None) -> pa.Table:
    """Distinct combinations of `columns` in first-appearance order, as a
    `pyarrow.Table`.

    `data` is any supported table; only `columns` are read from a lazy one.
    Not exported by R, where it is internal.
    """
    columns = list(columns)
    if isinstance(data, pa.Table):
        return _backend.distinct_rows(data, columns)
    t = _backend.scan(data, backend or backend_of(data), columns)
    return _backend.distinct_rows(t, columns)


__all__ = ["Backend", "backend_bind_rows", "backend_distinct", "backend_is_lazy",
           "backend_of", "backend_pull", "backend_restore", "backend_scan",
           "backend_schema"]
