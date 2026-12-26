# quadterm-herdr

Pip-installable Python wrapper around [Herdr](https://github.com/herdrdev/herdr) (v0.9.5, Apache-2.0) that launches a four-pane (2x2) terminal workspace preconfigured for **GitHub Copilot CLI** as its sole connector, styled with a dark Financial Times palette.

Shares the same `quadterm.toml` config format and command-line shape as `quadterm` so switching between the pure-Python four-pane terminal and Herdr is trivial.

## Install

From a built wheel (until published to PyPI):

```bash
pip install dist/quadterm_herdr-0.1.0-py3-none-any.whl
```

Or from source:

```bash
pip install .
```

## Quick start

```bash
quadterm-herdr
```

On first run, `quadterm-herdr`:

1. Downloads the official unmodified Herdr `v0.9.5` binary for your platform (`linux-x86_64`, `linux-aarch64`, `macos-x86_64`, `macos-aarch64`, or `windows-x86_64.zip` with Microsoft's app-local ConPTY runtime), verifies its SHA-256 checksum, and caches it locally.
2. Generates an isolated Herdr config (via `HERDR_CONFIG_PATH`, leaving your existing `~/.config/herdr/config.toml` untouched) with a dark Financial Times theme and onboarding disabled.
3. Installs Herdr's GitHub Copilot CLI session hook (`herdr integration install copilot`) when `copilot` and `~/.copilot` (or `COPILOT_HOME`) are present. No other agent integrations are touched.
4. Opens a 2x2 four-pane Herdr session (`quadterm`), running `copilot` in each pane or falling back automatically to your default shell (`$SHELL` on Linux/macOS, `pwsh.exe` / `powershell.exe` on Windows) when `copilot` is not installed.

Detach with `Ctrl+b q` and reattach anytime by running `quadterm-herdr` again.

## Configuration (`quadterm.toml`)

`quadterm-herdr` looks for `quadterm.toml` in:

1. `--config PATH` (or `QUADTERM_CONFIG` environment variable)
2. `./quadterm.toml` in the current working directory
3. User config directory:
   - Linux / macOS: `~/.config/quadterm/quadterm.toml` (or `$XDG_CONFIG_HOME/quadterm/quadterm.toml`)
   - Windows: `%APPDATA%\quadterm\quadterm.toml`

Example `quadterm.toml`:

```toml
[[pane]]
name = "pane-1"
command = "copilot"
cwd = "."

[[pane]]
name = "pane-2"
command = "copilot"
cwd = "."

[[pane]]
name = "pane-3"
command = "copilot"
cwd = "."

[[pane]]
name = "pane-4"
command = "copilot"
cwd = "."
```

If fewer than 4 `[[pane]]` entries are defined, the remaining panes use defaults (`name = "pane-N"`, `command = "copilot"`, `cwd = "."`). When `command` is `"copilot"` (or omitted) and `copilot` is not on `PATH`, the pane falls back cleanly to your default shell.

## CLI options

```text
quadterm-herdr                  Launch or reattach to the 4-pane Herdr session
quadterm-herdr --fresh          Stop existing session and recreate all 4 panes
quadterm-herdr --session NAME   Use a custom Herdr session name (default: quadterm)
quadterm-herdr --config PATH    Use a specific quadterm.toml file
quadterm-herdr --shell-only     Start plain shells in all 4 panes (skip copilot)
quadterm-herdr --no-attach      Create/layout the 4 panes without attaching
quadterm-herdr --herdr-bin PATH Use a specific Herdr binary instead of cached v0.9.5
quadterm-herdr --setup-copilot  Install Herdr's GitHub Copilot CLI hook and exit
quadterm-herdr --doctor         Show platform, Herdr binary, Copilot CLI, and config status
quadterm-herdr --print-config   Print resolved 4-pane layout and Herdr config path
quadterm-herdr --stop           Stop the running quadterm Herdr session
quadterm-herdr --version        Print quadterm-herdr and pinned Herdr versions
```

## Windows & Linux support

- **Linux (`x86_64`, `aarch64`)** and **WSL**: downloads the native Linux Herdr binary into `~/.cache/quadterm-herdr/herdr/0.9.5/`.
- **Windows (`x86_64`)**: downloads `herdr-windows-x86_64.zip` into `%LOCALAPPDATA%\quadterm-herdr\Cache\herdr\0.9.5\windows-x86_64\`, preserving Herdr's bundled ConPTY runtime alongside `herdr.exe`. Works in Windows Terminal and PowerShell. Note: Herdr's Windows binary is unsigned (SmartScreen may prompt on first run) and Windows ARM64 is not currently shipped by upstream Herdr.
- **macOS (`x86_64`, `aarch64`)**: supported via upstream Herdr binaries as well.

## Building & publishing to PyPI

Nothing is published to PyPI automatically. When ready to publish:

```bash
python -m pip install --upgrade build twine
python -m build
twine check dist/*
# Test on TestPyPI first (optional):
twine upload --repository testpypi dist/*
# Publish to PyPI (requires explicit approval and PyPI token):
twine upload dist/*
```

## Credits & License

Licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for attribution.

`quadterm-herdr` wraps [Herdr](https://github.com/herdrdev/herdr) by the Herdr authors (Apache-2.0). Herdr is not affiliated with or endorsed by this project.
