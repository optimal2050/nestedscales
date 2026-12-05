"""Scale definition files (port of R/definition.R) and the catalogue.

A definition is a HEADER plus TABLES. The header (JSON; YAML accepted on the
way in) says what the scale is -- class, leaf column, frames, members, meta --
and where each table lives: INLINE (column-wise, with a type per column) or in
a FILE next to it (Arrow IPC, or CSV with the types recorded).

    <name>.json          one file, every table inline
    <name>.scale/        a bundle: scale.json + leaftable.arrow + ...

R and Python write and read the same bytes. Schema version 2 names the leaf
column `leaf` in the header and the code column of the attribute, alias and
label tables `member`; version 1 named them `key` and `unit`. Version 2 is
written, both are read.
"""
from __future__ import annotations

import functools
import json
import math
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.csv as pcsv
import pyarrow.ipc as ipc

from ._utils import _as_str_tuple, _code, _match_choice, _preview, _stop
from .labels import _as_labels
from .link import scale_id
from .scale_class import (
    NestedScale,
    _check_scale,
    _class_key,
    _finite_sum,
    _legacy_member_col,
    _scale_name,
)

SCHEMA_VERSION = 2
INLINE_MAX_ROWS = 1000
_SCALAR = (str, int, float, bool)
# how R's YAML writer spells a missing value of each type
_YAML_NA = frozenset({".na", ".na.character", ".na.real", ".na.integer"})

# Tables ----------------------------------------------------------------------


def _col_type(field: pa.Field) -> str:
    ty = field.type
    if pa.types.is_dictionary(ty):
        ty = ty.value_type
    if pa.types.is_string(ty) or pa.types.is_large_string(ty):
        return "string"
    if pa.types.is_boolean(ty):
        return "logical"
    if pa.types.is_integer(ty):
        return "integer"
    if pa.types.is_floating(ty):
        return "double"
    _stop("column `%s` is of type %s, which a definition cannot hold",
          field.name, ty)


def _pa_type(code: str) -> pa.DataType:
    return {"string": pa.string(), "double": pa.float64(),
            "integer": pa.int64(), "logical": pa.bool_()}[code]


def _json_value(v: Any) -> Any:
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


def _finite_column(name: str, vals: list) -> list:
    """Refuse an infinite value: a header (JSON or YAML) has no spelling for
    one that every binding reads."""
    if any(isinstance(z, float) and math.isinf(z) for z in vals):
        _stop("column `%s` holds an infinite value, which a definition cannot "
              'hold inline; write a bundle with tables = "arrow"', name)
    return vals


def _table_inline(t: pa.Table) -> dict:
    """Column-wise encoding: `{columns: {name: [...]}, types: {name: code}}`."""
    cols, types = {}, {}
    for f in t.schema:
        types[f.name] = _col_type(f)
        c = t[f.name]
        if pa.types.is_dictionary(c.type):
            c = c.cast(pa.string())
        if pa.types.is_decimal(c.type):
            c = c.cast(pa.float64())
        cols[f.name] = _finite_column(f.name, [_json_value(z)
                                               for z in c.to_pylist()])
    return {"columns": cols, "types": types}


def _table_ref_inline(t: pa.Table) -> dict:
    return {"inline": _table_inline(t)}


def _table_from_inline(enc: Mapping[str, Any]) -> pa.Table:
    cols, types = enc.get("columns"), enc.get("types")
    if cols is None or types is None:
        _stop("an inline table needs `columns` and `types`")
    arrays = {}
    for name, vals in cols.items():
        code = types.get(name)
        if code is None:
            _stop("inline table: column `%s` has no type", name)
        if code not in ("string", "double", "integer", "logical"):
            _stop('unknown column type "%s"', code)
        # a YAML writer gives a one-row column as a scalar
        vals = vals if isinstance(vals, list) else [vals]
        if code == "string":
            vals = [_code(z) for z in vals]
        try:
            arrays[name] = pa.array(vals, _pa_type(code))
        except (pa.ArrowInvalid, pa.ArrowTypeError, TypeError, ValueError):
            _stop("inline table: column `%s` is declared %s and holds values "
                  "that are not", name, code)
    if not arrays:
        return pa.table({})
    if len({len(a) for a in arrays.values()}) > 1:
        _stop("inline table: the columns differ in length (%s)", ", ".join(
            "%s: %d" % (k, len(a)) for k, a in arrays.items()))
    return pa.table(arrays)


