"""The package as it is shipped and documented: docstrings on every export,
the experimental features marked as R marks them, the project metadata, the
location of the golden cases, and the agreement of API.md with the exports of
both bindings."""
import inspect
import os
import re
import subprocess
import sys
from pathlib import Path

import pyarrow as pa
import pytest

import nestedscales as ns
from nestedscales import extend

PYTHON = Path(__file__).resolve().parents[1]
REPO = PYTHON.parent

# what R marks with the experimental badge, and this binding has
EXPERIMENTAL = (
    "as_scale_array", "attach_attributes_scale", "scale_attributes",
    "convert_scale", "write_scale_dataset", "open_scale_dataset",
    "scale_dataset_info", "ScaleProduct", "scale_product", "scale_axes",
    "product_keys", "product_frames", "product_size", "product_weights",
    "product_coverage",
)


# Docstrings -------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(ns.__all__))
def test_every_export_is_documented(name):
    obj = getattr(ns, name)
    if not (inspect.isfunction(obj) or inspect.isclass(obj)
            or hasattr(obj, "register")):
        return  # a constant
    doc = (inspect.getdoc(obj) or "").strip()
    assert doc, "%s has no docstring" % name
    if inspect.isclass(obj):
        # not the text the dataclass decorator writes when there is none
        assert not doc.startswith(name + "("), "%s has no docstring" % name


@pytest.mark.parametrize("name", EXPERIMENTAL)
def test_experimental_features_say_so(name):
    assert "Experimental: this feature may change or be removed" in \
        inspect.getdoc(getattr(ns, name))


def test_stale_text_is_gone():
    from nestedscales import backend

    assert ".ms_" not in backend.__doc__
    for name in backend.__all__:
        assert ".ms_" not in (inspect.getdoc(getattr(backend, name)) or "")
    assert "the scale's key" not in ns.recast_scale.__doc__
    assert "the scale's leaf column" in ns.recast_scale.__doc__


def test_main_entry_points_carry_a_runnable_example():
    for fn in (ns.scale_from_leaftable, ns.scale_children, ns.recast_scale,
               ns.recast, ns.write_scale, ns.filter_scale, ns.scale_product,
               ns.scale_summary, ns.scale_set_props):
        assert ">>> " in fn.__doc__, fn.__name__
    assert ">>> " in ns.NestedScale.__doc__ and ">>> " in extend.__doc__


def test_recast_methods_receive_the_scale_first():
    assert "method(scale, x, *args, **kwargs)" in ns.recast.__doc__

    class Dim(ns.NestedScale):
        pass

    seen = {}

    @ns.recast.register(Dim)
    def _method(scale, x, target=None, **kwargs):
        seen.update(scale=scale, x=x, target=target, kwargs=kwargs)
        return "done"

    s = ns.scale_example2()
    dim = Dim(leaftable=s.leaftable, frames=s.frames, members=s.members,
              leaf=s.leaf, meta=s.meta)
    d = pa.table({"period": ["p1"], "v": [1.0]})
    assert ns.recast(d, dim, "era", rule="sum") == "done"
    assert seen == {"scale": dim, "x": d, "target": "era",
                    "kwargs": {"rule": "sum"}}


# The goldens directory --------------------------------------------------------


def _conftest_goldens(env):
    run = subprocess.run(
        [sys.executable, "-c", "import conftest; print(conftest.GOLDENS)"],
        cwd=Path(__file__).parent, env={**os.environ, **env},
        capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    return Path(run.stdout.strip())


def test_goldens_directory_comes_from_the_environment(tmp_path):
    assert _conftest_goldens({"NESTEDSCALES_GOLDENS": str(tmp_path)}) == tmp_path
    default = _conftest_goldens({"NESTEDSCALES_GOLDENS": ""})
    assert default == REPO / "specs" / "goldens"


def test_golden_modules_are_skipped_without_the_goldens(tmp_path, monkeypatch):
    import conftest

    monkeypatch.setattr(conftest, "GOLDENS", tmp_path / "absent")
    with pytest.raises(pytest.skip.Exception, match="NESTEDSCALES_GOLDENS"):
        conftest.load_golden("navigation.json")
    # collected with no goldens, a golden module is a skip and not an error
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "tests/test_goldens_navigation.py", "tests/test_goldens_definition.py"],
        cwd=PYTHON, capture_output=True, text=True,
        env={**os.environ, "NESTEDSCALES_GOLDENS": str(tmp_path / "absent")})
    # exit status 5: nothing ran, which is what a skip of every module is
    assert run.returncode in (0, 5), run.stdout + run.stderr
    assert re.search(r"\d+ skipped", run.stdout), run.stdout
    assert "error" not in run.stdout.lower() and "failed" not in run.stdout


# Project metadata -------------------------------------------------------------


@pytest.fixture(scope="module")
def project():
    tomllib = pytest.importorskip("tomllib")
    file = PYTHON / "pyproject.toml"
    if not file.is_file():
        pytest.skip("pyproject.toml is not next to the tests")
    return tomllib.loads(file.read_text(encoding="utf-8"))


