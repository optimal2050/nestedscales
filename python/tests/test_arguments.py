"""Arguments of the wrong kind are reported by the engine, in its own error
class and in words that say what was wrong: non-iterables where codes or
names are expected, value columns that are not numbers, tables that cannot
be read, a `meta` that cannot be written. Where R accepts the argument
(a number for a member code), so does the binding."""
import decimal
import warnings

import numpy as np
import pyarrow as pa
import pytest

import nestedscales as ns
from nestedscales import NestedScalesError


@pytest.fixture
def s():
    return ns.scale_example()


def items(**cols):
    return pa.table({"item": ["U1", "U2", "U3", "U4", "U5", "U6"], **cols})


# Non-iterables (R's messages, see the R calls in each comment) ------------------


def test_filter_with_a_number_names_the_missing_code(s):
    # R: filter_scale(s, "sector", 1)
    with pytest.raises(NestedScalesError) as e:
        ns.filter_scale(s, "sector", 1)
    assert str(e.value) == "code(s) not found at frame `sector`: 1"


def test_frames_as_a_number(s):
    # R: scale_from_leaftable(data.frame(a = 1), 1)
    with pytest.raises(NestedScalesError) as e:
        ns.scale_from_leaftable({"a": ["x"]}, 1)
    assert str(e.value) == "`frames` must be a non-empty character vector"


def test_values_as_a_number(s):
    # R: recast_scale(d, s, "item", "sector", values = 1, rule = "sum")
    with pytest.raises(NestedScalesError) as e:
        ns.recast_scale(items(v=[1.0] * 6), s, "item", "sector", values=1,
                        rule="sum")
    assert str(e.value) == "value column(s) not in `x`: 1"


def test_members_must_be_a_mapping():
    with pytest.raises(NestedScalesError, match="`members` must map each frame"):
        ns.scale_from_leaftable({"a": ["x", "y"]}, "a", members=["x", "y"])


# Member codes are coerced as the leaftable's are --------------------------------


@pytest.fixture
def si():
    return ns.scale_from_leaftable({"g": [1, 1, 2], "i": [10, 11, 12]},
                                   ["g", "i"], name="si")


@pytest.mark.parametrize("member", [1, [1], 1.0, np.int64(1), "1", ("1",)])
def test_navigation_takes_numbers_for_codes(si, member):
    # R: scale_children(si, "g", 1) gives "10" "11"
    assert ns.scale_children(si, "g", member) == ["10", "11"]


def test_every_member_argument_takes_numbers(si):
    assert ns.scale_parents(si, "i", 12) == ["2"]
    assert ns.scale_descendants(si, "g", 2).to_pylist() == [
        {"frame": "i", "member": "12"}]
    assert ns.scale_ancestors(si, "i", [10, 12]).to_pylist() == [
        {"frame": "g", "member": "1"}, {"frame": "g", "member": "2"}]
    assert ns.scale_members(ns.filter_scale(si, "g", 1)) == ["10", "11"]
    assert ns.scale_members(si["g", 2]) == ["12"]
    assert ns.scale_label(si, [1, None], "g") == ["1", "g"]
    with pytest.raises(NestedScalesError) as e:
        ns.scale_children(si, "g", [1, 3])
    assert str(e.value) == "code(s) not found at frame `g`: 3"


# Value columns ------------------------------------------------------------------