def _table_to_file(t: pa.Table, dir: Path, stem: str, mode: str) -> dict:
    if mode == "arrow":
        file = "%s.arrow" % stem
        with ipc.new_file(dir / file, t.schema) as w:
            w.write_table(t)
        return {"file": file, "format": "arrow"}
    file = "%s.csv" % stem
    pcsv.write_csv(t, dir / file)
    return {"file": file, "format": "csv",
            "types": {f.name: _col_type(f) for f in t.schema}}


def _table_from_ref(ref: Mapping[str, Any], dir: Path | None, what: str) -> pa.Table:
    if ref.get("inline") is not None:
        return _table_from_inline(ref["inline"])
    if ref.get("file") is None:
        _stop("the `%s` table has neither `inline` data nor a `file`", what)
    if dir is None:
        _stop("the `%s` table refers to a file, but the definition is a single file",
              what)
    path = Path(dir) / ref["file"]
    if not path.is_file():
        _stop("the `%s` table's file is missing: %s", what, path)
    fmt = ref.get("format") or path.suffix.lstrip(".")
    if fmt == "arrow":
        t = ipc.open_file(path).read_all()
        for i, f in enumerate(t.schema):
            if pa.types.is_dictionary(f.type):
                t = t.set_column(i, f.name, t[f.name].cast(pa.string()))
        return t
    if fmt == "csv":
        types = ref.get("types") or {}
        opts = pcsv.ConvertOptions(
            column_types={k: _pa_type(v) for k, v in types.items()},
            null_values=[""], strings_can_be_null=True)
        return pcsv.read_csv(path, convert_options=opts)
    _stop('unknown table format "%s" for `%s`', fmt, what)


# Meta ------------------------------------------------------------------------


def _meta_encode(meta: Mapping[str, Any], nm: str = "") -> tuple[dict, list[str]]:
    """Encode `meta`: scalars, lists, dicts, tables. A dict of scalars at the
    top level is listed in `vectors` so R reads it back as a named vector. A
    scale becomes `{"_scale": {"name", "id"}}`: a reference, not the object."""
    vectors: list[str] = []

    def enc(z: Any, path: list) -> Any:
        if z is None:
            return None
        if isinstance(z, pa.Table):
            return {"_table": _table_inline(z)}
        if isinstance(z, NestedScale):
            return {"_scale": {"name": _scale_name(z, require=False),
                               "id": scale_id(z)}}
        # numpy scalars and arrays as the Python values they hold
        if isinstance(z, np.generic):
            z = z.item()
        elif isinstance(z, np.ndarray):
            z = z.tolist()
        if isinstance(z, float) and math.isinf(z):
            _stop('the `meta` of "%s" holds a value that cannot be written '
                  "(infinite): %s", nm, "$".join(str(p) for p in path))
        if isinstance(z, bool) or isinstance(z, (int, float, str)):
            return _json_value(z)
        if isinstance(z, Mapping):
            if (len(path) == 1 and z
                    and all(isinstance(v, (*_SCALAR, np.generic))
                            for v in z.values())):
                vectors.append(path[0])
            return {str(k): enc(v, path + [k]) for k, v in z.items()}
        if isinstance(z, (list, tuple)):
            if len(z) == 1 and isinstance(z[0], (*_SCALAR, np.generic)):
                return enc(z[0], path)  # R unboxes a length-1 vector
            return [enc(v, path + [i]) for i, v in enumerate(z)]
        _stop('the `meta` of "%s" holds a value that cannot be written: %s', nm,
              "$".join(str(p) for p in path))

    values = {str(k): enc(v, [k]) for k, v in meta.items()}
    return values, vectors


