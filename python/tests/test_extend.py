"""`nestedscales.extend`: the public module for packages built on the engine.

Its names and signatures are a contract with those packages, so they are
pinned here; the subclass below is built with the module alone, without a
private name of the engine."""
import inspect
import json
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pytest

import nestedscales as ns
from nestedscales import NestedScalesError, extend

NAMES = {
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
}

SIGNATURES = {
    "scale_init": "(x, **fields)",
    "scale_construct": "(x)",
    "scale_errors": "(x)",
    "register_scale_validator": "(cls, validator=None)",
    "set_scale_package": "(cls, package)",
    "register_scale_class": "(cls)",
    "scale_alias_property": "(name)",
    "scale_set_props": "(x, check=False, **props)",
    "scale_validate": "(x)",
    "join_na": "(left, right, keys, join_type='left outer')",
    "recast_complete": "(res, idc, out_keys, key, id_cols, values)",
    "group_parts": "(rule, val, ww, na_rm)",
    "group_result": "(rule, g, na_rm)",
    "format_totals": "(values, digits=6)",
    "backend_of": "(data, arg='data')",
    "backend_is_lazy": "(backend)",
    "backend_schema": "(data, backend=None)",
    "backend_scan": "(data, backend=None, columns=None, filter=None)",
    "backend_pull": "(table)",
    "backend_restore": "(table, backend, collect=None)",
    "backend_bind_rows": "(parts)",
    "backend_distinct": "(data, columns, backend=None)",
    "empty_attributes": "()",
    "empty_aliases": "()",
    "empty_labels": "()",
}

HOOKS = {
    "scale_vocab": "(x)",
    "scale_payload_slice": "(x, i)",
    "scale_payload_collapse": "(x, map)",
    "scale_payload_parts": "(x)",
    "scale_write_payload": "(x, dir, header)",
    "scale_read_payload": "(x, dir, header)",
    "scale_leaf_pairs": "(x, source, target, weight=None, **kwargs)",
}


def signature(fn):
    """A signature without its annotations."""
    sig = inspect.signature(fn)
    return str(sig.replace(
        parameters=[p.replace(annotation=inspect.Parameter.empty)
                    for p in sig.parameters.values()],
        return_annotation=inspect.Signature.empty))


def test_the_module_exports_exactly_these_names():
    assert set(extend.__all__) == NAMES
    assert len(extend.__all__) == len(NAMES)
    for name in NAMES:
        assert getattr(extend, name) is not None
        assert not name.startswith("_")


@pytest.mark.parametrize("name", sorted(SIGNATURES))
def test_signature(name):
    assert signature(getattr(extend, name)) == SIGNATURES[name]


@pytest.mark.parametrize("name", sorted(HOOKS))
def test_hooks_are_single_dispatch_with_this_signature(name):
    hook = getattr(extend, name)
    assert callable(hook.register) and callable(hook.dispatch)
    assert signature(hook) == HOOKS[name]
    assert hook is getattr(ns, name)


def test_every_function_is_documented():
    for name in NAMES:
        obj = getattr(extend, name)
        if callable(obj):
            assert (inspect.getdoc(obj) or "").strip(), name
    assert "For packages built on the engine" in extend.__doc__


def test_the_engine_exports_are_the_same_objects():
    for name in ("backend_of", "backend_pull", "backend_restore", "backend_schema",
                 "backend_is_lazy", "backend_bind_rows", "scale_set_props",
                 "scale_validate", "register_scale_class", "recast"):
        assert getattr(extend, name) is getattr(ns, name)
    # the two helpers R keeps internal are not top-level exports
    assert "backend_scan" not in ns.__all__ and "backend_distinct" not in ns.__all__
    from nestedscales import backend

    assert extend.backend_scan is backend.backend_scan
    assert extend.backend_distinct is backend.backend_distinct


def test_member_table_schemas_live_here_and_not_at_the_top_level():
    internal = ("ATTR_SCHEMA", "ALIAS_SCHEMA", "LABEL_SCHEMA", "empty_attributes",
                "empty_aliases", "empty_labels")
    for name in internal:
        assert name not in ns.__all__ and not hasattr(ns, name)
    assert extend.empty_attributes().schema == extend.ATTR_SCHEMA
    assert extend.empty_aliases().schema == extend.ALIAS_SCHEMA
    assert extend.empty_labels().schema == extend.LABEL_SCHEMA
    assert extend.empty_labels().num_rows == 0
    assert extend.LABEL_SCHEMA.names == ["frame", "member", "variant", "label"]


# A subclass built with the public module alone --------------------------------


@dataclass(init=False, frozen=True, eq=False, repr=False)
class Zones(extend.NestedScale):
    """A dimension subclass with one per-leaf field and one plain field."""

    area: Any = None
    unit: str = "km2"

    def __init__(self, leaftable, frames, members, area=None, unit="km2",
                 meta=None):
        extend.scale_init(self, leaftable=leaftable, frames=frames,
                          members=members, leaf=frames[-1],
                          meta={"name": "zones", **(meta or {})},
                          area=None if area is None else tuple(area), unit=unit)
        extend.scale_construct(self)


