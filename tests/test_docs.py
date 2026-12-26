"""Documentation hygiene tests for PyPI rendering and CLI parity."""

from __future__ import annotations

import re
from pathlib import Path

from quadterm_herdr import config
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


def test_readme_toml_example_loads(tmp_path, monkeypatch):
    text = README.read_text(encoding="utf-8")
    (example,) = re.findall(r"```toml\n(.*?)\n```", text, re.DOTALL)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    (tmp_path / "projects" / "tests").mkdir(parents=True)
    path = tmp_path / config.CONFIG_NAME
    path.write_text(example, encoding="utf-8")

    cfg = config.load_config(explicit=path, copilot_available=True)

    assert [pane.name for pane in cfg.panes] == ["Copilot", "Build", "Tests", "Notes"]