def _meta_decode(values: Mapping[str, Any] | None, vectors: Sequence[str] = ()) -> dict:
    def dec(z: Any) -> Any:
        if isinstance(z, Mapping):
            if list(z.keys()) == ["_table"]:
                return _table_from_inline(z["_table"])
            return {k: dec(v) for k, v in z.items()}
        if isinstance(z, list):
            return [dec(v) for v in z]
        return z

    return {k: dec(v) for k, v in (values or {}).items()}


# Header ----------------------------------------------------------------------


def _class_name(x: NestedScale) -> str:
    return _class_key(type(x))


def _scale_header(x: NestedScale, tables: Mapping[str, Any]) -> dict:
    from . import __version__

    nm = _scale_name(x, require=False)
    values, vectors = _meta_encode(x.meta, nm)
    hdr: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "nestedscales": __version__,
        "class": _class_name(x),
        "name": nm or None,
        "leaf": x.leaf,
        "frames": list(x.frames),
        "members": {f: list(c) for f, c in x.members.items()},
        "meta": values,
        "tables": dict(tables),
        "payload": {},
    }
    if vectors:
        hdr["meta_vectors"] = vectors
    return hdr


def _header_leaf(hdr: Mapping[str, Any]) -> str:
    """The name of the leaf column recorded in a header of either schema
    version."""
    sv = hdr.get("schema_version")
    if isinstance(sv, (int, float)) and sv < 2:
        return hdr.get("key") or "unit"
    return hdr.get("leaf") or "leaf"


def _unround_coverage(meta: dict, leaftable: pa.Table) -> None:
    """Restore a coverage that a YAML writer rounded.

    R's YAML writer keeps 7 significant digits, which is coarser than the
    tolerance the validator compares the coverage with. A coverage within
    that rounding of the leaftable's share of the parent total is replaced
    by the share; any other value is left for the validator to report.
    """
    cov, pt = meta.get("coverage"), meta.get("parent_totals")
    if not isinstance(cov, Mapping) or not isinstance(pt, Mapping):
        return
    out = dict(cov)
    for w, c in cov.items():
        t = pt.get(w)
        if (w not in leaftable.column_names or isinstance(c, bool)
                or not isinstance(c, (int, float))
                or not isinstance(t, (int, float)) or isinstance(t, bool) or t <= 0):
            continue
        try:
            got = _finite_sum(leaftable[w].to_pylist()) / t
        except TypeError:
            continue
        if abs(got - c) <= 1e-6:
            out[w] = got
    meta["coverage"] = out


def _scale_from_header(hdr: Mapping[str, Any], dir: Path | None,
                       rounded: bool = False) -> NestedScale:
    """The core scale of a header; `rounded` marks a header whose numbers a
    YAML writer may have rounded."""
    sv = hdr.get("schema_version")
    if not isinstance(sv, (int, float)) or sv > SCHEMA_VERSION:
        _stop("this definition has schema_version %s; this version of nestedscales "
              "reads up to %d", "<none>" if sv is None else sv, SCHEMA_VERSION)
    tables = hdr.get("tables") or {}
    if tables.get("leaftable") is None:
        _stop("the definition has no `leaftable`")
    leaftable = _table_from_ref(tables["leaftable"], dir, "leaftable")

    def member_table(what: str) -> pa.Table | None:
        if tables.get(what) is None:
            return None
        t = _table_from_ref(tables[what], dir, what)
        # a schema 1 member table has its codes in a `unit` column
        return _legacy_member_col(t) if sv < 2 else t

    at, al = member_table("attributes"), member_table("aliases")
    lb = member_table("labels")
    meta = _meta_decode(hdr.get("meta"), hdr.get("meta_vectors") or ())
    if hdr.get("name") is not None and meta.get("name") is None:
        meta["name"] = hdr["name"]
    if rounded:
        _unround_coverage(meta, leaftable)
    members = hdr.get("members") or {}
    if not isinstance(members, Mapping):
        _stop("the definition's `members` must map each frame to its codes")
    # a YAML writer gives a one-element sequence as a scalar: one frame, a
    # frame with one member
    return NestedScale(leaftable=leaftable,
                       frames=[_code(f) for f in _as_str_tuple(hdr.get("frames"))],
                       members={f: [_code(c) for c in _as_str_tuple(codes)]
                                for f, codes in members.items()},
                       leaf=_header_leaf(hdr), meta=meta,
                       attributes=at, aliases=al,
                       labels=None if lb is None else _as_labels(lb))


