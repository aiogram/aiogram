"""The entity reference corpus (benchmarks/corpus/entities, 3x-17) renders byte for byte."""

import json
import tomllib
from pathlib import Path

import pytest

from aiogram.types import MessageEntity
from aiogram.utils.formatting import Text
from aiogram.utils.text_decorations import html_decoration, markdown_decoration

CORPUS = Path(__file__).parent.parent / "benchmarks" / "corpus"
if not (CORPUS / "MANIFEST.toml").exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)

INPUTS = tomllib.loads((CORPUS / "MANIFEST.toml").read_text(encoding="utf-8"))["input"]
CASES = [entry for entry in INPUTS if entry.get("path", "").startswith("entities/")]
# The bench (not run in PR CI) feeds these to Text.from_entities and the decorations.
BENCH_INPUTS = [entry for entry in INPUTS if entry["kind"] == "entities" and entry not in CASES]


def test_corpus_size():
    ids = {entry["id"] for entry in CASES}
    assert len(ids) >= 50
    assert any(".surrogate." in case_id for case_id in ids)
    assert any(".same-offset." in case_id for case_id in ids)


@pytest.mark.parametrize("entry", CASES, ids=lambda entry: entry["id"])
def test_case(entry):
    case = json.loads((CORPUS / entry["path"]).read_text(encoding="utf-8"))
    entities = [MessageEntity(**item) for item in case["entities"]]
    assert html_decoration.unparse(case["text"], entities) == case["html"]
    assert markdown_decoration.unparse(case["text"], entities) == case["markdown"]


@pytest.mark.parametrize("entry", BENCH_INPUTS, ids=lambda entry: entry["id"])
def test_bench_input_renders(entry):
    # Catches an input the bench would crash on, e.g. an offset that splits a surrogate pair.
    payload = json.loads((CORPUS / entry["path"]).read_text(encoding="utf-8"))
    entities = [MessageEntity(**item) for item in payload["entities"]]
    html_decoration.unparse(payload["text"], entities)
    markdown_decoration.unparse(payload["text"], entities)
    Text.from_entities(payload["text"], entities).as_html()
