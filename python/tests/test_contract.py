"""Points of the public contract that are not replayed from R's goldens: the
row order of the data verbs, the listing functions that return tables,
products, the immutability of a scale, equality, and the warning for a
subclass payload that nothing cut."""
import copy
import json
import pickle
import warnings
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pytest

import nestedscales as ns
from nestedscales import NestedScalesError, NestedScalesWarning


@pytest.fixture
def s():
    return ns.scale_example()


# Row order ---------------------------------------------------------------------
# The expected rows are R's, from the same calls on the same data.


def panel():
    return pa.table({"item": ["U6", "U1", "U3", "U6", "U1", "U3"],
                     "yr": ["b", "b", "b", "a", "a", "a"],
                     "v": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]})


def test_recast_to_leaves_keeps_data_order_then_leaftable_order(s):
    # R: recast_to_leaves(data.frame(sector = c("S", "P", "S"),
    #      yr = c("b", "b", "a"), v = c(10, 20, 30)), s, values = "v",
    #      rule = "sum")
    d = pa.table({"sector": ["S", "P", "S"], "yr": ["b", "b", "a"],
                  "v": [10.0, 20.0, 30.0]})
    got = ns.recast_to_leaves(d, s, values="v", rule="sum")
    assert got.column_names == ["item", "yr", "v", "weight"]
    assert got["item"].to_pylist() == ["U5", "U6", "U1", "U2", "U3", "U4", "U5", "U6"]
    assert got["yr"].to_pylist() == ["b", "b", "b", "b", "b", "b", "a", "a"]
    assert got["v"].to_pylist() == pytest.approx(
        [4.545455, 5.454545, 2.0, 4.0, 6.0, 8.0, 13.636364, 16.363636], abs=1e-6)
    assert got["weight"].to_pylist() == [500, 600, 100, 200, 300, 400, 500, 600]


def test_recast_to_leaves_order_holds_on_a_long_table(s):
    """Enough rows for the hash join to return them out of order."""
    n = 5000
    codes = ["S", "P"] * n
    d = pa.table({"sector": codes, "row": list(range(2 * n)),
                  "v": [1.0] * (2 * n)})
    got = ns.recast_to_leaves(d, s, values="v", rule="sum", attach_weight=False)
    leaves = {"S": ["U5", "U6"], "P": ["U1", "U2", "U3", "U4"]}
    assert got["row"].to_pylist() == [i for i, c in enumerate(codes)
                                      for _ in leaves[c]]
    assert got["item"].to_pylist() == [u for c in codes for u in leaves[c]]
    # the same through every backend
    pytest.importorskip("pandas")
    assert ns.recast_to_leaves(d.to_pandas(), s, values="v", rule="sum",
                               attach_weight=False)["row"].tolist() == \
        got["row"].to_pylist()


def test_recast_to_leaves_keyed_by_the_leaf_column_keeps_data_order(s):
    d = pa.table({"item": ["U6", "U1", "U3"], "v": [1.0, 2.0, 3.0]})
    got = ns.recast_to_leaves(d, s, source="item", rule="sum", attach_weight=False)
    assert got.to_pylist() == d.to_pylist()


def test_completed_results_are_in_first_appearance_then_member_order(s):
    d = panel()
    want = [("P", "b"), ("S", "b"), ("P", "a"), ("S", "a")]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NestedScalesWarning)
        a = ns.recast_scale(d, s, "item", "sector", values="v", rule="sum",
                            missing_sources="ignore")
        b = ns.recast_from_leaves(d, s, "sector", values="v", rule="sum")
        sh = ns.recast_scale(d, s, "item", "sector", values="v", rule="share")
    for got in (a, b):
        assert list(zip(got["sector"].to_pylist(), got["yr"].to_pylist(),
                        strict=True)) == want
        assert got["v"].to_pylist() == [5.0, 1.0, 11.0, 4.0]
    members = ns.scale_members(s, "item")
    assert sh["item"].to_pylist() == members * 2
    assert sh["yr"].to_pylist() == ["b"] * 7 + ["a"] * 7