def _write_header(hdr: Mapping[str, Any], file: Path, fmt: str) -> None:
    hdr = _builtin(hdr)
    if fmt == "json":
        try:
            txt = json.dumps(hdr, indent=2, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError) as e:
            _stop("the header of the definition cannot be written as JSON: %s", e)
        file.write_text(txt + "\n", encoding="utf-8")
    else:
        import yaml

        try:
            txt = yaml.dump(hdr, Dumper=_yaml_classes()[1], sort_keys=False,
                            allow_unicode=True)
        except yaml.YAMLError as e:
            _stop("the header of the definition cannot be written as YAML: %s", e)
        file.write_text(txt, encoding="utf-8")


def _builtin(z: Any) -> Any:
    """Mappings and sequences as plain dicts and lists (a payload hook may
    hand over read-only or tuple values, which a YAML writer refuses)."""
    if isinstance(z, Mapping):
        return {str(k): _builtin(v) for k, v in z.items()}
    if isinstance(z, (list, tuple)):
        return [_builtin(v) for v in z]
    if isinstance(z, np.generic):
        return z.item()
    return z


# YAML ------------------------------------------------------------------------
# YAML types a plain (unquoted) scalar by its spelling, and the YAML libraries
# of the two languages do not agree on every spelling: `1_000` and `0b11` are
# strings to R's and integers to Python's, `y`, `N` and `+.5` the other way
# round. A header says where strings are -- the frames, the member codes, the
# names, the table columns typed "string" -- so the reader takes those
# scalars as the text that was written, and the writer quotes every string
# that is not plainly a word.

_YAML_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?: [A-Za-z0-9_]+)*\Z")
_YAML_RESERVED = frozenset({"y", "n", "yes", "no", "on", "off", "true", "false",
                            "null", "na", "nan", "inf"})
# the entries of `meta` that are strings by definition
_META_TEXT = ("name", "desc", "parent_name", "default_weight", "default_label",
              "weights", "residuals")


class _Scalar:
    """A plain YAML scalar that was read as something other than a string:
    the value it was resolved to and the text that was written."""

    __slots__ = ("value", "text")

    def __init__(self, value: Any, text: str) -> None:
        self.value, self.text = value, text

    def __hash__(self) -> int:
        return hash(self.text)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Scalar) and other.text == self.text


@functools.cache
def _yaml_classes() -> tuple[type, type]:
    """The loader that keeps the text of every resolved scalar, and the
    dumper that quotes the strings another reader could take for a number,
    a logical or a missing value."""
    import yaml

    class Loader(yaml.SafeLoader):
        def construct_object(self, node: Any, deep: bool = False) -> Any:
            value = super().construct_object(node, deep)
            if isinstance(node, yaml.ScalarNode) and not isinstance(value, str):
                return _Scalar(value, node.value)
            return value

    class Dumper(yaml.SafeDumper):
        pass

    def represent_str(dumper: Any, s: str) -> Any:
        plain = _YAML_WORD.match(s) and s.lower() not in _YAML_RESERVED
        return dumper.represent_scalar("tag:yaml.org,2002:str", s,
                                       style=None if plain else "'")

    Dumper.add_representer(str, represent_str)
    return Loader, Dumper


