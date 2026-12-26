"""Documentation hygiene tests for PyPI rendering and CLI parity."""

from __future__ import annotations

import re
from pathlib import Path

from quadterm_herdr.cli import build_parser

README = Path(__file__).resolve().parents[1] / "README.md"


def test_readme_has_no_relative_links_for_pypi():
    text = README.read_text(encoding="utf-8")
    links = re.findall(r"\[[^\]]+\]\(([^)]+)\)", text)
    relative = [
        target for target in links if not target.startswith(("http://", "https://", "#", "mailto:"))
    ]
    assert not relative, f"Relative links break on PyPI: {relative}"


def test_readme_documents_all_cli_options():
    text = README.read_text(encoding="utf-8")
    parser = build_parser()
    for action in parser._actions:
        for opt in action.option_strings:
            if opt in ("-h", "--help"):
                continue
            assert opt in text, f"CLI option {opt} is missing from README.md"
