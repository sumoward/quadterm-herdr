"""Unit tests for Herdr config generation and 4-pane 2x2 orchestration."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
from pathlib import Path

import pytest

from quadterm_herdr import config, herdr_config, launcher


def test_ensure_herdr_config_writes_ft_theme(tmp_path: Path):
    cfg_path = herdr_config.ensure_herdr_config(config_dir=tmp_path)
    assert cfg_path.is_file()
    text = cfg_path.read_text(encoding="utf-8")
    assert "onboarding = false" in text
    assert "#fff1e5" in text  # FT paper text
    assert "#990f3d" in text  # FT claret
    assert "#0d7680" in text  # FT teal


def test_build_herdr_env_isolates_config_and_clears_inherited_vars(tmp_path: Path):
    base = {
        "PATH": "/usr/bin",
        "HERDR_ENV": "1",
        "HERDR_SOCKET_PATH": "/tmp/old.sock",
        "HERDR_PANE_ID": "w1:p1",
        "HERDR_SESSION": "other",
    }
    cfg_path = tmp_path / "herdr-config.toml"
    env = launcher.build_herdr_env(cfg_path, base_env=base)
    assert env["HERDR_CONFIG_PATH"] == str(cfg_path)
    assert "HERDR_ENV" not in env
    assert "HERDR_SOCKET_PATH" not in env
    assert "HERDR_PANE_ID" not in env
    assert "HERDR_SESSION" not in env


@pytest.mark.skipif(os.name != "nt", reason="Windows named pipe paths")
@pytest.mark.parametrize("use_short_path", [False, True], ids=["relative", "8.3"])
def test_build_herdr_env_normalizes_windows_session_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, use_short_path: bool
):
    long_root = tmp_path.resolve()
    if use_short_path:
        buffer = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetShortPathNameW(str(long_root), buffer, len(buffer))
        if not 0 < length < len(buffer) or buffer.value == str(long_root):
            pytest.skip("No 8.3 alias for the test directory")
        alias = Path(buffer.value)
    else:
        monkeypatch.chdir(long_root.parent)
        alias = Path(long_root.name)

    key_paths = {
        "APPDATA": "roaming",
        "USERPROFILE": ".",
        "XDG_CONFIG_HOME": "config",
        "HOME": ".",
    }
    base = {key: str(alias / path) for key, path in key_paths.items()}
    expected = {key: str(long_root / path) for key, path in key_paths.items()}
    cfg_path = long_root / "herdr-config.toml"

    alias_env = launcher.build_herdr_env(cfg_path, base)
    assert alias_env == launcher.build_herdr_env(cfg_path, expected)
    assert alias_env == {**expected, "HERDR_CONFIG_PATH": str(cfg_path)}
    assert launcher.build_herdr_env(cfg_path, {"APPDATA": ""}) == {
        "APPDATA": "",
        "HERDR_CONFIG_PATH": str(cfg_path),
    }


@pytest.mark.skipif(os.name != "nt", reason="Windows process creation flags")
def test_headless_server_keeps_ctrl_c_enabled_for_panes(monkeypatch: pytest.MonkeyPatch):
    popen_kwargs: dict = {}
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kwargs: popen_kwargs.update(kwargs))
    monkeypatch.setattr(launcher, "is_session_running", lambda *args, **kwargs: True)

    launcher._start_headless_server(Path("herdr.exe"), "quadterm", env={})

    assert popen_kwargs["creationflags"] & subprocess.DETACHED_PROCESS
    assert not popen_kwargs["creationflags"] & subprocess.CREATE_NEW_PROCESS_GROUP


@pytest.mark.parametrize("shell", [None, "", "/nonexistent/shell", "missing-shell"])
def test_macos_uses_herdr_default_when_shell_is_missing(tmp_path, monkeypatch, shell):
    monkeypatch.setattr(launcher.sys, "platform", "darwin")
    base = {"PATH": str(tmp_path)}
    if shell is not None:
        base["SHELL"] = shell

    assert "SHELL" not in launcher.build_herdr_env(tmp_path / "herdr.toml", base)


@pytest.mark.skipif(os.name == "nt", reason="requires POSIX executable file semantics")
@pytest.mark.parametrize("use_absolute_path", [False, True])
@pytest.mark.parametrize("padding", ["", "  "])
def test_macos_preserves_executable_shell(tmp_path, monkeypatch, use_absolute_path, padding):
    monkeypatch.setattr(launcher.sys, "platform", "darwin")
    shell = tmp_path / "custom-shell"
    shell.touch()
    shell.chmod(0o755)
    value = str(shell) if use_absolute_path else shell.name
    base = {"PATH": str(tmp_path), "SHELL": f"{padding}{value}{padding}"}

    assert launcher.build_herdr_env(tmp_path / "herdr.toml", base)["SHELL"] == value


def test_failed_pane_setup_stops_new_server(tmp_path, monkeypatch):
    cfg = config.load_config(cwd=tmp_path, copilot_available=False)
    failure = launcher.LaunchError("could not create workspace")
    stopped = []

    def fail_setup(*args, **kwargs):
        raise failure

    monkeypatch.setattr(launcher, "is_session_running", lambda *a, **kw: False)
    monkeypatch.setattr(launcher, "_start_headless_server", lambda *a, **kw: None)
    monkeypatch.setattr(launcher, "_setup_four_panes", fail_setup)
    monkeypatch.setattr(launcher, "stop_session", lambda binary, name, **kw: stopped.append(name))

    with pytest.raises(launcher.LaunchError) as exc:
        launcher.launch_quadterm(
            herdr_bin=tmp_path / "herdr",
            herdr_config_path=tmp_path / "herdr.toml",
            config=cfg,
            session="test-session",
            no_attach=True,
        )

    assert exc.value is failure
    assert stopped == ["test-session"]


@pytest.mark.parametrize("failure", [launcher.LaunchError, KeyboardInterrupt])
def test_cancelled_setup_rolls_back_new_panes_before_stop(tmp_path, monkeypatch, failure):
    cfg = config.load_config(cwd=tmp_path, copilot_available=False)
    panes = []
    saved_panes = []
    fail_split = True

    def fake_run(_binary, args, **kwargs):
        _, _, group, action, *rest = args
        result = {}
        if (group, action) == ("pane", "list"):
            result = {"panes": [{"pane_id": pane_id} for pane_id in panes]}
        elif (group, action) == ("workspace", "create"):
            panes.append("w1:p1")
            result = {"root_pane": {"pane_id": panes[-1]}}
        elif (group, action) == ("pane", "split"):
            if fail_split and len(panes) == 2:
                raise failure("interrupted split")
            panes.append(f"w1:p{len(panes) + 1}")
            result = {"pane": {"pane_id": panes[-1]}}
        elif (group, action) == ("pane", "close"):
            panes.remove(rest[0])
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"result": result}))

    monkeypatch.setattr(launcher, "is_session_running", lambda *a, **kw: False)
    monkeypatch.setattr(launcher, "_start_headless_server", lambda *a, **kw: None)
    monkeypatch.setattr(launcher, "_run_herdr", fake_run)
    monkeypatch.setattr(launcher, "stop_session", lambda *a, **kw: saved_panes.extend(panes))
    options = dict(
        herdr_bin=tmp_path / "herdr",
        herdr_config_path=tmp_path / "herdr.toml",
        config=cfg,
        no_attach=True,
    )

    with pytest.raises(failure, match="interrupted split"):
        launcher.launch_quadterm(**options)

    assert saved_panes == []

    panes[:] = saved_panes
    fail_split = False
    assert launcher.launch_quadterm(**options) == 0
    assert panes == ["w1:p1", "w1:p2", "w1:p3", "w1:p4"]


@pytest.mark.parametrize("created_count", [0, 2, 4])
def test_cancelled_setup_only_closes_its_own_panes(tmp_path, monkeypatch, created_count):
    cfg = config.load_config(cwd=tmp_path, copilot_available=False)
    own_panes = [f"w1:p{i}" for i in range(1, created_count + 1)]
    other_panes = [f"w2:p{i}" for i in range(1, 5)]
    panes = []
    closed = []
    created = iter(own_panes)

    def fake_run(_binary, args, **kwargs):
        _, _, group, action, *rest = args
        if (group, action) == ("pane", "list"):
            result = {"panes": [{"pane_id": pane_id} for pane_id in panes]}
        elif (group, action) == ("pane", "close"):
            closed.append(rest[0])
            panes.remove(rest[0])
            result = {}
        else:
            pane_id = next(created, None)
            if pane_id is None:
                panes.extend(other_panes)
                raise KeyboardInterrupt
            panes.append(pane_id)
            key = "root_pane" if group == "workspace" else "pane"
            result = {key: {"pane_id": pane_id}}
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"result": result}))

    monkeypatch.setattr(launcher, "_run_herdr", fake_run)

    with pytest.raises(KeyboardInterrupt):
        launcher._setup_four_panes(Path("/fake/herdr"), "quadterm", cfg, env={})

    assert closed == own_panes[::-1]
    assert panes == other_panes


def test_setup_four_panes_builds_2x2_grid_and_runs_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    cfg = config.load_config(cwd=tmp_path, copilot_available=True)
    calls: list[list[str]] = []

    def fake_run(herdr_bin: Path, args: list[str], *, env, check=True, timeout=30.0):
        calls.append(args)
        if args[-2:] == ["pane", "list"]:
            out = json.dumps({"result": {"panes": []}})
        elif args[-2:] == ["--label", "quadterm"] or "workspace" in args:
            out = json.dumps({"result": {"root_pane": {"pane_id": "w1:p1"}}})
        elif "split" in args:
            split_num = sum(1 for c in calls if "split" in c) + 1
            out = json.dumps({"result": {"pane": {"pane_id": f"w1:p{split_num}"}}})
        else:
            out = json.dumps({"ok": True})
        return subprocess.CompletedProcess([str(herdr_bin), *args], 0, stdout=out, stderr="")

    monkeypatch.setattr(launcher, "_run_herdr", fake_run)

    pane_ids = launcher._setup_four_panes(
        Path("/fake/herdr"), "quadterm", cfg, env={"HERDR_CONFIG_PATH": "/fake/cfg.toml"}
    )
    assert pane_ids == ("w1:p1", "w1:p2", "w1:p3", "w1:p4")

    splits = [c for c in calls if "split" in c]
    assert len(splits) == 3
    # p0 split right -> p1, p0 split down -> p2, p1 split down -> p3
    assert splits[0][4:7] == ["w1:p1", "--direction", "right"]
    assert splits[1][4:7] == ["w1:p1", "--direction", "down"]
    assert splits[2][4:7] == ["w1:p2", "--direction", "down"]

    renames = [c for c in calls if "rename" in c]
    assert len(renames) == 4
    assert [r[-1] for r in renames] == ["pane-1", "pane-2", "pane-3", "pane-4"]

    runs = [c for c in calls if "run" in c]
    assert len(runs) == 4
    assert all(r[-1] == "copilot" for r in runs)


@pytest.mark.parametrize("pane_count", [1, 2, 3])
def test_setup_four_panes_preserves_restored_layout(tmp_path, monkeypatch, pane_count):
    ids = tuple(f"w1:p{i}" for i in range(1, pane_count + 1))
    monkeypatch.setattr(launcher, "_list_panes", lambda *a, **kw: [{"pane_id": p} for p in ids])
    monkeypatch.setattr(launcher, "_run_herdr", lambda *a, **kw: pytest.fail("mutated layout"))
    cfg = config.load_config(cwd=tmp_path, copilot_available=True)

    assert launcher._setup_four_panes(Path("/fake/herdr"), "quadterm", cfg, env={}) == ids


def test_setup_four_panes_rejects_restored_layout_without_pane_id(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "_list_panes", lambda *a, **kw: [{}])
    cfg = config.load_config(cwd=tmp_path, copilot_available=True)

    with pytest.raises(launcher.LaunchError, match="Could not extract pane_id"):
        launcher._setup_four_panes(Path("/fake/herdr"), "quadterm", cfg, env={})


def test_copilot_integration_skips_when_copilot_missing(tmp_path: Path):
    res = launcher.ensure_copilot_integration(Path("/fake/herdr"), env={}, copilot_available=False)
    assert not res.installed
    assert "not found" in res.message


def test_copilot_integration_installs_only_copilot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cdir = tmp_path / ".copilot"
    cdir.mkdir()
    seen: list[list[str]] = []

    def fake_run(herdr_bin: Path, args: list[str], *, env, check=True, timeout=30.0):
        seen.append(args)
        return subprocess.CompletedProcess([str(herdr_bin), *args], 0, stdout="ok", stderr="")

    monkeypatch.setattr(launcher, "_run_herdr", fake_run)
    res = launcher.ensure_copilot_integration(
        Path("/fake/herdr"),
        env={"COPILOT_HOME": str(cdir)},
        copilot_available=True,
    )
    assert res.installed
    assert seen == [["integration", "install", "copilot"]]


def test_is_session_running_parses_status_line(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        launcher,
        "_run_herdr",
        lambda *a, **kw: subprocess.CompletedProcess(
            a[1], 0, stdout="status: not running\nsocket: /tmp/x.sock\n", stderr=""
        ),
    )
    assert not launcher.is_session_running(Path("/fake/herdr"), "quadterm", env={})

    monkeypatch.setattr(
        launcher,
        "_run_herdr",
        lambda *a, **kw: subprocess.CompletedProcess(
            a[1], 0, stdout="status: running\nsocket: /tmp/x.sock\n", stderr=""
        ),
    )
    assert launcher.is_session_running(Path("/fake/herdr"), "quadterm", env={})


def test_setup_four_panes_reuses_restored_four_pane_layout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    cfg = config.load_config(cwd=tmp_path, copilot_available=True)
    calls: list[list[str]] = []

    def fake_run(herdr_bin: Path, args: list[str], *, env, check=True, timeout=30.0):
        calls.append(args)
        out = json.dumps(
            {
                "result": {
                    "panes": [
                        {"pane_id": "w1:p1"},
                        {"pane_id": "w1:p2"},
                        {"pane_id": "w1:p3"},
                        {"pane_id": "w1:p4"},
                    ]
                }
            }
        )
        return subprocess.CompletedProcess([str(herdr_bin), *args], 0, stdout=out, stderr="")

    monkeypatch.setattr(launcher, "_run_herdr", fake_run)
    pane_ids = launcher._setup_four_panes(Path("/fake/herdr"), "quadterm", cfg, env={})
    assert pane_ids == ("w1:p1", "w1:p2", "w1:p3", "w1:p4")
    assert not any("split" in c for c in calls)


def test_run_herdr_forces_utf8_decoding(monkeypatch: pytest.MonkeyPatch):
    captured: dict[str, object] = {}

    def fake_subprocess_run(cmd, **kwargs):
        captured.update(kwargs)
        return subprocess.CompletedProcess(cmd, 0, stdout='{"ok": true}', stderr="")

    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)
    launcher._run_herdr(Path("/fake/herdr"), ["pane", "list"], env={})
    assert captured["encoding"] == "utf-8"
    assert captured["errors"] == "replace"


def test_cli_stop_works_even_with_invalid_quadterm_toml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from quadterm_herdr import cli

    (tmp_path / "quadterm.toml").write_text("not = [valid toml", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "ensure_herdr_config", lambda: tmp_path / "herdr-config.toml")
    monkeypatch.setattr(cli, "ensure_herdr_binary", lambda **kw: Path("/fake/herdr"))
    monkeypatch.setattr(cli, "stop_session", lambda *a, **kw: True)
    assert cli.main(["--stop"]) == 0


def test_start_headless_server_fails_fast_on_immediate_exit(monkeypatch: pytest.MonkeyPatch):
    class DeadProc:
        def poll(self):
            return 2

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: DeadProc())
    monkeypatch.setattr(launcher, "is_session_running", lambda *a, **kw: False)
    monkeypatch.setattr(launcher.time, "sleep", lambda *_: pytest.fail("waited after server exit"))
    with pytest.raises(launcher.LaunchError, match="exited immediately with code 2"):
        launcher._start_headless_server(Path("/fake/herdr"), "quadterm", env={})


@pytest.mark.parametrize(
    ("running", "cwd_overridden", "expect_delete"),
    [
        (False, True, True),
        (False, False, False),
        (True, True, False),
    ],
)
def test_cwd_override_resets_only_stopped_session_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    running: bool,
    cwd_overridden: bool,
    expect_delete: bool,
):
    target = tmp_path / "target"
    target.mkdir()
    cfg = config.load_config(
        cwd=tmp_path,
        cwd_override=target if cwd_overridden else None,
        copilot_available=False,
    )
    events: list[str] = []

    monkeypatch.setattr(launcher, "is_session_running", lambda *a, **kw: running)
    monkeypatch.setattr(launcher, "delete_session", lambda *a, **kw: events.append("delete"))
    monkeypatch.setattr(launcher, "_start_headless_server", lambda *a, **kw: events.append("start"))
    replace_flags: list[bool] = []

    def fake_setup(*a, **kw):
        events.append("setup")
        replace_flags.append(bool(kw.get("replace_existing")))

    monkeypatch.setattr(launcher, "_setup_four_panes", fake_setup)

    rc = launcher.launch_quadterm(
        herdr_bin=tmp_path / "herdr",
        herdr_config_path=tmp_path / "herdr.toml",
        config=cfg,
        cwd_overridden=cwd_overridden,
        session="quadterm",
        no_attach=True,
    )

    assert rc == 0
    if expect_delete:
        assert events == ["delete", "start", "setup"]
        assert replace_flags == [True]
    elif not running:
        assert events == ["start", "setup"]
        assert replace_flags == [False]
    else:
        assert events == []
        assert replace_flags == []


def test_setup_four_panes_replaces_restored_panes_when_requested(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    target = tmp_path / "target"
    target.mkdir()
    cfg = config.load_config(cwd=tmp_path, cwd_override=target, copilot_available=False)
    panes = ["w0:p1", "w0:p2"]
    closed: list[str] = []
    created_cwds: list[str] = []
    next_id = 1

    def fake_run(_binary, args, **kwargs):
        nonlocal next_id
        _, _, group, action, *rest = args
        if (group, action) == ("pane", "list"):
            result = {"panes": [{"pane_id": pid} for pid in panes]}
        elif (group, action) == ("pane", "close"):
            closed.append(rest[0])
            panes.remove(rest[0])
            result = {}
        elif (group, action) == ("workspace", "create"):
            created_cwds.append(rest[rest.index("--cwd") + 1])
            pid = f"w1:p{next_id}"
            next_id += 1
            panes.append(pid)
            result = {"root_pane": {"pane_id": pid}}
        elif (group, action) == ("pane", "split"):
            created_cwds.append(rest[rest.index("--cwd") + 1])
            pid = f"w1:p{next_id}"
            next_id += 1
            panes.append(pid)
            result = {"pane": {"pane_id": pid}}
        else:
            result = {}
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"result": result}))

    monkeypatch.setattr(launcher, "_run_herdr", fake_run)

    pane_ids = launcher._setup_four_panes(
        Path("/fake/herdr"), "default", cfg, env={}, replace_existing=True
    )

    assert closed == ["w0:p1", "w0:p2"]
    assert pane_ids == ("w1:p1", "w1:p2", "w1:p3", "w1:p4")
    assert created_cwds == [str(target.resolve())] * 4


def test_close_existing_panes_retries_parent_after_linked_worktree_closes(
    monkeypatch: pytest.MonkeyPatch,
):
    panes = ["w_parent:p1", "w_child:p1"]
    closed: list[str] = []

    def fake_run(_binary, args, **kwargs):
        pane_id = args[-1]
        if pane_id == "w_parent:p1" and "w_child:p1" in panes:
            raise launcher.LaunchError("confirmation required for worktree group")
        panes.remove(pane_id)
        closed.append(pane_id)
        return subprocess.CompletedProcess(args, 0, stdout="{}", stderr="")

    monkeypatch.setattr(launcher, "_run_herdr", fake_run)

    launcher._close_existing_panes(
        Path("/fake/herdr"),
        "default",
        [{"pane_id": "w_parent:p1"}, {"pane_id": "w_child:p1"}],
        env={},
    )

    assert closed == ["w_child:p1", "w_parent:p1"]


def test_close_existing_panes_raises_when_no_progress(monkeypatch: pytest.MonkeyPatch):
    def fake_run(_binary, args, **kwargs):
        raise launcher.LaunchError("pane close refused")

    monkeypatch.setattr(launcher, "_run_herdr", fake_run)

    with pytest.raises(launcher.LaunchError, match="pane close refused"):
        launcher._close_existing_panes(
            Path("/fake/herdr"),
            "default",
            [{"pane_id": "w0:p1"}],
            env={},
        )
