"""Unit tests for quadterm.toml config discovery, parsing, and Copilot fallback."""

from __future__ import annotations

from pathlib import Path

import pytest

from quadterm_herdr import config


def test_default_config_when_no_file_copilot_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("QUADTERM_CONFIG", raising=False)
    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "user-cfg")

    cfg = config.load_config(cwd=tmp_path, copilot_available=True)
    assert cfg.config_path is None
    assert len(cfg.panes) == 4
    assert [p.name for p in cfg.panes] == ["pane-1", "pane-2", "pane-3", "pane-4"]
    assert all(p.command == "copilot" for p in cfg.panes)
    assert all(not p.uses_shell_fallback for p in cfg.panes)
    assert all(p.cwd == tmp_path.resolve() for p in cfg.panes)


def test_default_config_falls_back_to_shell_when_copilot_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("QUADTERM_CONFIG", raising=False)
    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "user-cfg")

    cfg = config.load_config(cwd=tmp_path, copilot_available=False)
    assert all(p.command == "" for p in cfg.panes)
    assert all(p.uses_shell_fallback for p in cfg.panes)


def test_cwd_quadterm_toml_takes_precedence_over_user_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("QUADTERM_CONFIG", raising=False)
    user_dir = tmp_path / "user-cfg"
    user_dir.mkdir()
    (user_dir / "quadterm.toml").write_text(
        '[[pane]]\nname = "from-user"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "user_config_dir", lambda: user_dir)

    work_dir = tmp_path / "work"
    sub_dir = work_dir / "sub"
    sub_dir.mkdir(parents=True)
    (work_dir / "quadterm.toml").write_text(
        """\
[[pane]]
name = "api"
command = "python3"
cwd = "sub"

[[pane]]
name = "chat"
command = "copilot"
""",
        encoding="utf-8",
    )

    cfg = config.load_config(cwd=work_dir, copilot_available=False)
    assert cfg.config_path == (work_dir / "quadterm.toml").resolve()
    assert cfg.panes[0].name == "api"
    assert cfg.panes[0].command == "python3"
    assert cfg.panes[0].cwd == sub_dir.resolve()
    assert not cfg.panes[0].uses_shell_fallback

    assert cfg.panes[1].name == "chat"
    assert cfg.panes[1].command == ""
    assert cfg.panes[1].uses_shell_fallback

    # Remaining panes padded up to 4
    assert cfg.panes[2].name == "pane-3"
    assert cfg.panes[3].name == "pane-4"


def test_user_config_dir_used_when_no_cwd_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("QUADTERM_CONFIG", raising=False)
    user_dir = tmp_path / "user-cfg"
    user_dir.mkdir()
    (user_dir / "quadterm.toml").write_text(
        '[[pane]]\nname = "global-1"\ncommand = "copilot"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "user_config_dir", lambda: user_dir)

    cfg = config.load_config(cwd=tmp_path, copilot_available=True)
    assert cfg.config_path == (user_dir / "quadterm.toml").resolve()
    assert cfg.panes[0].name == "global-1"
    assert cfg.panes[0].command == "copilot"


def test_warns_when_more_than_four_panes(tmp_path: Path):
    cfg_file = tmp_path / "quadterm.toml"
    cfg_file.write_text(
        "\n".join(f'[[pane]]\nname = "p{i}"\n' for i in range(1, 6)),
        encoding="utf-8",
    )
    cfg = config.load_config(explicit=cfg_file, copilot_available=True)
    assert len(cfg.panes) == 4
    assert [p.name for p in cfg.panes] == ["p1", "p2", "p3", "p4"]
    assert len(cfg.warnings) == 1
    assert "5 panes" in cfg.warnings[0]


def test_shell_only_overrides_all_commands(tmp_path: Path):
    cfg_file = tmp_path / "quadterm.toml"
    cfg_file.write_text('[[pane]]\nname = "dev"\ncommand = "copilot"\n', encoding="utf-8")
    cfg = config.load_config(explicit=cfg_file, shell_only=True, copilot_available=True)
    assert all(p.command == "" and p.uses_shell_fallback for p in cfg.panes)


def test_explicit_copilot_path_preserved_when_not_on_path(tmp_path: Path):
    cfg_file = tmp_path / "quadterm.toml"
    cfg_file.write_text(
        '[[pane]]\nname = "custom"\ncommand = "/opt/copilot/bin/copilot --model gpt-5"\n',
        encoding="utf-8",
    )
    cfg = config.load_config(explicit=cfg_file, copilot_available=False)
    assert cfg.panes[0].command == "/opt/copilot/bin/copilot --model gpt-5"
    assert not cfg.panes[0].uses_shell_fallback
