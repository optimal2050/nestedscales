"""Replay specs/goldens/definition.json: read every definition R wrote (single
JSON and YAML files, arrow and csv bundles; schema version 2), compare the
scale and its identity, write it again and compare the header with R's. A
YAML header is compared by what it reads back as: the two YAML writers spell
a missing value, a one-element sequence and a quoted string differently.

specs/goldens/definitions_v1/ holds definitions of schema version 1;
definition_v1.json says what each reads back as."""
import json

import pytest
import yaml
from conftest import GOLDENS, load_golden, norm, rows

import nestedscales as ns

CASES = load_golden("definition.json")
CASES_V1 = load_golden("definition_v1.json")
DEFS = GOLDENS / "definitions"
DEFS_V1 = GOLDENS / "definitions_v1"


def describe(s):
    m = s.meta
    tokens = m.get("tokens")
    res = m.get("residuals")
    return {
        "frames": list(s.frames), "leaf": s.leaf,
        "members": {k: list(v) for k, v in s.members.items()},
        "weights": list(m.get("weights") or ()),
        "default_weight": m.get("default_weight"),
        "default_label": m.get("default_label"),
        "name": m.get("name"), "desc": m.get("desc"),
        "tokens": None if tokens is None else dict(tokens),
        "parent_name": m.get("parent_name"),
        "coverage": m.get("coverage"), "parent_totals": m.get("parent_totals"),
        # R unboxes a single code
        "residuals": None if res is None else {
            k: (v[0] if len(v) == 1 else list(v)) for k, v in res.items()},
        "refs": {k: v for k, v in m.items()
                 if isinstance(v, dict) and list(v) == ["_scale"]},
        "id": ns.scale_id(s),
    }


def is_yaml(path):
    return path.suffix in (".yaml", ".yml")


def header_of(path):
    if path.is_dir():
        path = path / "scale.json"
    text = path.read_text(encoding="utf-8")
    hdr = yaml.safe_load(text) if is_yaml(path) else json.loads(text)
    hdr.pop("nestedscales", None)  # the writing binding's version
    return hdr


def same_rows(got, want):
    assert sorted(rows(got), key=repr) == sorted(rows(want), key=repr)


def check(s, value):
    want = dict(value)
    lt, at, al, lb = (want.pop(k) for k in ("leaftable", "attributes", "aliases",
                                            "labels"))
    want.setdefault("default_label", None)
    if isinstance(want.get("residuals"), dict):
        want["residuals"] = {k: (v[0] if isinstance(v, list) and len(v) == 1 else v)
                             for k, v in want["residuals"].items()}
    if want.get("refs") in ([], None):
        want["refs"] = {}
    assert norm(describe(s)) == norm(want)
    assert rows(s.leaftable) == rows(lt)
    same_rows(s.attributes, at)
    same_rows(s.aliases, al)
    same_rows(s.labels, lb)
    return lt


@pytest.mark.parametrize("c", CASES, ids=[c["file"] for c in CASES])
def test_definition_golden(c, tmp_path):
    src = DEFS / c["file"]
    assert header_of(src)["schema_version"] == 2
    s = ns.read_scale(src)
    lt = check(s, c["value"])

    out = ns.write_scale(s, tmp_path / c["file"], tables=c["tables"])
    if not is_yaml(src):
        assert norm(header_of(out)) == norm(header_of(src))
    back = ns.read_scale(out)
    same_rows(back.leaftable, lt)
    assert ns.scale_id(back) == c["value"]["id"]
    if is_yaml(src):
        assert back == s
        assert back.leaftable.schema == s.leaftable.schema


