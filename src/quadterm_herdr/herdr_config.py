"""Isolated Herdr configuration generator (dark Financial Times palette, Copilot-ready)."""

from __future__ import annotations

import os
from pathlib import Path

HERDR_CONFIG_TEMPLATE = """\
# Managed by quadterm-herdr (passed via HERDR_CONFIG_PATH so your own
# ~/.config/herdr/config.toml stays untouched).
onboarding = false

[ui]
pane_borders = "always"
pane_outer_borders = true
status_indicators = "symbols"
window_title = "quadterm-herdr: {workspace}"

[session]
resume_agents_on_restore = true

# Financial Times dark-mode palette (ink, salmon paper, claret, teal)
[theme]
name = "terminal"

[theme.custom]
panel_bg = "#1c1917"
sidebar_bg = "#141210"
active_row_bg = "#2b2521"
selection_bg = "#3d332d"
surface0 = "#26211e"
surface1 = "#352e29"
surface_dim = "#171412"
overlay0 = "#7a6f66"
overlay1 = "#9e9084"
text = "#fff1e5"
subtext0 = "#d4c3b4"
accent = "#f2dfce"
red = "#990f3d"
teal = "#0d7680"
blue = "#0d7680"
green = "#0f9960"
yellow = "#ff8833"
peach = "#f2dfce"
mauve = "#990f3d"
"""


def wrapper_config_dir() -> Path:
    """Return the per-user directory where quadterm-herdr stores its generated Herdr config."""
    override = os.environ.get("QUADTERM_HERDR_STATE_DIR")
    if override:
        return Path(override).expanduser()

    if os.name == "nt":
        app_data = os.environ.get("APPDATA")
        if app_data:
            return Path(app_data) / "quadterm-herdr"
        return Path.home() / "AppData" / "Roaming" / "quadterm-herdr"

    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config:
        return Path(xdg_config).expanduser() / "quadterm-herdr"
    return Path.home() / ".config" / "quadterm-herdr"


def generated_config_path(config_dir: Path | None = None) -> Path:
    root = config_dir if config_dir is not None else wrapper_config_dir()
    return root / "herdr-config.toml"


def ensure_herdr_config(config_dir: Path | None = None, *, overwrite: bool = False) -> Path:
    """Ensure the isolated FT-themed Herdr config file exists and return its path."""
    path = generated_config_path(config_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    if overwrite or not path.exists():
        path.write_text(HERDR_CONFIG_TEMPLATE, encoding="utf-8")
    return path
