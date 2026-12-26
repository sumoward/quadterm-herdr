"""CLI diagnostics for Herdr availability and execution failures."""

from __future__ import annotations

import runpy
import subprocess
import sys
from pathlib import Path
from urllib.error import URLError

import pytest

from quadterm_herdr import binary, cli, launcher


@pytest.fixture(autouse=True)
def isolate_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("QUADTERM_HERDR_BIN", raising=False)
    monkeypatch.delenv("QUADTERM_CONFIG", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("QUADTERM_HERDR_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("QUADTERM_HERDR_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(binary.platform, "system", lambda: "Windows")
    monkeypatch.setattr(binary.platform, "machine", lambda: "AMD64")


def assert_fallback(stderr: str) -> None:
    assert "pure-Python sumoward/quadterm" in stderr
    assert "https://github.com/sumoward/quadterm" in stderr
    assert "pip install git+https://github.com/sumoward/quadterm.git" in stderr
    assert "same quadterm.toml" in stderr


def test_module_entrypoint_shows_help(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["quadterm_herdr", "--help"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("quadterm_herdr", run_name="__main__")
    assert exc.value.code == 0
    assert "usage: quadterm-herdr" in capsys.readouterr().out


@pytest.mark.parametrize("args", [[], ["--doctor"]])
def test_unsupported_windows_arch_suggests_fallback(monkeypatch, capsys, args):
    monkeypatch.setattr(binary.platform, "machine", lambda: "ARM64")
    assert cli.main(args) == (0 if args else 1)
    captured = capsys.readouterr()
    assert "No prebuilt Herdr" in captured.out + captured.err
    assert_fallback(captured.err)


def test_doctor_does_not_download_or_suggest_fallback_for_empty_cache(monkeypatch, capsys):
    monkeypatch.setattr(binary, "_download_url", lambda *_: pytest.fail("unexpected download"))
    assert cli.main(["--doctor"]) == 0
    captured = capsys.readouterr()
    assert "windows-x86_64 (supported)" in captured.out
    assert "not yet cached" in captured.out
    assert "not generated" in captured.out
    assert captured.err == ""
    assert not Path("state").exists()


def test_home_unavailable_reports_config_path_error(monkeypatch, capsys):
    def missing_home():
        raise RuntimeError("Could not determine home directory.")

    for name in ("HOME", "APPDATA", "XDG_CONFIG_HOME", "QUADTERM_HERDR_STATE_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Path, "home", missing_home)

    assert cli.main(["--no-attach"]) == 1
    assert "Could not resolve generated Herdr config path" in capsys.readouterr().err


def test_doctor_reports_bundled_binary_without_downloading(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(binary, "__file__", str(tmp_path / "binary.py"))
    exe = tmp_path / "_bundled" / "windows-x86_64" / "herdr.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    monkeypatch.setattr(binary, "_download_url", lambda *_: pytest.fail("unexpected download"))

    def is_running(herdr_bin, session, *, env):
        assert herdr_bin == exe
        return False

    monkeypatch.setattr(cli, "is_session_running", is_running)
    assert cli.main(["--doctor"]) == 0
    captured = capsys.readouterr()
    assert f"herdr binary:   {exe}" in captured.out
    assert captured.err == ""


@pytest.mark.parametrize("doctor", [False, True])
@pytest.mark.parametrize("location", ["explicit", "cache directory", "cached executable"])
def test_inaccessible_herdr_path_suggests_fallback(tmp_path, monkeypatch, capsys, doctor, location):
    args = ["--doctor"] if doctor else ["--no-attach"]
    install_dir = tmp_path / "cache" / "herdr" / binary.HERDR_VERSION / "windows-x86_64"
    if location == "explicit":
        path = tmp_path / "herdr.exe"
        args.extend(["--herdr-bin", str(path)])
        method = "resolve"
    elif location == "cache directory":
        path = install_dir
        method = "is_dir"
    else:
        install_dir.mkdir(parents=True)
        path = install_dir / "herdr.exe"
        method = "is_file"

    original = getattr(Path, method)

    def deny_access(self, *args, **kwargs):
        if self == path:
            raise PermissionError(f"Access denied: {path}")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, method, deny_access)
    monkeypatch.setattr(binary, "_download_url", lambda *_: pytest.fail("unexpected download"))
    assert cli.main(args) == (0 if doctor else 1)
    captured = capsys.readouterr()
    assert f"Access denied: {path}" in captured.out + captured.err
    assert "not yet cached" not in captured.out
    assert_fallback(captured.err)


@pytest.mark.parametrize("error", [URLError("network unavailable"), PermissionError("denied")])
def test_download_failure_suggests_fallback(monkeypatch, capsys, error):
    def fail_download(*args):
        raise error

    monkeypatch.setattr(binary, "_download_url", fail_download)
    assert cli.main(["--no-attach"]) == 1
    stderr = capsys.readouterr().err
    assert "Could not download or install herdr-windows-x86_64.zip" in stderr
    assert str(error) in stderr
    assert_fallback(stderr)


def test_checksum_mismatch_suggests_fallback(monkeypatch, capsys):
    monkeypatch.setattr(binary, "_download_url", lambda url, dest: dest.write_bytes(b"bad"))
    assert cli.main([]) == 1
    stderr = capsys.readouterr().err
    assert "SHA-256 mismatch for herdr-windows-x86_64.zip" in stderr
    assert_fallback(stderr)


@pytest.mark.parametrize("operation", ["status", "server", "attach"])
def test_windows_execution_block_suggests_fallback(tmp_path, monkeypatch, capsys, operation):
    exe = tmp_path / "herdr.exe"
    exe.touch()

    def blocked(*args, **kwargs):
        raise PermissionError("[WinError 1260] This program is blocked by group policy")

    cli_args = ["--herdr-bin", str(exe), "--no-copilot-hook"]
    if operation == "status":
        cli_args.append("--doctor")
        monkeypatch.setattr(subprocess, "run", blocked)
    else:
        running = operation == "attach"
        monkeypatch.setattr(launcher, "is_session_running", lambda *a, **kw: running)
        if running:
            monkeypatch.setattr(subprocess, "run", blocked)
        else:
            monkeypatch.setattr(subprocess, "Popen", blocked)

    assert cli.main(cli_args) == 1
    stderr = capsys.readouterr().err
    assert f"Could not execute Herdr at {exe}" in stderr
    assert "[WinError 1260] This program is blocked by group policy" in stderr
    assert "Traceback" not in stderr
    assert_fallback(stderr)


def test_attach_preserves_nonzero_exit_code_without_assuming_a_block(tmp_path, monkeypatch, capsys):
    exe = tmp_path / "herdr.exe"
    exe.touch()
    monkeypatch.setattr(launcher, "is_session_running", lambda *a, **kw: True)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1))

    assert cli.main(["--herdr-bin", str(exe), "--no-copilot-hook"]) == 1
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("use_flag", [False, True], ids=["pane-cwd", "cwd-flag"])
@pytest.mark.parametrize("mode", ["start", "fresh", "attach", "doctor"])
def test_only_starting_a_layout_requires_existing_cwd(
    tmp_path, monkeypatch, capsys, use_flag, mode
):
    exe = tmp_path / "herdr.exe"
    exe.touch()
    missing = tmp_path / "moved"
    args = ["--herdr-bin", str(exe), "--no-copilot-hook"]
    if use_flag:
        args.extend(["--cwd", str(missing)])
    else:
        (tmp_path / "quadterm.toml").write_text('[[pane]]\ncwd = "moved"\n', encoding="utf-8")
    if mode in ("fresh", "doctor"):
        args.append(f"--{mode}")

    running = mode != "start"
    monkeypatch.setattr(launcher, "is_session_running", lambda *a, **kw: running)
    monkeypatch.setattr(cli, "is_session_running", lambda *a, **kw: running)

    def unexpected_layout_change(*args, **kwargs):
        pytest.fail("invalid startup directory must not change the session")

    for name in ("_start_headless_server", "_setup_four_panes", "stop_session", "delete_session"):
        monkeypatch.setattr(launcher, name, unexpected_layout_change)

    def attach(cmd, **kwargs):
        assert mode == "attach"
        assert cmd == [str(exe.resolve()), "--session", "quadterm"]
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", attach)
    if mode in ("start", "fresh"):
        assert cli.main(args) == 1
        label = "--cwd" if use_flag else "pane 1 cwd"
        assert (
            capsys.readouterr().err
            == f"Error: {label}: not an existing directory: {missing.resolve()}\n"
        )
    else:
        assert cli.main(args) == 0
        assert not capsys.readouterr().err


def test_status_timeout_suggests_fallback(tmp_path, monkeypatch, capsys):
    exe = tmp_path / "herdr.exe"
    exe.touch()

    def time_out(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 5)

    monkeypatch.setattr(subprocess, "run", time_out)
    assert cli.main(["--doctor", "--herdr-bin", str(exe)]) == 1
    stderr = capsys.readouterr().err
    assert "timed out after 5 seconds" in stderr
    assert_fallback(stderr)


def test_toml_error_does_not_suggest_herdr_fallback(tmp_path, capsys):
    (tmp_path / "quadterm.toml").write_text("not = [valid toml", encoding="utf-8")
    assert cli.main([]) == 1
    stderr = capsys.readouterr().err
    assert "Failed to parse" in stderr
    assert "sumoward/quadterm" not in stderr


def test_init_config_cli_creates_and_warns_about_local_file(tmp_path, capsys):
    assert cli.main(["--init-config"]) == 0
    out1 = capsys.readouterr().out
    expected = (tmp_path / "config" / "quadterm" / "quadterm.toml").resolve()
    assert f"Created: {expected}" in out1
    assert expected.is_file()

    (tmp_path / "quadterm.toml").write_text('cwd = "."\n', encoding="utf-8")
    assert cli.main(["--init-config"]) == 0
    out2 = capsys.readouterr().out
    assert f"Already there, left unchanged: {expected}" in out2
    assert "quadterm.toml" in out2
    assert "Note: started from this folder" in out2


def test_print_config_respects_cwd_flag(tmp_path, capsys):
    target = tmp_path / "my-folder"
    target.mkdir()
    assert cli.main(["--print-config", "--cwd", str(target)]) == 0
    out = capsys.readouterr().out
    assert out.count(str(target.resolve())) == 4


def test_generated_config_write_failure_reports_clean_error(tmp_path, capsys):
    (tmp_path / "state").touch()
    assert cli.main([]) == 1
    stderr = capsys.readouterr().err
    assert "Could not write generated Herdr config" in stderr
    assert "Traceback" not in stderr
