"""The entity reference corpus (benchmarks/corpus/entities, 3x-17) renders byte for byte."""

import json
import tomllib
from pathlib import Path

import pytest

from aiogram.types import MessageEntity
from aiogram.utils.text_decorations import html_decoration, markdown_decoration

CORPUS = Path(__file__).parent.parent / "benchmarks" / "corpus"
if not (CORPUS / "MANIFEST.toml").exists():
    pytest.skip("benchmarks/ is not part of this tree (sdist)", allow_module_level=True)

CASES = [
    entry
    for entry in tomllib.loads((CORPUS / "MANIFEST.toml").read_text(encoding="utf-8"))["input"]
    if entry.get("path", "").startswith("entities/")
]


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
