"""Unit tests for quadterm.toml config discovery, parsing, and Copilot fallback."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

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
    assert all(p.cwd == Path.home().resolve() for p in cfg.panes)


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


def test_user_config_dir_used_when_no_cwd_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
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


def test_config_without_cwd_defaults_to_home_dir(tmp_path: Path):
    cfg_file = tmp_path / "quadterm.toml"
    cfg_file.write_text('[[pane]]\nname = "p1"\n', encoding="utf-8")
    cfg = config.load_config(explicit=cfg_file, copilot_available=True)
    assert all(p.cwd == Path.home().resolve() for p in cfg.panes)


def test_config_accepts_utf8_bom(tmp_path: Path):
    cfg_file = tmp_path / "quadterm.toml"
    cfg_file.write_text('[[pane]]\nname = "café"\n', encoding="utf-8-sig")
    assert config.load_config(explicit=cfg_file).panes[0].name == "café"


@pytest.mark.parametrize("command", ['"copilot" --help', '"copilot.cmd" --help', "'copilot.exe'"])
def test_windows_quoted_bare_copilot_is_detected(monkeypatch: pytest.MonkeyPatch, command: str):
    monkeypatch.setattr(config, "os", SimpleNamespace(name="nt"))
    assert config._is_bare_copilot_command(command)
    assert not config._is_bare_copilot_command(r'"C:\Program Files\Copilot\copilot.exe" --help')


def test_unresolvable_tilde_cwd_reports_config_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def missing_home(self):
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "expanduser", missing_home)
    with pytest.raises(config.ConfigError, match="--cwd: cannot expand"):
        config.load_config(cwd=tmp_path, cwd_override="~missing-user")


@pytest.mark.parametrize("source", ["top-level", "pane", "flag"])
@pytest.mark.parametrize("is_file", [False, True])
def test_effective_cwd_must_be_an_existing_directory(tmp_path: Path, source: str, is_file: bool):
    invalid = tmp_path / "not-a-directory"
    if is_file:
        invalid.touch()
    cfg_file = tmp_path / "quadterm.toml"
    prefix = "[[pane]]\n" if source == "pane" else ""
    cfg_file.write_text(
        "" if source == "flag" else f'{prefix}cwd = "{invalid.name}"\n', encoding="utf-8"
    )
    override = invalid.name if source == "flag" else None
    with pytest.raises(config.ConfigError, match="not an existing directory"):
        config.load_config(explicit=cfg_file, cwd=tmp_path, cwd_override=override)


def test_top_level_cwd_sets_all_panes_and_per_pane_cwd_overrides(tmp_path: Path):
    shared_dir = tmp_path / "shared"
    pane_dir = tmp_path / "custom"
    shared_dir.mkdir()
    pane_dir.mkdir()
    cfg_file = tmp_path / "quadterm.toml"
    cfg_file.write_text(
        """\
cwd = "shared"

[[pane]]
name = "one"

[[pane]]
name = "two"
cwd = "custom"
""",
        encoding="utf-8",
    )
    cfg = config.load_config(explicit=cfg_file, copilot_available=True)
    assert cfg.panes[0].cwd == shared_dir.resolve()
    assert cfg.panes[1].cwd == pane_dir.resolve()
    assert cfg.panes[2].cwd == shared_dir.resolve()
    assert cfg.panes[3].cwd == shared_dir.resolve()


def test_cwd_expands_tilde_and_env_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("QT_TEST_ROOT", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    (tmp_path / "projects").mkdir()
    (tmp_path / "notes").mkdir()
    cfg_file = tmp_path / "quadterm.toml"
    cfg_file.write_text(
        """\
cwd = "$QT_TEST_ROOT/projects"

[[pane]]
name = "one"