def _yaml_value(z: Any) -> Any:
    """A parsed YAML tree as plain values: resolved scalars, string keys,
    and R's spellings of a missing value (`.na.character`, `.na.real`,
    `.na.integer`, `.na`) as None."""
    if isinstance(z, dict):
        return {_yaml_text(k): _yaml_value(v) for k, v in z.items()}
    if isinstance(z, list):
        return [_yaml_value(v) for v in z]
    if isinstance(z, _Scalar):
        return z.value
    if isinstance(z, str) and z in _YAML_NA:
        return None
    return z


def _yaml_text(z: Any) -> Any:
    """A parsed YAML tree where strings are expected: every scalar as the
    text that was written, a null and R's missing values as None."""
    if isinstance(z, dict):
        return {_yaml_text(k): _yaml_text(v) for k, v in z.items()}
    if isinstance(z, list):
        return [_yaml_text(v) for v in z]
    if isinstance(z, _Scalar):
        return None if z.value is None else z.text
    if isinstance(z, str) and z in _YAML_NA:
        return None
    return z


def _yaml_table_text(tree: Any, enc: Any) -> None:
    """Give the columns typed "string" of an inline table their text."""
    if not (isinstance(tree, dict) and isinstance(enc, dict)):
        return
    cols, types = tree.get("columns"), enc.get("types")
    if not (isinstance(cols, dict) and isinstance(types, dict)
            and isinstance(enc.get("columns"), dict)):
        return
    for name, vals in cols.items():
        name = _yaml_text(name)
        if types.get(name) == "string":
            enc["columns"][name] = _yaml_text(vals)


def _read_yaml_header(file: Path) -> dict:
    import yaml

    try:
        tree = yaml.load(file.read_text(encoding="utf-8"),
                         Loader=_yaml_classes()[0])
    except yaml.YAMLError as e:
        _stop("`%s` is not valid YAML: %s", file, str(e).split("\n")[0])
    if not isinstance(tree, dict):
        _stop("`%s` does not hold a definition header", file)
    tree = {_yaml_text(k): v for k, v in tree.items()}
    hdr = _yaml_value(tree)
    for k in ("name", "leaf", "key", "class", "frames", "members", "meta_vectors"):
        if tree.get(k) is not None:
            hdr[k] = _yaml_text(tree[k])
    # the sequence of names is a scalar when it has one element
    if hdr.get("meta_vectors") is not None:
        hdr["meta_vectors"] = list(_as_str_tuple(hdr["meta_vectors"]))
    meta = tree.get("meta")
    if isinstance(meta, dict) and isinstance(hdr.get("meta"), dict):
        meta = {_yaml_text(k): v for k, v in meta.items()}
        for k in _META_TEXT:
            if meta.get(k) is not None:
                hdr["meta"][k] = _yaml_text(meta[k])
    for part in ("tables", "payload"):
        refs = tree.get(part)
        if not isinstance(refs, dict):
            continue
        for what, ref in refs.items():
            what = _yaml_text(what)
            if isinstance(ref, dict) and isinstance(hdr[part].get(what), dict):
                ref = {_yaml_text(k): v for k, v in ref.items()}
                _yaml_table_text(ref.get("inline"), hdr[part][what].get("inline"))
    return hdr


def _read_header(file: Path) -> dict:
    ext = file.suffix.lower()
    if ext == ".json":
        return json.loads(file.read_text(encoding="utf-8"))
    if ext in (".yaml", ".yml"):
        return _read_yaml_header(file)
    _stop("`%s` is not a .json, .yaml or .yml header", file)


# Payload hooks and the class registry ----------------------------------------


@functools.singledispatch
def scale_write_payload(x: NestedScale, dir: Path | None, header: dict) -> dict:
    """Write a subclass's payload in a definition; returns the header.

    Called by `write_scale()` after the core tables are written, with the
    subclass object, the bundle directory (None for a single-file
    definition, which can hold inline data only) and the header so far. The
    method writes its files and returns the header with its entries added
    under `"payload"`; it may also adjust `"meta"` and `"meta_vectors"` (the
    top-level meta entries the other binding reads as named vectors). The
    `NestedScale` default returns the header unchanged.
    """
    return header