@pytest.mark.parametrize("call", [
    lambda d, s: ns.recast_scale(d, s, "item", "sector", values="txt", rule="sum"),
    lambda d, s: ns.recast_scale(d, s, "item", "sector", values=["v", "txt"],
                                 rule="sum"),
    lambda d, s: ns.recast_from_leaves(d, s, "sector", values="txt", rule="sum"),
    lambda d, s: ns.recast_to_leaves(d, s, source="item", values="txt",
                                     rule="mean"),
    lambda d, s: ns.recast_crosswalk(d, ns.scale_map(s, "item", "sector"), "item",
                                     "sector", values="txt", rule="sum"),
    lambda d, s: ns.as_scale_array(d, s, value="txt"),
])
def test_a_string_value_column_is_refused_not_parsed(s, call):
    d = items(v=[1.0, 2.0, 3.0, 4.0, 5.0, 6.0], txt=["1", "2", "3", "4", "5", "6"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(NestedScalesError) as e:
            call(d, s)
    assert str(e.value) == "value column(s) must be numeric: txt (string)"


def test_convert_refuses_a_string_value_column(s):
    sa = ns.attach_attributes_scale(s, {
        "frame": ["sector"], "member": ["P"], "attribute": ["lhv"],
        "kind": ["property"], "value": [2.0], "unit_of_measure": ["GJ/t"],
        "source": ["x"]})
    d = pa.table({"sector": ["P"], "txt": ["3"]})
    with pytest.raises(NestedScalesError, match="must be numeric: txt"):
        ns.convert_scale(d, sa, "lhv", "t", "GJ", values="txt")
    with pytest.raises(NestedScalesError) as e:
        ns.convert_scale(d, sa, "lhv", "t", "GJ")
    assert str(e.value) == ("no numeric value columns found in `data`; "
                            "specify `values=`")


def test_decimal_and_boolean_columns_are_numbers(s):
    dec = [decimal.Decimal(z) for z in ("1.5", "2.5", "3", "4", "5", "6")]
    d = items(v=pa.array(dec))
    # a decimal column is found without naming it; a boolean one when named
    got = ns.recast_scale(d, s, "item", "sector", rule="sum", diagnostics="off")
    assert got.to_pylist() == [{"sector": "P", "v": 11.0}, {"sector": "S", "v": 11.0}]
    flags = items(flag=[True, False, True, True, False, False])
    got = ns.recast_scale(flags, s, "item", "sector", values="flag", rule="sum",
                          diagnostics="off")
    assert got["flag"].to_pylist() == [3.0, 0.0]
    assert ns.as_scale_array(d, s, value="v")[:2].tolist() == [1.5, 2.5]
    w = ns.scale_from_leaftable(
        pa.table({"a": ["x", "y"], "w": pa.array(dec[:2])}), "a", name="dec")
    assert ns.scale_weights(w) == ["w"]
    assert w.leaftable.schema.field("w").type == pa.float64()
    assert ns.scale_share(w, "a")["share"].to_pylist() == [0.375, 0.625]


# Tables that cannot be read -----------------------------------------------------


@pytest.mark.parametrize("leaftable,match", [
    ({"a": ["x", "y"], "b": [1]}, "`leaftable` cannot be read as a table: .*length"),
    ({"a": ["x", "y"], "b": 1}, "`leaftable` cannot be read as a table"),
    ({"a": ["x", 1]}, "`leaftable` cannot be read as a table"),
    ({"a": [["x"], ["y"]]}, "frame column `a` of `leaftable` is of type list"),
    ([1, 2], "`leaftable` must be a table"),
    (3, "`leaftable` must be a table"),
])
def test_unreadable_leaftables(leaftable, match):
    with pytest.raises(NestedScalesError, match=match):
        ns.scale_from_leaftable(leaftable, "a")


def test_a_list_leaf_column_is_refused():
    lt = {"a": ["x", "y"], "id": [["p"], ["q"]]}
    with pytest.raises(NestedScalesError, match="leaf column `id` .* type list"):
        ns.scale_from_leaftable(lt, "a", leaf="id")


def test_ragged_data_is_reported_for_its_argument(s):
    with pytest.raises(NestedScalesError, match="^`data` cannot be read as a table"):
        ns.recast_scale({"item": ["U1", "U2"], "v": [1.0]}, s, "item", "sector",
                        rule="sum")


# pandas -------------------------------------------------------------------------


def test_a_named_pandas_index_is_read_as_a_column(s):
    pd = pytest.importorskip("pandas")
    df = pd.DataFrame({"item": ["U1", "U2", "U3", "U4", "U5", "U6"],
                       "v": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]})
    want = ns.recast_scale(df, s, "item", "sector", rule="sum", diagnostics="off")
    got = ns.recast_scale(df.set_index("item"), s, "item", "sector", rule="sum",
                          diagnostics="off")
    assert got.equals(want) and got["v"].tolist() == [10.0, 11.0]
    # a scale from a frame whose codes are the index
    lt = pd.DataFrame({"grp": ["a", "a", "b"], "w": [1.0, 2.0, 3.0]},
                      index=pd.Index(["x", "y", "z"], name="id"))
    sc = ns.scale_from_leaftable(lt, ["grp", "id"], name="idx")
    assert ns.scale_members(sc) == ["x", "y", "z"]
    # two index levels
    multi = df.assign(yr=[1] * 6).set_index(["yr", "item"])
    got = ns.recast_scale(multi, s, "item", "sector", values="v", rule="sum",
                          diagnostics="off")
    assert list(got.columns) == ["sector", "yr", "v"]


def test_an_unnamed_pandas_index_is_not_data(s):
    pd = pytest.importorskip("pandas")
    df = pd.DataFrame({"v": [1.0, 2.0]}, index=["U1", "U2"])
    with pytest.raises(NestedScalesError) as e:
        ns.recast_scale(df, s, "item", "sector", rule="sum")
    assert str(e.value) == "the data has no column named `item`; pass `key=`"
    clash = pd.DataFrame({"item": ["U1"], "v": [1.0]},
                         index=pd.Index(["a"], name="item"))
    with pytest.raises(NestedScalesError, match="both an index level and a column"):
        ns.backend_pull(clash)
    with pytest.raises(NestedScalesError, match="a pandas Series is not one"):
        ns.backend_pull(pd.Series([1, 2]))


# meta ---------------------------------------------------------------------------


def test_zero_parent_total_is_a_validation_message():
    lt = {"era": ["E1", "E1"], "period": ["p1", "p2"], "span": [1.0, 3.0]}
    with pytest.raises(NestedScalesError) as e:
        ns.scale_from_leaftable(lt, ["era", "period"], coverage={"span": 0.4},
                                parent_totals={"span": 0})
    assert str(e.value) == (
        "<nestedscales::NestedScale> object is invalid:\n"
        '- `meta$parent_totals["span"]` (0) must be a positive number: the '
        "weight total of the parent scale")
    with pytest.raises(NestedScalesError, match="must be a named numeric"):
        ns.scale_from_leaftable(lt, ["era", "period"], coverage={"span": 0.4},
                                parent_totals=[10])


@pytest.mark.parametrize("ext", ["json", "yaml", "scale"])
def test_infinite_meta_is_refused_before_any_file(tmp_path, ext):
    x = ns.scale_from_leaftable({"item": ["a", "b"]}, "item", name="x",
                                limits={"hi": float("inf")})
    out = tmp_path / ("inf." + ext)
    with pytest.raises(NestedScalesError) as e:
        ns.write_scale(x, out)
    assert str(e.value) == ('the `meta` of "x" holds a value that cannot be '
                            "written (infinite): limits$hi")
    assert not out.is_file() and not (out / "scale.json").exists()


def test_infinite_inline_column_is_refused(tmp_path):
    x = ns.scale_from_leaftable({"item": ["a", "b"], "z": [1.0, float("-inf")]},
                                "item", name="x", weights=[])
    with pytest.raises(NestedScalesError, match="column `z` holds an infinite"):
        ns.write_scale(x, tmp_path / "x.json")
    # the Arrow file of a bundle holds it
    back = ns.read_scale(ns.write_scale(x, tmp_path / "x.scale", tables="arrow"))
    assert back.leaftable["z"].to_pylist() == [1.0, float("-inf")]


def test_numpy_numbers_in_meta_are_written(tmp_path):
    m = ns.scale_from_leaftable(
        {"item": ["a", "b"]}, "item", name="m", n=np.int64(3), f=np.float32(1.5),
        flag=np.bool_(True), arr=np.array([1, 2]), cov={"a": np.float64(0.25)},
        nan=np.float64("nan"))
    back = ns.read_scale(ns.write_scale(m, tmp_path / "m.json")).meta
    assert back["n"] == 3 and type(back["n"]) is int
    assert back["f"] == 1.5 and back["flag"] is True and back["arr"] == [1, 2]
    assert back["cov"] == {"a": 0.25} and back["nan"] is None
    assert ns.read_scale(ns.write_scale(m, tmp_path / "m.yaml")).meta["n"] == 3


def test_a_list_of_one_scalar_reads_back_as_the_scalar(tmp_path):
    """As in R, where a vector of length one and a scalar are one thing: the
    header holds the scalar."""
    m = ns.scale_from_leaftable({"item": ["a", "b"]}, "item", name="m",
                                tags=["one"], pair=["one", "two"])
    back = ns.read_scale(ns.write_scale(m, tmp_path / "m.json")).meta
    assert back["tags"] == "one" and back["pair"] == ["one", "two"]


# Choice arguments ---------------------------------------------------------------


def test_choices_are_matched_alike_everywhere(s, tmp_path):
    """An exact value or a unique prefix, as R's `match.arg()`; anything else
    is one message that names the argument and lists the choices."""
    f = ns.write_scale(s, tmp_path / "s.json")
    with pytest.raises(NestedScalesError) as e:
        ns.read_scale(f, cls="zz")
    assert str(e.value) == "`cls` should be one of: stored, core"
    assert type(ns.read_scale(f, cls="co")) is ns.NestedScale
    for kwargs, msg in [
            ({"tables": "zz"}, "`tables` should be one of: auto, inline, arrow, csv"),
            ({"format": "zz"}, "`format` should be one of: json, yaml")]:
        with pytest.raises(NestedScalesError) as e:
            ns.write_scale(s, tmp_path / "q", **kwargs)
        assert str(e.value) == msg
    assert (ns.write_scale(s, tmp_path / "b", tables="inl", format="y")
            / "scale.yaml").is_file()
    d = items(v=[1.0] * 6)
    with pytest.raises(NestedScalesError) as e:
        ns.convert_scale(d, s, "lhv", "t", "GJ", na_action="zz")
    assert str(e.value) == "`na_action` should be one of: error, keep"
    for fn, kwargs, msg in [
            (ns.recast_scale, {"na_action": "zz"},
             "`na_action` should be one of: drop, error, keep"),
            (ns.recast_scale, {"diagnostics": 1},
             "`diagnostics` should be one of: auto, on, off"),
            (ns.recast_scale, {"missing_sources": "x"},
             "`missing_sources` should be one of: na, ignore")]:
        with pytest.raises(NestedScalesError) as e:
            fn(d, s, "item", "sector", rule="sum", **kwargs)
        assert str(e.value) == msg
    got = ns.recast_scale(d, s, "item", "sector", rule="su", na_action="k",
                          diagnostics="of", missing_sources="i")
    assert got["sector"].to_pylist() == ["P", "S", None]
    with pytest.raises(NestedScalesError, match="pass cls = \"core\""):
        hdr = f.read_text(encoding="utf-8").replace(
            "nestedscales::NestedScale", "nopkg::Nope")
        (tmp_path / "n.json").write_text(hdr, encoding="utf-8")
        ns.read_scale(tmp_path / "n.json")