def test_build_metadata(project):
    p = project["project"]
    # an SPDX `license` string with `license-files` needs hatchling 1.27
    assert project["build-system"]["requires"] == ["hatchling>=1.27"]
    assert p["license"] == "Apache-2.0"
    assert p["license-files"] == ["LICENSE", "NOTICE"]
    for f in p["license-files"]:
        assert (PYTHON / f).is_file()
    assert "Typing :: Typed" in p["classifiers"]
    assert "Operating System :: OS Independent" in p["classifiers"]
    assert not any(c.startswith("License ::") for c in p["classifiers"])
    assert (PYTHON / "src" / "nestedscales" / "py.typed").is_file()
    extras = p["optional-dependencies"]
    # `pl.CompatLevel`, which the polars backend calls, came with polars 1.1
    assert extras["polars"] == ["polars>=1.1"]
    # pyyaml is a dependency of the package, not of an extra
    assert any(d.startswith("pyyaml") for d in p["dependencies"])
    assert not any("pyyaml" in d for e in extras.values() for d in e)
    assert p["dependencies"] == ["pyarrow>=14", "numpy>=1.23", "pyyaml>=6"]


def test_the_suite_runs_the_docstring_examples(project):
    cfg = project["tool"]["pytest"]["ini_options"]
    assert "--doctest-modules" in cfg["addopts"]
    assert "src/nestedscales" in cfg["testpaths"]


def test_polars_backend_uses_what_the_floor_provides():
    pl = pytest.importorskip("polars")
    assert hasattr(pl, "CompatLevel")
    got = ns.backend_pull(pl.DataFrame({"a": ["x"], "v": [1.0]}))
    # the oldest compatibility level: no string views
    assert got.schema.field("a").type in (pa.string(), pa.large_string())
    assert got.to_pylist() == [{"a": "x", "v": 1.0}]


# API.md -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def api():
    file = REPO / "API.md"
    if not file.is_file():
        pytest.skip("API.md is not in an installed copy")
    return file.read_text(encoding="utf-8")


def test_api_lists_every_export_of_both_bindings(api):
    listed = set(re.findall(r"`([A-Za-z_][A-Za-z0-9_.]*)", api))
    assert sorted(n for n in ns.__all__ if n not in listed) == []
    assert sorted(n for n in extend.__all__ if n not in listed) == []
    namespace = REPO / "NAMESPACE"
    if namespace.is_file():
        r_exports = re.findall(r"^export\(([^)]+)\)", namespace.read_text(), re.M)
        assert sorted(n for n in r_exports if n not in listed) == []


def api_rows(api):
    """`name -> arguments` of the function tables."""
    rows = {}
    for line in api.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("| `") and len(cells) >= 3:
            for name in re.findall(r"`([^`]+)`", cells[0]):
                rows[name] = cells[1].strip("`")
    return rows


def py_arguments(fn):
    out = []
    for p in inspect.signature(fn).parameters.values():
        if p.kind is p.VAR_POSITIONAL:
            continue
        out.append("..." if p.kind is p.VAR_KEYWORD else p.name)
    return out


def api_arguments(text):
    names = [re.split(r"\s*=", a.strip())[0] for a in re.split(r",\s*(?![^()]*\))",
                                                                 text) if a.strip()]
    return ["cls" if n == "class" else n for n in names]


def test_api_argument_names_match_the_python_signatures(api):
    """Same names in the same order; `...` may sit anywhere (R takes the axes
    of `scale_product()` first, Python as keywords), and R-only arguments
    are noted in the table as such."""
    rows = api_rows(api)
    checked = 0
    for name in sorted(set(ns.__all__) | set(extend.__all__)):
        fn = getattr(extend, name, None) or getattr(ns, name)
        if name not in rows or not inspect.isfunction(fn) or not rows[name]:
            continue
        want = [a for a in api_arguments(
            rows[name].split(" (R also")[0].strip("`")) if a != "..."]
        got = [a for a in py_arguments(fn) if a != "..."]
        if name in ("scale_set_props", "scale_init"):
            want = [a.lstrip("*") for a in want if not a.startswith("**")]
        assert got == want, "%s: API.md has %s, Python has %s" % (name, want, got)
        checked += 1
    assert checked > 90
    assert rows["backend_pull"] == "table"
    assert rows["backend_distinct"] == "data, columns, backend=NULL"
    assert rows["list_scale_dirs"] == ""
    assert "labels=NULL" in rows["scale_from_leaftable"]


def test_api_sections_and_statements(api):
    assert "### For packages built on the engine" in api
    assert "`nestedscales.extend`" in api
    for name in ("SCALE_DISTANCES", "register_scale_distance", "get_scale_distance",
                 "list_scale_distances", "clear_scale_distances"):
        assert name in api
    assert "Python spells the argument `cls`" in api
    assert "| `list_scale_dirs` | | table `package, path` |" in api
    assert "Rows of returned tables are sorted by code point in Python" not in api
    assert "| `recast_to_leaves` | the rows of the data in their order" in api


def test_readme_documents_the_extension_module_and_the_contract():
    file = PYTHON / "README.md"
    if not file.is_file():
        pytest.skip("README.md is not next to the tests")
    text = file.read_text(encoding="utf-8")
    assert "## For packages built on the engine" in text
    assert "## A scale is immutable" in text
    for name in extend.__all__:
        assert name in text, name
    assert "NESTEDSCALES_GOLDENS" in text