extend.set_scale_package(Zones, "zonepkg")


@extend.register_scale_validator(Zones)
def _zones_errors(x):
    errs = []
    if x.area is not None and len(x.area) != x.leaftable.num_rows:
        errs.append("`area` must have one entry per leaf")
    if not isinstance(x.unit, str):
        errs.append("`unit` must be a string")
    return errs


@extend.scale_payload_slice.register(Zones)
def _zones_slice(x, i):
    if x.area is None:
        return x
    return extend.scale_set_props(x, area=tuple(x.area[k] for k in i))


def zones(**kwargs):
    lt = pa.table({"land": ["n", "n", "s"], "zone": ["z1", "z2", "z3"],
                   "pop": [1.0, 2.0, 3.0]})
    return Zones(lt, ("land", "zone"),
                 {"land": ("n", "s"), "zone": ("z1", "z2", "z3")},
                 **{"area": (10.0, 20.0, 30.0), "meta": {"weights": ("pop",)},
                    **kwargs})


def test_scale_init_and_construct_build_a_subclass():
    z = zones()
    assert isinstance(z, Zones) and z.area == (10.0, 20.0, 30.0)
    assert z.leaf == "zone" and z.frames == ("land", "zone")
    # the fields the constructor did not set have their defaults
    assert z.attributes.schema == extend.ATTR_SCHEMA and z.labels.num_rows == 0
    assert extend.scale_errors(z) == []
    with pytest.raises(AttributeError):
        z.area = None  # frozen: only scale_init() stores a field


def test_validator_runs_after_the_core_checks_and_names_the_package():
    with pytest.raises(NestedScalesError) as e:
        zones(area=(1.0,))
    assert str(e.value) == ("<zonepkg::Zones> object is invalid:\n"
                            "- `area` must have one entry per leaf")
    # a failure of the core checks is reported for the core class first
    lt = pa.table({"land": ["n"], "zone": ["z1"]})
    with pytest.raises(NestedScalesError, match=r"^<nestedscales::NestedScale>"):
        Zones(lt, ("land", "zone"), {"land": ("n",)})
    # scale_errors() lists both layers without raising
    bad = extend.scale_set_props(zones(), area=(1.0,), unit=3)
    assert extend.scale_errors(bad) == ["`area` must have one entry per leaf",
                                        "`unit` must be a string"]
    with pytest.raises(NestedScalesError, match="`unit` must be a string"):
        extend.scale_validate(bad)


def test_validators_of_parent_classes_run_first():
    class Sub(Zones):
        pass

    @extend.register_scale_validator(Sub)
    def _sub(x):
        return ["sub says no"]

    with pytest.raises(NestedScalesError) as e:
        Sub(pa.table({"land": ["n"], "zone": ["z1"]}), ("land", "zone"),
            {"land": ("n",), "zone": ("z1",)}, area=(1.0, 2.0))
    assert str(e.value).splitlines()[1:] == [
        "- `area` must have one entry per leaf", "- sub says no"]


def test_package_name_is_what_definitions_and_the_registry_use(tmp_path):
    assert extend.register_scale_class(Zones) == "zonepkg::Zones"
    assert "zonepkg::Zones" in ns.list_scale_classes()
    out = ns.write_scale(zones(), tmp_path / "z.json")
    assert json.loads(out.read_text(encoding="utf-8"))["class"] == "zonepkg::Zones"


def test_registration_refuses_what_is_not_a_subclass():
    with pytest.raises(NestedScalesError, match="inherits from NestedScale"):
        extend.set_scale_package(dict, "x")
    with pytest.raises(NestedScalesError, match="not NestedScale itself"):
        extend.register_scale_validator(ns.NestedScale, lambda x: [])
    with pytest.raises(NestedScalesError, match="non-empty string"):
        extend.set_scale_package(Zones, "")
    with pytest.raises(NestedScalesError, match="must be a NestedScale"):
        extend.scale_init(object(), frames=("a",))


def test_filter_goes_through_the_slice_hook():
    sub = ns.filter_scale(zones(), "land", "n")
    assert isinstance(sub, Zones) and sub.area == (10.0, 20.0)


# Engine pieces ----------------------------------------------------------------


def test_join_na_matches_missing_keys():
    left = pa.table({"k": ["a", None, "b"], "x": [1, 2, 3]})
    right = pa.table({"k": [None, "a"], "y": [10, 20]})
    got = extend.join_na(left, right, ["k"]).sort_by("x").to_pylist()
    assert got == [{"k": "a", "x": 1, "y": 20}, {"k": None, "x": 2, "y": 10},
                   {"k": "b", "x": 3, "y": None}]
    inner = extend.join_na(left, right, ["k"], join_type="inner")
    assert sorted(inner["x"].to_pylist()) == [1, 2]


