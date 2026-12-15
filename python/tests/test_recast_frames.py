"""`recast_frames()`: several frames in one table (the values themselves are
replayed from specs/goldens/recast.json)."""
import pyarrow as pa
import pytest

import nestedscales as ns

ITEMS = ["U1", "U2", "U3", "U4", "U5", "U6"]


def items():
    return pa.table({"item": ITEMS, "v": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]})


def test_blocks_are_the_recast_scale_results():
    s = ns.scale_example()
    out = ns.recast_frames(items(), s, rule="sum")
    assert out.column_names == ["frame", "member", "v"]
    assert list(dict.fromkeys(out["frame"].to_pylist())) == list(s.frames)
    for f in ("sector", "class", "group"):
        ref = ns.recast_scale(items(), s, source="item", target=f, rule="sum")
        got = out.filter(pa.compute.equal(out["frame"], f))
        assert got["member"].to_pylist() == ref[f].to_pylist()
        assert got["v"].to_pylist() == ref["v"].to_pylist()


def test_source_rows_and_frame_order():
    s = ns.scale_example()
    d = pa.table({"item": [*ITEMS, "ZZ"], "v": [1.0, 2, 3, 4, 5, 6, 99]})
    with pytest.warns(Warning):
        out = ns.recast_frames(d, s, frames=["item", "sector"], rule="sum")
    rows = out.to_pylist()
    assert [r["member"] for r in rows if r["frame"] == "item"] == ITEMS
    assert [r["v"] for r in rows if r["frame"] == "item"] == [1, 2, 3, 4, 5, 6]
    assert rows[0]["frame"] == "item" and rows[-1]["frame"] == "sector"


def test_returns_the_input_type():
    s = ns.scale_example()
    pd = pytest.importorskip("pandas")
    got = ns.recast_frames(items().to_pandas(), s, frames=["sector", "item"],
                           rule="sum")
    assert isinstance(got, pd.DataFrame)
    assert list(got.columns) == ["frame", "member", "v"]
    pl = pytest.importorskip("polars")
    got = ns.recast_frames(pl.from_arrow(items()), s, frames=["sector", "item"],
                           rule="sum")
    assert isinstance(got, pl.DataFrame)
    lazy = ns.recast_frames(pl.from_arrow(items()).lazy(), s,
                            frames=["sector", "item"], rule="sum")
    assert isinstance(lazy, pl.LazyFrame)
    assert lazy.collect().height == 8


@pytest.mark.parametrize("kw, text", [
    ({"frames": ["sector", "sector"]}, "more than once"),
    ({"rule": "share"}, "source"),
    ({"target": "sector"}, "not an argument"),
])
def test_refusals(kw, text):
    args = {"rule": "sum", **kw}
    with pytest.raises(ns.NestedScalesError, match=text):
        ns.recast_frames(items(), ns.scale_example(), **args)


@pytest.mark.parametrize("col", ["frame", "member"])
def test_reserved_columns(col):
    d = items().append_column(col, pa.array(["a"] * 6))
    with pytest.raises(ns.NestedScalesError, match="already has a column"):
        ns.recast_frames(d, ns.scale_example(), rule="sum", values="v")
