"""Configuration loader for quadterm.toml (shared format with quadterm)."""

from __future__ import annotations

import os
import shlex
import shutil
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

PANE_COUNT = 4
DEFAULT_COMMAND = "copilot"
CONFIG_NAME = "quadterm.toml"

STARTER_CONFIG = """\
# quadterm settings. Remove the "#" at the start of a line to use it.
# In folders, ~ means your home folder. On Windows, put paths in 'single quotes'.

# Folder the panes open in (default: your home folder). Keep this above the first [[pane]].
# cwd = "~/projects"

# Panes fill the grid: top left, top right, bottom left, bottom right.
# Without a command a pane runs copilot, or your shell if copilot is not installed.
# A pane's own cwd wins over the one above.

[[pane]]
name = "pane-1"
# command = "copilot"
# cwd = "~/projects"

[[pane]]
name = "pane-2"
# command = "copilot"
# cwd = "~/projects"

[[pane]]
name = "pane-3"
# command = "copilot"
# cwd = "~/projects"

[[pane]]
name = "pane-4"
# command = "copilot"
# cwd = "~/projects"
"""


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


def user_config_path() -> Path:
    """Return the shared user quadterm.toml path."""
    return user_config_dir() / CONFIG_NAME


def default_opening_dir() -> Path:
    """Return the default opening folder for panes (the user's home folder)."""
    try:
        return Path.home().resolve()
    except RuntimeError:
        return Path.cwd().resolve()


def init_config() -> tuple[Path, bool]:
    """Write the starter quadterm.toml to the user config folder unless one already exists."""
    path = user_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as fh:
            fh.write(STARTER_CONFIG)
    except FileExistsError:
        created = False
    else:
        created = True
    # Microsoft Store Python redirects AppData; realpath gives the file an editor can open.
    return Path(os.path.realpath(path)), created


def _expand_user_path(value: str | Path, label: str) -> Path:
    try:
        return Path(value).expanduser()
    except RuntimeError as exc:
        raise ConfigError(f"{label}: cannot expand {str(value)!r}: {exc}") from exc


def find_config_path(
    explicit: str | Path | None = None,
    cwd: Path | None = None,
) -> Path | None:
    """Find quadterm.toml: explicit/--config, QUADTERM_CONFIG, ./quadterm.toml, then user config."""
    if explicit is not None:
        path = _expand_user_path(explicit, "--config")
        if not path.is_file():
            raise ConfigError(f"Config file not found: {path}")
        return path.resolve()

    env_path = os.environ.get("QUADTERM_CONFIG")
    if env_path:
        path = _expand_user_path(env_path, "QUADTERM_CONFIG")
        if not path.is_file():
            raise ConfigError(f"QUADTERM_CONFIG points to missing file: {path}")
        return path.resolve()

    base_cwd = (cwd if cwd is not None else Path.cwd()).resolve()
    local_candidate = base_cwd / CONFIG_NAME
    if local_candidate.is_file():
        return local_candidate

    try:
        user_candidate = user_config_path()
    except RuntimeError:
        return None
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
    if os.name == "nt" and len(first) >= 2 and first[0] in {"'", '"'} and first[-1] == first[0]:
        first = first[1:-1]
    if "/" in first or "\\" in first:
        return False
    return first.lower() in {"copilot", "copilot.exe", "copilot.cmd"}


def _resolve_cwd(
    raw_cwd: Any,
    base_dir: Path,
    default_dir: Path,
    field_label: str,
) -> Path:
    if raw_cwd is None:
        return default_dir
    if not isinstance(raw_cwd, str):
        raise ConfigError(f"{field_label} must be a string")
    stripped = raw_cwd.strip()
    if not stripped:
        return default_dir
    path = _expand_user_path(os.path.expandvars(stripped), field_label)
    if not path.is_absolute():
        path = base_dir / path
    try:
        return path.resolve()
    except (OSError, RuntimeError) as exc:
        raise ConfigError(f"{field_label}: cannot resolve {path}: {exc}") from exc


def _parse_pane_table(
    raw: dict[str, Any],
    index: int,
    base_dir: Path,
    default_dir: Path,
    *,
    copilot_available: bool,
    shell_only: bool,
) -> PaneSpec:
    if not isinstance(raw, dict):
        raise ConfigError(f"pane[{index}] must be a TOML table")

    unknown_pane_keys = set(raw) - {"name", "command", "cwd"}
    if unknown_pane_keys:
        raise ConfigError(
            f"pane[{index}]: unknown key {sorted(unknown_pane_keys)[0]!r} "
            "(allowed keys: name, command, cwd)"
        )

    raw_name = raw.get("name")
    if raw_name is None or (isinstance(raw_name, str) and not raw_name.strip()):
        name = f"pane-{index + 1}"
    elif isinstance(raw_name, str):
        name = raw_name.strip()
    else:
        raise ConfigError(f"pane[{index}].name must be a string")

    cwd = _resolve_cwd(raw.get("cwd"), base_dir, default_dir, f"pane[{index}].cwd")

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
    cwd_override: str | Path | None = None,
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
    relative_base = base_cwd
    default_dir = default_opening_dir()

    if config_path is not None:
        relative_base = config_path.parent
        try:
            data = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"Failed to parse {config_path}: {exc}") from exc

        unknown_top = set(data) - {"pane", "cwd"}
        if unknown_top:
            raise ConfigError(
                f"{config_path}: unknown setting {sorted(unknown_top)[0]!r} "
                "(allowed top-level settings: cwd, [[pane]])"
            )

        default_dir = _resolve_cwd(
            data.get("cwd"),
            relative_base,
            default_dir,
            f"{config_path}: cwd",
        )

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
                relative_base,
                default_dir,
                copilot_available=has_copilot,
                shell_only=shell_only,
            )
        )

    if cwd_override is not None:
        raw_override = str(cwd_override).strip()
        if not raw_override:
            raise ConfigError("--cwd must not be empty")
        override_path = _resolve_cwd(raw_override, base_cwd, default_dir, "--cwd")
        panes = [replace(pane, cwd=override_path) for pane in panes]

    for idx, pane in enumerate(panes, start=1):
        label = "--cwd" if cwd_override is not None else f"pane {idx} cwd"
        try:
            is_directory = pane.cwd.is_dir()
        except OSError as exc:
            raise ConfigError(f"{label}: cannot check directory {pane.cwd}: {exc}") from exc
        if not is_directory:
            raise ConfigError(f"{label}: not an existing directory: {pane.cwd}")

    return QuadtermConfig(
        panes=(panes[0], panes[1], panes[2], panes[3]),
        config_path=config_path,
        copilot_available=has_copilot,
        warnings=tuple(warnings),
    )
