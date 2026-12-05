"""Replay specs/goldens/summary.json: the summary of scales that carry
attribute, alias and label tables (the printed lines and the tables of row
counts), and the one-line format, the printed form, the summary and the size
of products, as R gives them."""
import pytest
from conftest import build_scale, load_golden, norm, printed
from test_goldens_attributes import run_steps

import nestedscales as ns

CASES = load_golden("summary.json")
SCALES, PRODUCTS = CASES["scales"], CASES["products"]


def label(c):
    return c["scale"]["name"] + "".join(" > " + st["fn"] for st in c["steps"])


@pytest.mark.parametrize("c", SCALES, ids=[label(c) for c in SCALES])
def test_scale_summary_lists_the_member_tables(c):
    sm = ns.scale_summary(run_steps(build_scale(c["scale"]), c["steps"]))
    assert printed(sm) == printed(c["print"])
    # R counts with table(), which sorts in the session locale; the codes
    # here sort alike by code point, so the rows are compared in order
    assert sm.attributes.to_pylist() == c["attributes"]
    assert sm.aliases.to_pylist() == c["aliases"]
    assert sm.labels.to_pylist() == c["labels"]
    assert sm.attributes.column_names == ["attribute", "frame", "source", "n"]
    assert sm.aliases.column_names == ["source", "n"]
    assert sm.labels.column_names == ["frame", "variant", "n"]


def build_product(c):
    axes = {}
    for a, spec in c["axes"].items():
        s = build_scale(spec)
        f = (c["filter"] or {}).get(a)
        axes[a] = s if f is None else ns.filter_scale(s, f["frame"], f["member"])
    return ns.scale_product(name=c["name"], desc=c["desc"], keys=c["keys"], **axes)


@pytest.mark.parametrize("c", PRODUCTS, ids=[c["format"] for c in PRODUCTS])
def test_product_prints_and_summarises_as_in_r(c):
    p = build_product(c)
    assert repr(p) == c["format"]
    assert printed(p) == printed(c["print"])
    assert ns.product_keys(p) == c["product_keys"]

    size = ns.product_size(p)
    assert size == c["size"]
    assert type(size["total"]) is int
    assert all(type(n) is int for n in size["axes"].values())

    sm = ns.scale_summary(p)
    assert isinstance(sm, ns.ProductSummary)
    assert printed(sm) == printed(c["summary"])
    assert sm.axes.column_names == ["axis", "scale", "frames", "leaves", "key",
                                    "coverage"]
    assert norm(sm.axes.to_pylist()) == norm(c["summary_axes"])
    assert sm.total == c["total"] and type(sm.total) is int
    assert norm(sm.coverage) == norm(c["coverage"])
    assert norm(sm.joint_coverage) == norm(c["joint_coverage"])
    assert sm.joint_weights is c["joint_weights"]
    assert sm.name == c["name"] and sm.desc == c["desc"]