@functools.singledispatch
def scale_read_payload(x: NestedScale, dir: Path | None,
                       header: Mapping) -> NestedScale:
    """Rebuild a subclass from the core scale and its payload files.

    Called by `read_scale()` with the CORE scale rebuilt from the header, the
    directory the files are in and the header; dispatched on the class
    registered under the header's `class` (see `register_scale_class()`),
    so the method is registered for the subclass and receives a plain
    `NestedScale`. It returns the subclass object. A scale held in `meta`
    arrives as its reference, `{"_scale": {"name", "id"}}`.
    """
    return x


_SCALE_CLASSES: dict[str, type] = {}


def register_scale_class(cls: type) -> str:
    """Register a NestedScale subclass under its `pkg::Name` so `read_scale()`
    can give it back."""
    if not (isinstance(cls, type) and issubclass(cls, NestedScale)):
        _stop("`class` must inherit from scale_class()")
    key = _class_key(cls)
    _SCALE_CLASSES[key] = cls
    return key


def list_scale_classes() -> list[str]:
    """The names of the registered classes, as `<package>::<Class>`, sorted:
    the classes `read_scale()` can give back."""
    return sorted(_SCALE_CLASSES)


# write_scale / read_scale ----------------------------------------------------

_HEADERS = ("scale.json", "scale.yaml", "scale.yml")


def write_scale(x: NestedScale, path: str | os.PathLike, format: str = "json",
                tables: str = "auto", overwrite: bool = False) -> Path:
    """Write a scale as a definition: one file (`.json`/`.yaml`) with inline
    tables, or a bundle directory with `scale.json` and table files.

    Schema version 2 is written. The label table is written when the scale
    has labels. A scale held in `meta` is written as a reference, its name
    and `scale_id()`.

    `meta` may hold strings, numbers (numpy scalars included), booleans,
    None, lists, dicts and tables. As in R, a list of one scalar is written
    as that scalar and so reads back as a scalar, not as a one-element
    list; NaN is written as null; an infinite number, or a value of another
    type, is an error raised before any file is written.

    Examples
    --------
    >>> import os, tempfile
    >>> import nestedscales as ns
    >>> s = ns.scale_example()
    >>> with tempfile.TemporaryDirectory() as d:
    ...     path = ns.write_scale(s, os.path.join(d, "example.json"))
    ...     back = ns.read_scale(path)
    >>> ns.scale_id(back) == ns.scale_id(s)
    True
    """
    _check_scale(x, "x")
    tables = _match_choice(tables, ("auto", "inline", "arrow", "csv"), "tables")
    format = _match_choice(format, ("json", "yaml"), "format")
    path = Path(path)
    ext = path.suffix.lower()
    single = ext in (".json", ".yaml", ".yml")
    if single:
        fmt_ext = "json" if ext == ".json" else "yaml"
        if format != fmt_ext and format != "json":
            _stop("`path` ends in %s but `format` is \"%s\"", ext, format)
        format = fmt_ext
        if tables not in ("auto", "inline"):
            _stop("a single-file definition can only inline its tables; write a "
                  'bundle directory for tables = "%s"', tables)
        tables = "inline"

    core = {"leaftable": x.leaftable, "attributes": x.attributes, "aliases": x.aliases}
    # written only when present, so a definition without labels stays
    # readable by a version that does not know the table
    if x.labels.num_rows > 0:
        core["labels"] = x.labels
    if tables == "auto":
        n = sum(t.num_rows for t in core.values())
        tables = "inline" if n <= INLINE_MAX_ROWS else "arrow"

    if single:
        if path.exists() and not overwrite:
            _stop("`%s` already exists; pass overwrite = TRUE to replace it", path)
        dir: Path | None = None
        header_file = path
    else:
        dir = path
        header_file = dir / ("scale.%s" % format)
        if dir.exists():
            present = [p.name for p in dir.iterdir()]
            old = [h for h in _HEADERS if h in present]
            if old:
                if not overwrite:
                    _stop("`%s` already holds a definition; pass overwrite = TRUE", dir)
                _remove_bundle(dir, old)
            elif present:
                _stop("`%s` exists and is not a scale bundle; a bundle is only "
                      "written into an empty directory", dir)
        else:
            dir.mkdir(parents=True)

    refs = {}
    for what, t in core.items():
        if tables == "inline" or t.num_rows == 0:
            refs[what] = _table_ref_inline(t)
        else:
            refs[what] = _table_to_file(t, dir, what, tables)  # type: ignore[arg-type]
    hdr = _scale_header(x, refs)
    hdr = scale_write_payload(x, dir, hdr)
    _write_header(hdr, header_file, format)
    return path