def test_recast_complete_orders_and_fills():
    res = pa.table({"yr": [2, 1], "to": ["B", "A"], "v": [5.0, 7.0]})
    idc = pa.table({"yr": [2, 1]})
    got = extend.recast_complete(res, idc, ["A", "B", None], "to", ["yr"], ["v"])
    assert got.column_names == ["to", "yr", "v"]
    assert got.to_pylist() == [
        {"to": "A", "yr": 2, "v": None}, {"to": "B", "yr": 2, "v": 5.0},
        {"to": None, "yr": 2, "v": None}, {"to": "A", "yr": 1, "v": 7.0},
        {"to": "B", "yr": 1, "v": None}, {"to": None, "yr": 1, "v": None}]


@pytest.mark.parametrize("rule,na_rm,want", [
    ("sum", False, {"a": 3.0, "b": None}),
    ("sum", True, {"a": 3.0, "b": 4.0}),
    ("mean", True, {"a": 1.5, "b": 4.0}),
    ("weighted_mean", False, {"a": (1 * 1 + 2 * 3) / 4, "b": None}),
    ("weighted_mean", True, {"a": 1.75, "b": 4.0}),
    ("copy", True, {"a": 1.5, "b": 4.0}),
    ("sd", False, {"a": 0.5 ** 0.5, "b": None}),
])
def test_group_parts_and_result_aggregate_one_column(rule, na_rm, want):
    t = pa.table({"g": ["a", "a", "b", "b"],
                  "v": pa.array([1.0, 2.0, 4.0, None]),
                  "w": [1.0, 3.0, 1.0, 1.0]})
    cols, specs = extend.group_parts(rule, pc.cast(t["v"], pa.float64()), t["w"],
                                     na_rm)
    work = pa.table({"g": t["g"], **{"p_" + k: c for k, c in cols.items()}})
    g = work.group_by("g").aggregate([("p_" + c, fn, opt) for c, fn, opt in specs])
    parts = {"%s_%s" % (c, fn): g["p_%s_%s" % (c, fn)] for c, fn, _ in specs}
    out = dict(zip(g["g"].to_pylist(),
                   extend.group_result(rule, parts, na_rm).to_pylist(),
                   strict=True))
    assert out == pytest.approx(want)


def test_backend_scan_and_distinct_take_any_supported_table():
    pd = pytest.importorskip("pandas")
    df = pd.DataFrame({"k": ["b", "a", "b"], "y": [1, 1, 1], "v": [1.0, 2.0, 3.0]})
    t = extend.backend_scan(df, columns=["k", "v"])
    assert isinstance(t, pa.Table) and t.column_names == ["k", "v"]
    for data in (df, pa.Table.from_pandas(df), {"k": ["b", "a", "b"], "y": [1, 1, 1]}):
        d = extend.backend_distinct(data, ["k", "y"])
        assert isinstance(d, pa.Table)
        assert d.to_pylist() == [{"k": "b", "y": 1}, {"k": "a", "y": 1}]
    assert extend.backend_pull(table=df).num_rows == 3


def test_the_private_names_still_work():
    """The private spellings that packages built on the engine may still
    use resolve to the same behaviour as the public ones."""
    from nestedscales.backend import backend_distinct, backend_scan  # noqa: F401
    from nestedscales.recast import (  # noqa: F401
        _group_parts,
        _group_result,
        _join_na,
        _recast_complete,
    )

    class Old(ns.NestedScale):
        _r_package = "oldpkg"

        def __init__(self, leaftable, frames, members):
            for k, v in (("leaftable", leaftable), ("frames", frames),
                         ("members", members), ("leaf", frames[-1]), ("meta", {}),
                         ("attributes", None), ("aliases", None), ("labels", None)):
                object.__setattr__(self, k, v)
            self._construct()

        def _errors(self):
            return [*super()._errors(), "old says no"]

    with pytest.raises(NestedScalesError) as e:
        Old(pa.table({"a": ["x"]}), ("a",), {"a": ("x",)})
    assert str(e.value) == "<oldpkg::Old> object is invalid:\n- old says no"


def test_totals_are_formatted_as_r_prints_them():
    # format(c(1234567, 300), big.mark = ",", digits = 6) and neighbours
    assert extend.format_totals([1234567.0, 300.0]) == ["1,234,567", "      300"]
    assert extend.format_totals([1e6, 1.0]) == ["1e+06", "1e+00"]
    assert extend.format_totals([7654092021.0, 87344872.0]) == [
        "7,654,092,021", "   87,344,872"]
    assert extend.format_totals([10.0, 11.0]) == ["10", "11"]
    assert extend.format_totals([0.5, 12.25]) == [" 0.50", "12.25"]
    assert extend.format_totals([]) == []


def test_summary_prints_large_totals_as_r_does():
    import nestedscales as ns
    s = ns.scale_from_leaftable(
        {"top": ["T", "T"], "item": ["a", "b"],
         "pop": [7654092000.0, 21.0], "gdp": [87344800.0, 72.0]},
        frames=["top", "item"], weights=["pop", "gdp"], name="big")
    line = [z for z in str(ns.scale_summary(s)).splitlines()
            if "weight totals" in z][0]
    assert "pop = 7,654,092,021" in line
    assert "gdp =    87,344,872" in line