def test_crosswalk_without_targets_is_sorted_by_identifier_then_target(s):
    # R: recast_crosswalk(d, m, "item", "sector", values = "v", rule = "sum",
    #      ids = "yr", missing_sources = "ignore") gives P/a, S/a, P/b, S/b
    d, m = panel(), ns.scale_map(s, "item", "sector")
    got = ns.recast_crosswalk(d, m, "item", "sector", values="v", rule="sum",
                              ids="yr", missing_sources="ignore")
    assert got.to_pylist() == [
        {"sector": "P", "yr": "a", "v": 11.0}, {"sector": "S", "yr": "a", "v": 4.0},
        {"sector": "P", "yr": "b", "v": 5.0}, {"sector": "S", "yr": "b", "v": 1.0}]
    # with `targets`: the data's group order, the given code order
    got = ns.recast_crosswalk(d, m, "item", "sector", values="v", rule="sum",
                              ids="yr", missing_sources="ignore",
                              targets=["S", "P"])
    assert got.to_pylist() == [
        {"sector": "S", "yr": "b", "v": 1.0}, {"sector": "P", "yr": "b", "v": 5.0},
        {"sector": "S", "yr": "a", "v": 4.0}, {"sector": "P", "yr": "a", "v": 11.0}]


def test_join_keeps_the_rows_of_the_data(s):
    got = ns.join_scale(panel(), s, frame="item", attach="sector")
    assert got["item"].to_pylist() == panel()["item"].to_pylist()
    assert got["example.sector"].to_pylist() == ["S", "P", "P", "S", "P", "P"]


# Listings are tables ----------------------------------------------------------


def test_catalogue_and_directories_are_tables(tmp_path):
    ns.clear_scale_dirs()
    try:
        dirs = ns.list_scale_dirs()
        assert isinstance(dirs, pa.Table) and dirs.num_rows == 0
        assert dirs.column_names == ["package", "path"]
        cat = ns.scale_catalog()
        assert isinstance(cat, pa.Table) and cat.num_rows == 0
        assert cat.column_names == ["id", "name", "kind", "leaf", "frames",
                                    "n_leaves", "package", "path"]
        assert cat.schema.field("n_leaves").type == pa.int32()

        ns.write_scale(ns.scale_example(), tmp_path / "example.json")
        ns.write_scale(ns.scale_example2(), tmp_path / "two.scale", tables="csv")
        ns.write_scale(ns.scale_from_leaftable({"item": ["a"]}, "item", name="one"),
                       tmp_path / "one.yaml")
        assert ns.register_scale_dir(tmp_path, package="pkg") == "pkg"
        other = tmp_path / "other"
        other.mkdir()
        ns.register_scale_dir(other)
        dirs = ns.list_scale_dirs().to_pylist()
        assert [d["package"] for d in dirs] == [None, "pkg"]
        cat = ns.scale_catalog().to_pylist()
        assert [(r["id"], r["name"], r["kind"], r["leaf"], r["frames"],
                 r["n_leaves"], r["package"]) for r in cat] == [
            ("example", "example", "NestedScale", "item",
             "sector/class/group/item", 7, "pkg"),
            ("one", "one", "NestedScale", "item", "item", 1, "pkg"),
            ("two", "example2", "NestedScale", "period", "era/period", 4, "pkg")]
        assert ns.read_scale("two", package="pkg") == ns.scale_example2()
        with pytest.raises(NestedScalesError, match=r"catalogue \(ids: example"):
            ns.read_scale("nope")
        with pytest.raises(NestedScalesError, match="`package` must be a single"):
            ns.register_scale_dir(tmp_path, package=3)
    finally:
        ns.clear_scale_dirs()


# Products ---------------------------------------------------------------------


def product():
    return ns.scale_product(a=ns.scale_example(), b=ns.scale_example2())