def test_yaml_goldens_hold_what_the_reader_must_handle():
    """The R-written YAML definitions carry the spellings a YAML reader does
    not get from a JSON header: R's missing values, sequences of one element
    written as scalars, and codes another reader takes for numbers."""
    text = {f: (DEFS / f).read_text(encoding="utf-8") for f in (
        "missing.yaml", "attributes.yaml", "one_member.yaml", "one_frame.yaml",
        "codes.yaml")}
    assert ".na.character" in text["missing.yaml"]
    assert ".na.real" in text["attributes.yaml"]
    assert "\n  era: E1\n" in text["one_member.yaml"]
    assert "\nframes: item\n" in text["one_frame.yaml"]
    assert "\n        lower: .na.real\n" in text["one_frame.yaml"]
    assert "- 1_000\n" in text["codes.yaml"] and "- 0b11\n" in text["codes.yaml"]

    s = ns.read_scale(DEFS / "missing.yaml")
    assert s == ns.scale_example() and s.leaftable["sector"].null_count == 1
    at = ns.read_scale(DEFS / "attributes.yaml").attributes
    assert at["lower"].null_count == 2 and at["upper"].null_count == 3
    assert at["note"].null_count == at.num_rows
    one = ns.read_scale(DEFS / "one_member.yaml")
    assert one.members == {"era": ("E1",), "period": ("p1", "p2")}
    assert one.meta["weights"] == ("span",)
    flat = ns.read_scale(DEFS / "one_frame.yaml")
    assert flat.frames == ("item",) and flat.attributes.num_rows == 1
    assert flat.aliases.to_pylist() == [
        {"frame": "item", "member": "b", "alias": "bee", "source": "s"}]
    codes = ns.read_scale(DEFS / "codes.yaml")
    assert codes.members["grp"] == (
        "01", "1_000", "0b11", "y", "N", "NO", "1,000", "+.5", "1e3", "~",
        "null", "2024-01-01")


def test_yaml_written_here_quotes_what_r_would_misread(tmp_path):
    out = ns.write_scale(ns.read_scale(DEFS / "codes.yaml"), tmp_path / "c.yaml")
    text = out.read_text(encoding="utf-8")
    for code in ("y", "N", "1,000", "+.5", "01", "1_000"):
        assert "- '%s'\n" % code in text
    assert ns.read_scale(out) == ns.read_scale(DEFS / "codes.yaml")


@pytest.mark.parametrize("c", CASES_V1, ids=[c["file"] for c in CASES_V1])
def test_definition_schema_1(c, tmp_path):
    src = DEFS_V1 / c["file"]
    hdr = header_of(src)
    assert hdr["schema_version"] == 1 and "key" in hdr and "leaf" not in hdr
    s = ns.read_scale(src)
    check(s, c["value"])
    assert s.leaf == hdr["key"]
    for t in (s.attributes, s.aliases):
        assert "member" in t.column_names and "unit" not in t.column_names

    # written back, it is a schema 2 definition of the same scale
    out = ns.write_scale(s, tmp_path / c["file"])
    again = header_of(out)
    assert again["schema_version"] == 2 and again["leaf"] == hdr["key"]
    assert "key" not in again
    check(ns.read_scale(out), c["value"])


def test_meta_scale_is_written_as_a_reference(tmp_path):
    ex = ns.scale_example()
    s = ns.scale_from_leaftable(ns.scale_example2().leaftable,
                                frames=["era", "period"], name="linked",
                                based_on=ex)
    out = ns.write_scale(s, tmp_path / "linked.json")
    assert norm(header_of(out)) == norm(header_of(DEFS / "linked.json"))
    back = ns.read_scale(out)
    assert back.meta["based_on"] == {"_scale": {"name": "example",
                                                "id": ns.scale_id(ex)}}
    assert ns.scale_id(back) == ns.scale_id(s)


def test_newer_schema_is_refused(tmp_path):
    hdr = json.loads((DEFS / "example.json").read_text(encoding="utf-8"))
    hdr["schema_version"] = 3
    f = tmp_path / "future.json"
    f.write_text(json.dumps(hdr), encoding="utf-8")
    with pytest.raises(ns.NestedScalesError, match="reads up to 2"):
        ns.read_scale(f)
