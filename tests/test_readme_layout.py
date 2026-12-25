"""The README's module map names what the repository holds."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def module_map():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    section = text.split("## What's in the box", 1)[1]
    return section.split("```", 2)[1]


def test_the_map_names_every_public_module_and_no_other():
    package = module_map().split("\nbj/\n", 1)[1]
    package = package.split("\ncompiled_core/", 1)[0]
    listed = re.findall(r"^  (\w+\.py)\b", package, re.MULTILINE)
    public = [p.name for p in (ROOT / "bj").glob("*.py") if not p.name.startswith("_")]
    assert sorted(listed) == sorted(public)


def test_the_map_names_the_compiled_core_and_the_tools():
    lines = module_map().splitlines()
    for folder in ("compiled_core/", "tools/", "tests/"):
        assert any(line.startswith(folder) for line in lines), folder