def test_product_messages():
    # R: scale_product(scale_example(), scale_example2())
    with pytest.raises(NestedScalesError) as e:
        ns.scale_product(ns.scale_example(), ns.scale_example2())
    assert str(e.value) == ("every axis must be named, e.g. "
                            "scale_product(time = cal, space = gs)")
    with pytest.raises(NestedScalesError) as e:
        ns.scale_product()
    assert str(e.value) == ("pass the axes as named arguments, e.g. "
                            "scale_product(time = cal)")
    # the reserved names are arguments, so they cannot be axes
    assert ns.RESERVED_AXES == ("name", "desc", "keys", "joint_weights")
    with pytest.raises(NestedScalesError, match="cannot be axis names"):
        ns.scale_product(name=ns.scale_example(), b=ns.scale_example2())
    with pytest.raises(NestedScalesError, match="`keys` must be a named character"):
        ns.scale_product(a=ns.scale_example(), b=ns.scale_example2(), keys=["x"])
    # a scale function given a product does not point at a missing function
    with pytest.raises(NestedScalesError) as e:
        ns.scale_frames(product())
    assert "scale_axes()" in str(e.value) and "product_leaves" not in str(e.value)
    assert str(e.value).startswith("`x` is a ScaleProduct, not a single")


def test_product_equality_covers_every_field():
    p, q = product(), product()
    assert p == q
    object.__setattr__(q, "joint_weights", pa.table({"w": [1.0]}))
    assert p != q
    object.__setattr__(p, "joint_weights", pa.table({"w": [1.0]}))
    assert p == q
    assert p != ns.scale_product(a=ns.scale_example(), b=ns.scale_example2(),
                                 name="other")
    assert product() != ns.scale_product(b=ns.scale_example2(),
                                         a=ns.scale_example(), keys={"a": "k"})


def test_summary_objects_compare_by_content(s):
    assert ns.scale_summary(s) == ns.scale_summary(ns.scale_example())
    assert ns.scale_summary(s) != ns.scale_summary(ns.scale_example2())
    assert ns.scale_summary(product()) == ns.scale_summary(product())
    with pytest.raises(NestedScalesError, match="must be a NestedScale"):
        ns.scale_summary(3)


# Immutability -----------------------------------------------------------------


def test_meta_and_members_cannot_be_changed_in_place(s):
    before = ns.scale_id(s)
    for change in (lambda: s.meta.__setitem__("name", "x"),
                   lambda: s.meta.update(name="x"),
                   lambda: s.meta.pop("name"),
                   lambda: s.meta.setdefault("k", 1),
                   lambda: s.meta.clear(),
                   lambda: s.members.__setitem__("sector", ("Q",)),
                   lambda: s.members.__delitem__("sector")):
        with pytest.raises(TypeError, match="read-only"):
            change()
    with pytest.raises(TypeError, match="read-only"):
        s.meta |= {"name": "x"}
    with pytest.raises(AttributeError):
        s.meta = {}
    assert ns.scale_id(s) == before == "example@c24a3e23"
    assert isinstance(s.members["sector"], tuple) and isinstance(s.frames, tuple)


def test_meta_still_reads_copies_and_serialises_as_a_dict(s):
    assert isinstance(s.meta, dict) and s.meta == dict(s.meta)
    for plain in (dict(s.meta), {**s.meta}, s.meta.copy(), s.meta | {"k": 1}):
        assert type(plain) is dict
        plain["name"] = "changed"  # a copy is the caller's to change
    assert s.meta["name"] == "example"
    assert json.loads(json.dumps(s.meta))["name"] == "example"
    assert json.loads(json.dumps(s.members))["sector"] == ["P", "S"]
    for clone in (copy.copy(s), copy.deepcopy(s), pickle.loads(pickle.dumps(s))):
        assert clone == s
        with pytest.raises(TypeError):
            clone.meta["name"] = "x"
    # the dict the caller passed in is not the one the scale holds
    meta = {"name": "mine"}
    t = ns.NestedScale(leaftable=s.leaftable, frames=s.frames, members=s.members,
                       leaf=s.leaf, meta=meta)
    meta["name"] = "changed"
    assert t.meta["name"] == "mine"


def test_a_changed_copy_leaves_the_original(s):
    t = ns.scale_set_props(s, check=True, meta={**s.meta, "name": "renamed"})
    assert ns.scale_id(t) == "renamed@c24a3e23" and s.meta["name"] == "example"
    with pytest.raises(TypeError):
        t.meta["name"] = "x"
    # validating a finished scale changes nothing
    assert ns.scale_validate(s) is s and s == ns.scale_example()


