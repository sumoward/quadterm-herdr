"""Configuration loader for quadterm.toml (shared format with quadterm)."""

from __future__ import annotations

import os
import shlex
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

PANE_COUNT = 4
DEFAULT_COMMAND = "copilot"


class ConfigError(RuntimeError):
    """Raised when quadterm.toml cannot be read or is invalid."""


@dataclass(frozen=True)
class PaneSpec:
    name: str
    command: str
    cwd: Path
    uses_shell_fallback: bool = False


@dataclass(frozen=True)
class QuadtermConfig:
    panes: tuple[PaneSpec, PaneSpec, PaneSpec, PaneSpec]
    config_path: Path | None
    copilot_available: bool
    warnings: tuple[str, ...] = ()


def user_config_dir() -> Path:
    """Return the shared user config directory for quadterm.toml."""
    if os.name == "nt":
        app_data = os.environ.get("APPDATA")
        if app_data:
            return Path(app_data) / "quadterm"
        return Path.home() / "AppData" / "Roaming" / "quadterm"

    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config:
        return Path(xdg_config).expanduser() / "quadterm"
    return Path.home() / ".config" / "quadterm"


def find_config_path(
    explicit: str | Path | None = None,
    cwd: Path | None = None,
) -> Path | None:
    """Find quadterm.toml: explicit/--config, QUADTERM_CONFIG, ./quadterm.toml, then user config."""
    if explicit is not None:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise ConfigError(f"Config file not found: {path}")
        return path.resolve()

    env_path = os.environ.get("QUADTERM_CONFIG")
    if env_path:
        path = Path(env_path).expanduser()
        if not path.is_file():
            raise ConfigError(f"QUADTERM_CONFIG points to missing file: {path}")
        return path.resolve()

    base_cwd = (cwd if cwd is not None else Path.cwd()).resolve()
    local_candidate = base_cwd / "quadterm.toml"
    if local_candidate.is_file():
        return local_candidate

    user_candidate = user_config_dir() / "quadterm.toml"
    if user_candidate.is_file():
        return user_candidate

    return None


def _is_bare_copilot_command(command: str) -> bool:
    """Return True if the command invokes bare `copilot` via PATH (not an explicit path)."""
    stripped = command.strip()
    if not stripped:
        return False
    try:
        tokens = shlex.split(stripped, posix=(os.name != "nt"))
    except ValueError:
        tokens = stripped.split()
    if not tokens:
        return False
    first = tokens[0]
    if "/" in first or "\\" in first:
        return False
    return first.lower() in {"copilot", "copilot.exe", "copilot.cmd"}


def _resolve_cwd(raw_cwd: Any, base_dir: Path, pane_index: int) -> Path:
    if raw_cwd is None or raw_cwd == "":
        return base_dir
    if not isinstance(raw_cwd, str):
        raise ConfigError(f"pane[{pane_index}].cwd must be a string")
    path = Path(raw_cwd).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    return path.resolve()


def _parse_pane_table(
    raw: dict[str, Any],
    index: int,
    base_dir: Path,
    *,
    copilot_available: bool,
    shell_only: bool,
) -> PaneSpec:
    if not isinstance(raw, dict):
        raise ConfigError(f"pane[{index}] must be a TOML table")

    raw_name = raw.get("name")
    if raw_name is None or (isinstance(raw_name, str) and not raw_name.strip()):
        name = f"pane-{index + 1}"
    elif isinstance(raw_name, str):
        name = raw_name.strip()
    else:
        raise ConfigError(f"pane[{index}].name must be a string")

    cwd = _resolve_cwd(raw.get("cwd"), base_dir, index)

    raw_cmd = raw.get("command")
    if raw_cmd is None:
        configured_cmd = DEFAULT_COMMAND
    elif isinstance(raw_cmd, str):
        configured_cmd = raw_cmd.strip() or DEFAULT_COMMAND
    else:
        raise ConfigError(f"pane[{index}].command must be a string")

    if shell_only:
        return PaneSpec(name=name, command="", cwd=cwd, uses_shell_fallback=True)

    if _is_bare_copilot_command(configured_cmd) and not copilot_available:
        return PaneSpec(name=name, command="", cwd=cwd, uses_shell_fallback=True)

    return PaneSpec(name=name, command=configured_cmd, cwd=cwd, uses_shell_fallback=False)


def load_config(
    explicit: str | Path | None = None,
    *,
    cwd: Path | None = None,
    shell_only: bool = False,
    copilot_available: bool | None = None,
) -> QuadtermConfig:
    """Load and normalize the 4-pane configuration from quadterm.toml or defaults."""
    base_cwd = (cwd if cwd is not None else Path.cwd()).resolve()
    config_path = find_config_path(explicit=explicit, cwd=base_cwd)

    has_copilot = (
        copilot_available
        if copilot_available is not None
        else shutil.which(DEFAULT_COMMAND) is not None
    )

    warnings: list[str] = []
    raw_panes: list[dict[str, Any]] = []
    base_dir = base_cwd

    if config_path is not None:
        base_dir = config_path.parent
        try:
            with config_path.open("rb") as fh:
                data = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"Failed to parse {config_path}: {exc}") from exc

        panes_field = data.get("pane", [])
        if not isinstance(panes_field, list):
            raise ConfigError(f"{config_path}: 'pane' must be an array of [[pane]] tables")
        if len(panes_field) > PANE_COUNT:
            warnings.append(
                f"{config_path} defines {len(panes_field)} panes; using the first {PANE_COUNT}."
            )
        raw_panes = panes_field[:PANE_COUNT]

    panes: list[PaneSpec] = []
    for idx in range(PANE_COUNT):
        entry = raw_panes[idx] if idx < len(raw_panes) else {}
        panes.append(
            _parse_pane_table(
                entry,
                idx,
                base_dir,
                copilot_available=has_copilot,
                shell_only=shell_only,
            )
        )

    return QuadtermConfig(
        panes=(panes[0], panes[1], panes[2], panes[3]),
        config_path=config_path,
        copilot_available=has_copilot,
        warnings=tuple(warnings),
    )
