"""Herdr server lifecycle, GitHub Copilot CLI hook setup, and 2x2 four-pane layout."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from quadterm_herdr.config import ConfigError, QuadtermConfig

DEFAULT_SESSION = "quadterm"
SERVER_READY_TIMEOUT_SECS = 15.0
SERVER_POLL_INTERVAL_SECS = 0.15


class LaunchError(RuntimeError):
    """Raised when Herdr server startup or pane layout fails."""


@contextmanager
def _herdr_process_errors(herdr_bin: Path):
    try:
        yield
    except OSError as exc:
        raise LaunchError(f"Could not execute Herdr at {herdr_bin}: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise LaunchError(str(exc)) from exc


@dataclass(frozen=True)
class CopilotHookResult:
    installed: bool
    message: str


def build_herdr_env(
    herdr_config_path: Path,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build subprocess env targeting our isolated Herdr config and clean socket state."""
    env = dict(base_env if base_env is not None else os.environ)
    if os.name == "nt":
        # Herdr uses the config directory's spelling in its named pipe names.
        for key in ("XDG_CONFIG_HOME", "APPDATA", "USERPROFILE", "HOME"):
            if env.get(key):
                env[key] = os.path.realpath(env[key])
    env["HERDR_CONFIG_PATH"] = str(herdr_config_path)
    # Clear inherited Herdr socket/pane vars so nested invocations target our named session.
    for key in (
        "HERDR_ENV",
        "HERDR_SOCKET_PATH",
        "HERDR_CLIENT_SOCKET_PATH",
        "HERDR_PANE_ID",
        "HERDR_TAB_ID",
        "HERDR_WORKSPACE_ID",
        "HERDR_SESSION",
    ):
        env.pop(key, None)
    shell = env.get("SHELL")
    if sys.platform == "darwin" and shell is not None:
        shell = shell.strip()
        if not shell or shutil.which(shell, path=env.get("PATH", "")) is None:
            env.pop("SHELL")
        else:
            env["SHELL"] = shell
    return env