[[pane]]
name = "two"
cwd = "~/notes"
""",
        encoding="utf-8",
    )
    cfg = config.load_config(explicit=cfg_file, copilot_available=True)
    assert cfg.panes[0].cwd == (tmp_path / "projects").resolve()
    assert cfg.panes[1].cwd == (Path.home() / "notes").resolve()
    assert cfg.panes[2].cwd == (tmp_path / "projects").resolve()


def test_cwd_override_beats_top_level_and_per_pane_cwd(tmp_path: Path):
    work_dir = tmp_path / "work"
    target_dir = work_dir / "target"
    target_dir.mkdir(parents=True)
    cfg_file = tmp_path / "quadterm.toml"
    cfg_file.write_text(
        'cwd = "other"\n[[pane]]\nname = "one"\ncwd = "pane-dir"\n',
        encoding="utf-8",
    )
    cfg = config.load_config(
        explicit=cfg_file,
        cwd=work_dir,
        cwd_override="target",
        copilot_available=True,
    )
    assert all(p.cwd == target_dir.resolve() for p in cfg.panes)


def test_invalid_top_level_cwd_and_empty_override_raise_config_error(tmp_path: Path):
    cfg_file = tmp_path / "quadterm.toml"
    cfg_file.write_text("cwd = 123\n", encoding="utf-8")
    with pytest.raises(config.ConfigError, match="cwd must be a string"):
        config.load_config(explicit=cfg_file, copilot_available=True)

    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    with pytest.raises(config.ConfigError, match="--cwd must not be empty"):
        config.load_config(cwd=empty_dir, cwd_override="   ", copilot_available=True)


def test_init_config_creates_valid_starter_and_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    user_dir = tmp_path / "user-cfg"
    monkeypatch.setattr(config, "user_config_dir", lambda: user_dir)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    (tmp_path / "projects").mkdir()

    path, created = config.init_config()
    assert created is True
    assert path == (user_dir / "quadterm.toml").resolve()
    assert path.is_file()

    # Starter config loads cleanly with default home folder.
    cfg = config.load_config(explicit=path, copilot_available=True)
    assert all(p.cwd == Path.home().resolve() for p in cfg.panes)

    # Uncommenting the example setting lines also parses cleanly.
    uncommented = "\n".join(
        line[2:] if line.startswith(("# cwd = ", "# command = ")) else line
        for line in path.read_text(encoding="utf-8").splitlines()
    )
    uncommented_path = tmp_path / "uncommented.toml"
    uncommented_path.write_text(uncommented, encoding="utf-8")
    cfg_uncommented = config.load_config(explicit=uncommented_path, copilot_available=True)
    assert all(p.cwd == (Path.home() / "projects").resolve() for p in cfg_uncommented.panes)

    # Second call leaves existing file untouched.
    path.write_text('cwd = "/custom"\n', encoding="utf-8")
    path2, created2 = config.init_config()
    assert created2 is False
    assert path2 == path
    assert path.read_text(encoding="utf-8") == 'cwd = "/custom"\n'


def test_load_config_defaults_to_cwd_when_home_cannot_be_resolved(tmp_path, monkeypatch):
    def missing_home():
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.chdir(tmp_path)
    for name in ("HOME", "APPDATA", "XDG_CONFIG_HOME", "QUADTERM_CONFIG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Path, "home", missing_home)

    cfg = config.load_config(copilot_available=False)
    assert cfg.config_path is None
    assert all(p.cwd == tmp_path.resolve() for p in cfg.panes)


def test_load_config_rejects_unknown_keys(tmp_path: Path):
    bad_top = tmp_path / "bad-top.toml"
    bad_top.write_text('unknown_key = "x"\n', encoding="utf-8")
    with pytest.raises(config.ConfigError, match="unknown setting 'unknown_key'"):
        config.load_config(explicit=bad_top, copilot_available=True)

    bad_pane = tmp_path / "bad-pane.toml"
    bad_pane.write_text('[[pane]]\ncomand = "copilot"\n', encoding="utf-8")
    with pytest.raises(config.ConfigError, match="unknown key 'comand'"):
        config.load_config(explicit=bad_pane, copilot_available=True)