def _remove_bundle(dir: Path, old: Sequence[str]) -> None:
    for h in old:
        try:
            hdr = _read_header(dir / h)
        except Exception:
            hdr = {}
        files = [h]
        for ref in list((hdr.get("tables") or {}).values()) + \
                list((hdr.get("payload") or {}).values()):
            if isinstance(ref, Mapping) and ref.get("file"):
                files.append(ref["file"])
        for f in set(files):
            p = dir / f
            if p.is_file():
                p.unlink()


def read_scale(path: str | os.PathLike, package: str | None = None,
               cls: str = "stored") -> NestedScale:
    """Read a definition file, a bundle directory or a catalogue id.

    Schema versions 1 and 2 are read. The scale comes back as the class it
    was written from when that class is registered; `cls="core"` gives the
    plain `NestedScale` (R spells the argument `class`, a reserved word in
    Python). A definition written by either binding is read, with a JSON or
    a YAML header."""
    cls = _match_choice(cls, ("stored", "core"), "cls")
    p = Path(path)
    if p.is_dir():
        hdrs = [h for h in _HEADERS if (p / h).is_file()]
        if not hdrs:
            _stop("`%s` is a directory but holds no scale.json or scale.yaml", p)
        if len(hdrs) > 1:
            _stop("`%s` holds both %s; keep one", p, " and ".join(hdrs))
        dir, header_file = p, p / hdrs[0]
    elif p.is_file():
        dir, header_file = p.parent, p
    else:
        header_file = Path(_resolve_scale_id(str(path), package))
        dir = header_file.parent
    hdr = _read_header(header_file)
    core = _scale_from_header(hdr, dir,
                              rounded=header_file.suffix.lower() != ".json")
    stored = hdr.get("class") or "nestedscales::NestedScale"
    if cls == "core" or stored == "nestedscales::NestedScale":
        return core
    klass = _SCALE_CLASSES.get(stored)
    if klass is None:
        _stop("this definition was written from a %s, and no such class is "
              "registered (is its package loaded?); pass cls = \"core\" for the "
              "plain NestedScale", stored)
    impl = scale_read_payload.dispatch(klass)
    if impl is scale_read_payload.dispatch(NestedScale):
        _stop("class %s is registered but has no scale_read_payload() method",
              stored)
    return impl(core, dir, hdr)


# Catalogue -------------------------------------------------------------------

_SCALE_DIRS: dict[str, dict] = {}


_DIR_SCHEMA = pa.schema([("package", pa.string()), ("path", pa.string())])
_CATALOG_SCHEMA = pa.schema([
    ("id", pa.string()), ("name", pa.string()), ("kind", pa.string()),
    ("leaf", pa.string()), ("frames", pa.string()), ("n_leaves", pa.int32()),
    ("package", pa.string()), ("path", pa.string())])