def copilot_config_dir(env: dict[str, str] | None = None) -> Path:
    """Resolve the GitHub Copilot CLI config directory (COPILOT_HOME or ~/.copilot)."""
    source = env if env is not None else os.environ
    override = source.get("COPILOT_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".copilot"


def _run_herdr(
    herdr_bin: Path,
    args: list[str],
    *,
    env: dict[str, str],
    check: bool = True,
    timeout: float = 30.0,
) -> subprocess.CompletedProcess[str]:
    with _herdr_process_errors(herdr_bin):
        proc = subprocess.run(
            [str(herdr_bin), *args],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise LaunchError(f"herdr {' '.join(args)} failed (exit {proc.returncode}): {detail}")
    return proc


def _run_herdr_json(
    herdr_bin: Path,
    args: list[str],
    *,
    env: dict[str, str],
    timeout: float = 30.0,
) -> dict[str, Any]:
    proc = _run_herdr(herdr_bin, args, env=env, check=True, timeout=timeout)
    raw = proc.stdout.strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LaunchError(f"Unexpected non-JSON output from herdr {' '.join(args)}: {raw}") from exc
    if not isinstance(parsed, dict):
        return {"result": parsed}
    return parsed


def ensure_copilot_integration(
    herdr_bin: Path,
    *,
    env: dict[str, str],
    copilot_available: bool,
) -> CopilotHookResult:
    """Install Herdr's GitHub Copilot CLI hook when Copilot CLI is installed and initialized."""
    if not copilot_available:
        return CopilotHookResult(
            installed=False,
            message="GitHub Copilot CLI (`copilot`) not found on PATH; panes will use your shell.",
        )

    try:
        cdir = copilot_config_dir(env)
    except RuntimeError as exc:
        return CopilotHookResult(
            installed=False, message=f"Copilot config folder unavailable: {exc}"
        )
    if not cdir.is_dir():
        return CopilotHookResult(
            installed=False,
            message=(
                f"Copilot config directory not found at {cdir}; "
                "run `copilot` once to initialize it, then run `quadterm-herdr --setup-copilot`."
            ),
        )

    proc = _run_herdr(herdr_bin, ["integration", "install", "copilot"], env=env, check=False)
    if proc.returncode == 0:
        return CopilotHookResult(
            installed=True,
            message="GitHub Copilot CLI Herdr integration hook is installed.",
        )
    detail = (proc.stderr or proc.stdout or "").strip()
    return CopilotHookResult(
        installed=False,
        message=f"Could not install Copilot integration hook: {detail}",
    )


def is_session_running(herdr_bin: Path, session: str, *, env: dict[str, str]) -> bool:
    """Return True if the named Herdr session server is accepting requests."""
    proc = _run_herdr(
        herdr_bin,
        ["--session", session, "status", "server"],
        env=env,
        check=False,
        timeout=5.0,
    )
    if proc.returncode != 0:
        return False
    for line in proc.stdout.splitlines():
        stripped = line.strip().lower()
        if stripped.startswith("status:"):
            return stripped == "status: running"
    return False


def stop_session(herdr_bin: Path, session: str, *, env: dict[str, str]) -> bool:
    """Stop a running Herdr session. Returns True if a running session was stopped."""
    if not is_session_running(herdr_bin, session, env=env):
        return False
    _run_herdr(herdr_bin, ["session", "stop", session], env=env, check=True, timeout=15.0)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if not is_session_running(herdr_bin, session, env=env):
            return True
        time.sleep(0.1)
    return True


def delete_session(herdr_bin: Path, session: str, *, env: dict[str, str]) -> None:
    """Delete persisted state for a stopped Herdr session if present."""
    _run_herdr(herdr_bin, ["session", "delete", session], env=env, check=False, timeout=15.0)


def _start_headless_server(herdr_bin: Path, session: str, *, env: dict[str, str]) -> None:
    kwargs: dict[str, Any] = {
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "nt":
        # Not CREATE_NEW_PROCESS_GROUP: it disables Ctrl+C, and every pane inherits that.
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0)
    else:
        kwargs["start_new_session"] = True

    with _herdr_process_errors(herdr_bin):
        proc = subprocess.Popen([str(herdr_bin), "--session", session, "server"], **kwargs)

    deadline = time.monotonic() + SERVER_READY_TIMEOUT_SECS
    while time.monotonic() < deadline:
        if is_session_running(herdr_bin, session, env=env):
            return
        exit_code = proc.poll()
        if exit_code is not None:
            # One final check in case the launcher daemonized cleanly before exiting 0.
            if is_session_running(herdr_bin, session, env=env):
                return
            raise LaunchError(
                f"Herdr server (session '{session}') exited immediately with code {exit_code}."
            )
        time.sleep(SERVER_POLL_INTERVAL_SECS)
    raise LaunchError(f"Timed out waiting for Herdr server (session '{session}') to become ready.")


def _extract_pane_id(payload: dict[str, Any], *, keys: tuple[str, ...]) -> str:
    node: Any = payload.get("result", payload)
    for key in keys:
        if isinstance(node, dict) and key in node:
            node = node[key]
    if isinstance(node, str) and node:
        return node
    raise LaunchError(f"Could not extract pane_id from Herdr response: {payload}")


def _list_panes(herdr_bin: Path, session: str, *, env: dict[str, str]) -> list[dict[str, Any]]:
    data = _run_herdr_json(herdr_bin, ["--session", session, "pane", "list"], env=env)
    result = data.get("result", data)
    if isinstance(result, dict):
        panes = result.get("panes", [])
    elif isinstance(result, list):
        panes = result
    else:
        panes = []
    return [p for p in panes if isinstance(p, dict)]


def _close_existing_panes(
    herdr_bin: Path,
    session: str,
    existing: list[dict[str, Any]],
    *,
    env: dict[str, str],
) -> None:
    pending = [_extract_pane_id(pane, keys=("pane_id",)) for pane in existing]
    while pending:
        remaining: list[str] = []
        last_error: LaunchError | None = None
        for pane_id in pending:
            try:
                _run_herdr(herdr_bin, ["--session", session, "pane", "close", pane_id], env=env)
            except LaunchError as exc:
                remaining.append(pane_id)
                last_error = exc
        if len(remaining) == len(pending):
            assert last_error is not None
            raise last_error
        pending = remaining


def _setup_four_panes(
    herdr_bin: Path,
    session: str,
    config: QuadtermConfig,
    *,
    env: dict[str, str],
    replace_existing: bool = False,
) -> tuple[str, ...]:
    """Keep a restored layout or create and configure a new 2x2 grid."""
    existing = _list_panes(herdr_bin, session, env=env)
    if existing:
        if not replace_existing:
            return tuple(_extract_pane_id(pane, keys=("pane_id",)) for pane in existing[:4])
        _close_existing_panes(herdr_bin, session, existing, env=env)

    created_panes: list[str] = []
    try:
        return _create_four_panes(herdr_bin, session, config, created_panes, env=env)
    except (LaunchError, KeyboardInterrupt):
        try:
            for pane_id in reversed(created_panes):
                _run_herdr(herdr_bin, ["--session", session, "pane", "close", pane_id], env=env)
        except LaunchError as error:
            print(f"Warning: could not roll back pane setup: {error}", file=sys.stderr)
        raise


def _create_four_panes(
    herdr_bin: Path,
    session: str,
    config: QuadtermConfig,
    created_panes: list[str],
    *,
    env: dict[str, str],
) -> tuple[str, str, str, str]:
    p0_spec, p1_spec, p2_spec, p3_spec = config.panes
    ws_resp = _run_herdr_json(
        herdr_bin,
        [
            "--session",
            session,
            "workspace",
            "create",
            "--cwd",
            str(p0_spec.cwd),
            "--label",
            session,
            "--focus",
        ],
        env=env,
    )
    p0_id = _extract_pane_id(ws_resp, keys=("root_pane", "pane_id"))
    created_panes.append(p0_id)

    # Top-right: split top-left right
    p1_resp = _run_herdr_json(
        herdr_bin,
        [
            "--session",
            session,
            "pane",
            "split",
            p0_id,
            "--direction",
            "right",
            "--ratio",
            "0.5",
            "--cwd",
            str(p1_spec.cwd),
            "--no-focus",
        ],
        env=env,
    )
    p1_id = _extract_pane_id(p1_resp, keys=("pane", "pane_id"))
    created_panes.append(p1_id)

    # Bottom-left: split top-left down
    p2_resp = _run_herdr_json(
        herdr_bin,
        [
            "--session",
            session,
            "pane",
            "split",
            p0_id,
            "--direction",
            "down",
            "--ratio",
            "0.5",
            "--cwd",
            str(p2_spec.cwd),
            "--no-focus",
        ],
        env=env,
    )
    p2_id = _extract_pane_id(p2_resp, keys=("pane", "pane_id"))
    created_panes.append(p2_id)

    # Bottom-right: split top-right down
    p3_resp = _run_herdr_json(
        herdr_bin,
        [
            "--session",
            session,
            "pane",
            "split",
            p1_id,
            "--direction",
            "down",
            "--ratio",
            "0.5",
            "--cwd",
            str(p3_spec.cwd),
            "--no-focus",
        ],
        env=env,
    )
    p3_id = _extract_pane_id(p3_resp, keys=("pane", "pane_id"))
    created_panes.append(p3_id)

    pane_ids = (p0_id, p1_id, p2_id, p3_id)
    for pane_id, spec in zip(pane_ids, config.panes, strict=True):
        _run_herdr(
            herdr_bin,
            ["--session", session, "pane", "rename", pane_id, spec.name],
            env=env,
            check=False,
        )
        if spec.command:
            _run_herdr(
                herdr_bin,
                ["--session", session, "pane", "run", pane_id, spec.command],
                env=env,
                check=True,
            )

    return pane_ids


def _validate_startup_directories(config: QuadtermConfig, *, cwd_overridden: bool) -> None:
    for idx, pane in enumerate(config.panes, start=1):
        label = "--cwd" if cwd_overridden else f"pane {idx} cwd"
        try:
            is_directory = pane.cwd.is_dir()
        except OSError as exc:
            raise ConfigError(f"{label}: cannot check directory {pane.cwd}: {exc}") from exc
        if not is_directory:
            raise ConfigError(f"{label}: not an existing directory: {pane.cwd}")


def launch_quadterm(
    *,
    herdr_bin: Path,
    herdr_config_path: Path,
    config: QuadtermConfig,
    cwd_overridden: bool = False,
    session: str = DEFAULT_SESSION,
    fresh: bool = False,
    no_attach: bool = False,
    install_copilot_hook: bool = True,
    status_stream=None,
) -> int:
    """Start (or reattach to) the 4-pane Herdr session and return the exit code."""
    stream = status_stream if status_stream is not None else sys.stderr
    env = build_herdr_env(herdr_config_path)

    for warning in config.warnings:
        print(f"Warning: {warning}", file=stream)

    running = is_session_running(herdr_bin, session, env=env)
    if fresh or not running:
        _validate_startup_directories(config, cwd_overridden=cwd_overridden)

    if install_copilot_hook and config.copilot_available:
        hook_result = ensure_copilot_integration(
            herdr_bin,
            env=env,
            copilot_available=config.copilot_available,
        )
        if not hook_result.installed:
            print(f"Note: {hook_result.message}", file=stream)

    if fresh:
        if running:
            stop_session(herdr_bin, session, env=env)
            running = False
        delete_session(herdr_bin, session, env=env)
    elif not running and cwd_overridden:
        delete_session(herdr_bin, session, env=env)

    if not running:
        _start_headless_server(herdr_bin, session, env=env)
        try:
            _setup_four_panes(
                herdr_bin,
                session,
                config,
                env=env,
                replace_existing=fresh or cwd_overridden,
            )
        except (LaunchError, KeyboardInterrupt):
            try:
                stop_session(herdr_bin, session, env=env)
            except LaunchError as error:
                print(f"Warning: could not stop session '{session}': {error}", file=stream)
            raise

    if no_attach:
        return 0

    with _herdr_process_errors(herdr_bin):
        proc = subprocess.run([str(herdr_bin), "--session", session], env=env)
    return int(proc.returncode)