# Equality of subclasses -------------------------------------------------------


@dataclass(init=False, frozen=True, eq=False, repr=False)
class Tagged(ns.NestedScale):
    tag: str = ""
    data: Any = None

    def __init__(self, base, tag="", data=None, extra=None):
        from nestedscales import extend

        extend.scale_init(self, leaftable=base.leaftable, frames=base.frames,
                          members=base.members, leaf=base.leaf, meta=base.meta,
                          tag=tag, data=data)
        if extra is not None:
            extend.scale_init(self, extra=extra)
        extend.scale_construct(self)


def test_equality_compares_the_fields_a_subclass_adds(s):
    assert Tagged(s, "a") == Tagged(s, "a")
    assert Tagged(s, "a") != Tagged(s, "b")
    assert Tagged(s, "a") != s and s != Tagged(s, "a")
    # tables and arrays are compared by content
    np = pytest.importorskip("numpy")
    t1, t2 = pa.table({"x": [1, 2]}), pa.table({"x": [1, 2]})
    assert Tagged(s, data=t1) == Tagged(s, data=t2)
    assert Tagged(s, data=t1) != Tagged(s, data=pa.table({"x": [1, 3]}))
    assert Tagged(s, data=np.array([1.0, 2.0])) == Tagged(s, data=np.array([1.0, 2.0]))
    assert Tagged(s, data=np.array([1.0, 2.0])) != Tagged(s, data=np.array([1.0, 9.0]))
    assert Tagged(s, data=np.array([1.0])) != Tagged(s, data=np.array([1.0, 1.0]))
    assert Tagged(s, data=None) != Tagged(s, data=t1)
    # an attribute that is not a declared field counts as well
    assert Tagged(s, extra=1) == Tagged(s, extra=1)
    assert Tagged(s, extra=1) != Tagged(s, extra=2)
    assert Tagged(s, extra=1) != Tagged(s)


# A per-leaf payload with no hook ----------------------------------------------


def test_filter_warns_when_nothing_cut_a_per_leaf_field(s):
    x = Tagged(s, tag="t", data=tuple(range(7)))
    with pytest.warns(NestedScalesWarning) as rec:
        sub = ns.filter_scale(x, "sector", "P")
    assert len(rec) == 1
    assert str(rec[0].message) == (
        "filter_scale() changed the leaves of a <test_contract::Tagged> (7 to 4), "
        "and the class has no scale_payload_slice() method: the field(s) data "
        "still hold one entry per former leaf. Register a method that cuts them "
        "to the new leaftable.")
    assert len(sub.data) == 7  # left as it was, which is what the warning says
    with pytest.warns(NestedScalesWarning, match="no scale_payload_collapse"):
        ns.prune_scale(x, "sector")


def test_no_warning_without_a_per_leaf_field_or_with_a_hook(s):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        # no field of one entry per leaf
        ns.filter_scale(Tagged(s, tag="abcdefg"), "sector", "P")
        ns.filter_scale(Tagged(s, data={"a": 1}), "sector", "P")
        ns.prune_scale(Tagged(s, data=(1, 2)), "sector")
        # a filter that keeps every leaf cuts nothing
        ns.filter_scale(Tagged(s, data=tuple(range(7))), "item",
                        ns.scale_members(s))

        @dataclass(init=False, frozen=True, eq=False, repr=False)
        class Cut(Tagged):
            pass

        @ns.scale_payload_slice.register(Cut)
        def _slice(x, i):
            return ns.scale_set_props(x, data=tuple(x.data[k] for k in i))

        @ns.scale_payload_collapse.register(Cut)
        def _collapse(x, map):
            return ns.scale_set_props(x, data=None)

        sub = ns.filter_scale(Cut(s, data=tuple(range(7))), "sector", "S")
        assert sub.data == (4, 5)
        assert ns.prune_scale(Cut(s, data=tuple(range(7))), "sector").data is None