def register_scale_dir(path: str | os.PathLike, package: str | None = None) -> str:
    """Register a directory of definition files or bundles, so that
    `scale_catalog()` lists them and `read_scale()` opens one by its id.

    `package` names the package that ships the directory and is the registry
    key; without it the key is the resolved path, and the directory is
    listed with a null `package`. Registering a key again replaces it.
    Returns the key.
    """
    if package is not None and not (isinstance(package, str) and package != ""):
        _stop("`package` must be a single string or NULL")
    p = Path(path)
    if not p.is_dir():
        _stop("`%s` is not a directory", path)
    p = p.resolve()
    key = package or str(p)
    _SCALE_DIRS[key] = {"package": package, "path": str(p)}
    return key


def list_scale_dirs() -> pa.Table:
    """The registered directories: a table with the columns `package` (null
    for a directory registered without one) and `path`, sorted by registry
    key."""
    return pa.Table.from_pylist([_SCALE_DIRS[k] for k in sorted(_SCALE_DIRS)],
                                schema=_DIR_SCHEMA)


def clear_scale_dirs() -> None:
    """Forget every registered directory, the binding's own included; the
    files are left as they are."""
    _SCALE_DIRS.clear()


def _dir_definitions(path: Path) -> list[tuple[str, Path]]:
    out = []
    for e in sorted(path.iterdir()):
        if e.is_dir():
            hdrs = [h for h in _HEADERS if (e / h).is_file()]
            if hdrs:
                out.append((e.name[:-6] if e.name.endswith(".scale") else e.name,
                            e / hdrs[0]))
        elif e.suffix.lower() in (".json", ".yaml", ".yml"):
            out.append((e.stem, e))
    return out


def scale_catalog() -> pa.Table:
    """Every definition the registered directories hold (headers only).

    A table with one row per definition: `id` (what `read_scale()` takes),
    `name`, `kind` (the class, without its package), `leaf` (the name of
    the leaf column), `frames` (joined by `/`), `n_leaves`, `package` and
    `path`, sorted by `id`.
    """
    return pa.Table.from_pylist(_catalog_rows(), schema=_CATALOG_SCHEMA)


def _catalog_rows() -> list[dict]:
    rows = []
    for d in list_scale_dirs().to_pylist():
        for id_, file in _dir_definitions(Path(d["path"])):
            try:
                hdr = _read_header(file)
            except Exception:
                continue
            ref = (hdr.get("tables") or {}).get("leaftable") or {}
            if ref.get("inline") is not None:
                cols = ref["inline"].get("columns") or {}
                first = next(iter(cols.values())) if cols else []
                n = len(first) if isinstance(first, list) else 1
            else:
                try:
                    n = _table_from_ref(ref, file.parent, "leaftable").num_rows
                except Exception:
                    n = None
            cls = hdr.get("class") or "nestedscales::NestedScale"
            rows.append({"id": id_, "name": hdr.get("name"),
                         "kind": cls.split("::")[-1],
                         "leaf": _header_leaf(hdr),
                         "frames": "/".join(str(f) for f in
                                            _as_str_tuple(hdr.get("frames"))),
                         "n_leaves": n, "package": d["package"], "path": str(file)})
    return sorted(rows, key=lambda r: (r["id"], r["package"] or ""))


def _resolve_scale_id(id_: str, package: str | None = None) -> str:
    cat = _catalog_rows()
    hit = [r for r in cat if r["id"] == id_]
    if package is not None:
        hit = [r for r in hit if r["package"] == package]
    if not hit:
        _stop("`%s` is neither a file nor a definition in the catalogue (ids: %s)",
              id_, _preview(sorted({r["id"] for r in cat}), 6) if cat else "<none>")
    if len(hit) > 1:
        _stop("`%s` is shipped by several packages (%s); pass `package=`", id_,
              ", ".join(str(r["package"]) for r in hit))
    return hit[0]["path"]


def _register_shipped() -> None:
    """The definitions vendored with the binding (`data/`)."""
    d = Path(__file__).with_name("data")
    if d.is_dir():
        register_scale_dir(d, package="nestedscales")


_register_shipped()
