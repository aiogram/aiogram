"""The frozen B gate spec (benchmarks/b_gate/gate.toml, B-00) against the pinned corpus."""

import json
import re
import tomllib
from pathlib import Path

import pytest
from pydantic import BaseModel

from aiogram import methods, types

ROOT = Path(__file__).parent.parent.parent
GATE = ROOT / "benchmarks" / "b_gate"
CORPUS = ROOT / "benchmarks" / "corpus"
if not (GATE / "gate.toml").exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)

SPEC = tomllib.loads((GATE / "gate.toml").read_text(encoding="utf-8"))
MANIFEST = {
    e["id"]: e for e in tomllib.loads((CORPUS / "MANIFEST.toml").read_text("utf-8"))["input"]
}
WORKLOADS = SPEC["workload"]
GATED = [w for w in WORKLOADS if "threshold" in w]
TYPES = SPEC["types"]
# each ratio kind and the bound keys it must carry (exactly)
THRESHOLD_KEYS = {
    "speedup": {"min"},
    "slowdown": {"max"},
    "native-flat": {"max"},
    "no-slower": {"ci_upper_max", "median_max"},
}


def test_ids_are_unique():
    ids = [w["id"] for w in WORKLOADS] + [s["id"] for s in SPEC["semantic"]]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("workload", WORKLOADS, ids=lambda w: w["id"])
def test_workload(workload):
    assert workload["inputs"]
    for ref in workload["inputs"]:
        entry = MANIFEST[ref["id"]]
        assert entry["kind"] != "case"  # a case has no bytes to pin
        assert ref["sha256"] == entry["sha256"]
    # gated (a threshold) or informational, never both and never neither
    assert ("threshold" in workload) != workload.get("informational", False)
    if "threshold" in workload:
        threshold = dict(workload["threshold"])
        if workload["metric"] == "sustained":
            assert threshold.keys() == {"growth_max", "window_s"}
        else:
            assert threshold.pop("ratio") in THRESHOLD_KEYS
            assert threshold.keys() == THRESHOLD_KEYS[workload["threshold"]["ratio"]]


def test_platforms_and_interpreters():
    for table in (SPEC["platforms"], SPEC["interpreters"]):
        assert table["gated"]
        assert not set(table["gated"]) & set(table["informational"])
    platforms = {*SPEC["platforms"]["gated"], *SPEC["platforms"]["informational"]}
    assert SPEC["platforms"]["loop"].keys() == platforms


def test_semantic_gates_name_tests():
    for gate in SPEC["semantic"]:
        assert re.fullmatch(r"tests/test_core/test_\w+\.py::test_\w+", gate["test"]), gate["id"]
        known = {*SPEC["interpreters"]["gated"], *SPEC["interpreters"]["informational"]}
        assert set(gate["interpreters"]) <= known, gate["id"]


def test_types_exist_in_3x():
    for name in TYPES["models"] + TYPES["unions"]:
        assert hasattr(types, name), name
    for name in TYPES["methods"]:
        assert hasattr(methods, name), name
    # Unknown variants are 4.0-only: each one names a spike union
    assert {name.removeprefix("Unknown") for name in TYPES["unknown"]} == set(TYPES["unions"])
    assert set(TYPES["update_fields"]) <= types.Update.model_fields.keys()


def _closure(obj, seen):
    if isinstance(obj, BaseModel):
        seen.add(type(obj).__name__)
        for name in type(obj).model_fields:
            if (value := getattr(obj, name)) is not None:
                _closure(value, seen)
        assert not obj.model_extra, type(obj).__name__  # an unknown key would be an untyped field
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _closure(item, seen)


def _decoded(input_id):
    entry = MANIFEST[input_id]
    data = json.loads((CORPUS / entry["path"]).read_bytes())
    if entry["kind"] == "update":
        return [types.Update.model_validate(data)]
    if entry["method"] == "getUpdates":
        return [types.Update.model_validate(update) for update in data["result"]]
    assert entry["method"] == "sendMessage"
    return [types.Message.model_validate(data["result"])]


GATED_INPUTS = sorted(
    {
        ref["id"]
        for w in GATED
        for ref in w["inputs"]
        if MANIFEST[ref["id"]]["kind"] in {"update", "response"}
    }
)


@pytest.mark.parametrize("input_id", GATED_INPUTS)
def test_gated_fixture_needs_no_opaque_field(input_id):
    """Every gated fixture decodes within the spike types (B-04 decodes it with no opaque field)."""
    seen: set[str] = set()
    for obj in _decoded(input_id):
        _closure(obj, seen)
        if isinstance(obj, types.Update):
            assert obj.event_type in TYPES["update_fields"], obj.event_type
    assert seen <= set(TYPES["models"]), seen - set(TYPES["models"])


def _resolve(obj, path):
    for part in path.split("."):
        name, _, index = part.partition("[")
        obj = getattr(obj, name) if name else obj
        if index:
            obj = obj[int(index.rstrip("]"))]
    return obj


def test_access_paths_resolve():
    """A first / warm access path reads a value that is set on its fixture."""
    for workload in WORKLOADS:
        for path in workload.get("access", []):
            (update,) = _decoded(workload["inputs"][0]["id"])
            value = _resolve(update, path)
            assert value is not None, (workload["id"], path)


def test_retained_children_resolve():
    """Every retained child path reads an object from its batch; the gated one is a `Message`."""
    for workload in WORKLOADS:
        if "child" in workload:
            batch = _decoded(workload["inputs"][0]["id"])
            child = _resolve(batch, workload["child"].removeprefix("result"))
            assert isinstance(child, BaseModel), workload["id"]
            if "threshold" in workload:
                assert isinstance(child, types.Message), workload["id"]


def test_readme_quotes_the_b_row_verbatim():
    research = ROOT / "v4" / "research" / "README.md"
    if not research.exists():  # v4/ is not in the sdist
        pytest.skip("v4/ is not part of this tree")
    (row,) = [
        line
        for line in research.read_text(encoding="utf-8").splitlines()
        if line.startswith("| **B — Model spike**")
    ]
    gate = row.split(" | ")[2].removesuffix(" |")
    assert f"> {gate}\n" in (GATE / "README.md").read_text(encoding="utf-8")
