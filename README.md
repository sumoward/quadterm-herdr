# quadterm-herdr

A four-pane terminal workspace built on [Herdr](https://github.com/herdrdev/herdr), with a dark Financial Times palette and optional **GitHub Copilot CLI** in every pane. If Copilot is absent, you get four interactive shells instead. Detach without closing your work and reattach to the same named session later.

Shares the `quadterm.toml` config format with the pure-Python `quadterm` terminal. The two packages have different command-line options; see `--help` for each.

## Install

Requires Python 3.10 or newer and an interactive terminal. **You do not need Rust or Cargo installed**: the wrapper uses a prebuilt Herdr executable.

### Windows (PowerShell)

```powershell
py -m pip install quadterm-herdr
py -m quadterm_herdr
```

`quadterm-herdr` on its own also works if Python's `Scripts` folder is on your `PATH`.

### Linux, macOS, and WSL

```bash
python3 -m venv ~/.venvs/quadterm-herdr
~/.venvs/quadterm-herdr/bin/pip install quadterm-herdr
~/.venvs/quadterm-herdr/bin/quadterm-herdr
```

On Debian/Ubuntu, if creating the virtual environment fails, install `python3-venv` first (`sudo apt install python3-venv`).

### Install from GitHub or a local checkout

If `quadterm-herdr` is not yet on PyPI or you want the latest development code:

```bash
python -m pip install git+https://github.com/sumoward/quadterm-herdr.git
```

Or from a local checkout or built wheel:

```bash
python -m pip install .
python -m pip install dist/quadterm_herdr-0.1.0-py3-none-any.whl
```

### Windows x86-64 wheel with Herdr bundled

If your machine cannot reach GitHub Releases, get the `py3-none-win_amd64` wheel from a successful `main` branch [`windows-wheel` run](https://github.com/sumoward/quadterm-herdr/actions/workflows/ci.yml?query=branch%3Amain+is%3Asuccess), or build it below. Copy the wheel to the Windows machine and install it from PowerShell:

```powershell
python -m pip install .\quadterm_herdr-0.1.0-py3-none-win_amd64.whl
```

It includes the official Herdr v0.9.5 executable, its ConPTY runtime, and the corresponding license and notices. The wrapper prefers bundled Herdr over the cache and does not download it on first run. `--herdr-bin`, `QUADTERM_HERDR_BIN`, and a binary found with `--use-system-herdr` still take precedence. The regular wheel and source distribution continue to download Herdr when no other executable is available. Bundling does not bypass Windows policies that block execution of the upstream binary.

For a completely offline install on Python 3.10, also bring a compatible `tomli` wheel and install with `--no-index --find-links .`. Python 3.11 and newer do not need that dependency.

To build the bundled wheel from a source checkout in PowerShell:

```powershell
python -m pip install build twine
$env:QUADTERM_HERDR_BUNDLE_PLATFORM = "windows-x86_64"
python -m build --wheel
Remove-Item Env:QUADTERM_HERDR_BUNDLE_PLATFORM
python -m twine check dist/*
```

On Bash, the build command is `QUADTERM_HERDR_BUNDLE_PLATFORM=windows-x86_64 python -m build --wheel`. The build verifies the official ZIP against the pinned SHA-256 digest before unpacking it. To build using a local copy of the official ZIP, set `QUADTERM_HERDR_BUNDLE_ARCHIVE` to its path; the same check applies.

## Quick start

```bash
quadterm-herdr
```

On first run, `quadterm-herdr`:

1. Resolves Herdr. If a bundled or cached binary is not available and you did not select a local executable, it downloads the official, unmodified [Herdr v0.9.5](https://github.com/herdrdev/herdr/releases/tag/v0.9.5) asset for your platform, verifies its SHA-256 checksum, and caches it locally.
2. Generates an isolated Herdr config (via `HERDR_CONFIG_PATH`, leaving your existing `~/.config/herdr/config.toml` untouched) with a dark Financial Times theme and onboarding disabled.
3. Installs Herdr's GitHub Copilot CLI session hook (`herdr integration install copilot`) when `copilot` and `~/.copilot` (or `COPILOT_HOME`) are present. No other agent integrations are touched.
4. Opens a 2x2 four-pane Herdr session (`quadterm`) in your home folder (`~` on Linux/macOS, `%USERPROFILE%` on Windows) by default, running `copilot` in each pane or falling back automatically to your default shell (`$SHELL` on Linux/macOS, `pwsh.exe` / `powershell.exe` on Windows) when `copilot` is not installed.

Detach with `Ctrl+b`, then `q`, and reattach by running `quadterm-herdr` again. Use `Ctrl+b` then `h`, `j`, `k`, or `l` to focus the pane to the left, below, above, or right, respectively. Use `Ctrl+b` then `z` to zoom a pane. See [Herdr's keyboard reference](https://herdr.dev/docs/keyboard/) for more.

To change the default opening folder permanently, run `quadterm-herdr --init-config`, open the printed `quadterm.toml`, and set top-level `cwd`; for a one-off launch, pass `--cwd DIR` (with `--fresh` if a session is already running). To start with plain shells even if Copilot is installed, run `quadterm-herdr --shell-only` for a new session, or `quadterm-herdr --shell-only --fresh` to replace the existing one.

## Configuration (`quadterm.toml`)

Run `quadterm-herdr --init-config` to create a commented starter `quadterm.toml` in your user config folder and print its path so you can open and edit it right away.

`quadterm-herdr` looks for `quadterm.toml` in:

1. The path passed to `--config PATH`.
2. The path in the `QUADTERM_CONFIG` environment variable.
3. `./quadterm.toml` in the current working directory.
4. User config directory:
   - Linux / macOS: `~/.config/quadterm/quadterm.toml` (or `$XDG_CONFIG_HOME/quadterm/quadterm.toml`)
   - Windows: `%APPDATA%\quadterm\quadterm.toml`

> A `quadterm.toml` in the current folder is loaded automatically if no explicit config is set, and its pane commands are executed. Inspect the file before launching in an unfamiliar folder.

Set top-level `cwd` above the first `[[pane]]` to change the default opening folder for all four panes (defaults to your home folder: `~` on Linux/macOS, your user folder `%USERPROFILE%` on Windows).

Each `[[pane]]` table describes one pane, in order: top left, top right, bottom left, bottom right. All fields are optional:

| Field | Meaning | Default |
| --- | --- | --- |
| `cwd` (top-level) | Opening folder for all four panes | Your home folder (`~` / `%USERPROFILE%`) |
| `name` | Pane title | `pane-N` |
| `command` | Command to run in the pane's shell | `copilot`, or an interactive shell if Copilot is not found |
| `cwd` (per-pane) | Working directory for this pane | Top-level `cwd`, or your home folder if neither is set |

`~` and environment variables (`$VAR` / `%VAR%`) are expanded in `cwd`. Relative `cwd` paths in `quadterm.toml` are resolved from the directory containing `quadterm.toml`; relative `--cwd` paths on the command line are resolved from your current directory. For literal Windows paths with backslashes, use single-quoted TOML strings (for example, `cwd = 'C:\Projects\example'`).

Example `quadterm.toml`:

```toml
# Opening folder for all panes (default: your home folder). Keep above the first [[pane]].
cwd = "~/projects"

[[pane]]
name = "Copilot"

[[pane]]
name = "Build"
command = "echo Ready to build"

[[pane]]
name = "Tests"
command = "echo Ready to test"
cwd = "~/projects/tests"

[[pane]]
name = "Notes"
command = "echo Ready for notes"
```

If fewer than four entries are defined, the remaining panes use defaults. Extra entries are ignored with a warning on launch. If `copilot` is not on `PATH`, panes configured to invoke it by name fall back to the default shell; other configured commands still run. Use `--print-config` to inspect the resolved layout. Run `--fresh` after editing the file or changing `--cwd` to apply changes to a session that already exists.

## CLI options

```text
quadterm-herdr                  Launch or reattach to the 4-pane Herdr session
quadterm-herdr --fresh          Stop existing session and recreate all 4 panes
quadterm-herdr --session NAME   Use a custom Herdr session name (default: quadterm)
quadterm-herdr --config PATH    Use a specific quadterm.toml file
quadterm-herdr --cwd DIR        Open all 4 panes in DIR (overrides quadterm.toml)
quadterm-herdr --init-config    Create a starter quadterm.toml in your user config folder and print its path
quadterm-herdr --shell-only     Start plain shells in all 4 panes (skip copilot)
quadterm-herdr --no-attach      Create/layout the 4 panes without attaching
quadterm-herdr --herdr-bin PATH Use a specific Herdr binary instead of bundled or cached Herdr
quadterm-herdr --use-system-herdr Prefer a herdr binary on PATH over bundled or cached Herdr
quadterm-herdr --no-copilot-hook Skip automatic Copilot hook installation
quadterm-herdr --setup-copilot  Install Herdr's GitHub Copilot CLI hook and exit
quadterm-herdr --doctor         Show platform, Herdr binary, Copilot CLI, and config status
quadterm-herdr --print-config   Print resolved 4-pane layout and Herdr config path
quadterm-herdr --stop           Stop the running quadterm Herdr session
quadterm-herdr --version        Print quadterm-herdr and pinned Herdr versions
```

## Platform support and file locations

- **Windows (x86-64):** Run in Windows Terminal or the stock Windows console. The Windows ZIP includes `herdr.exe` and Microsoft's app-local ConPTY runtime; keep them together. Without Copilot, Herdr prefers PowerShell 7 (`pwsh.exe`) when available, then Windows PowerShell (`powershell.exe`). Upstream Herdr v0.9.5 does not ship a native Windows ARM64 build.
- **Linux and macOS (x86-64 and ARM64):** The wrapper downloads the matching native release asset. The default shell is typically selected by `$SHELL`.
- **WSL:** Install and run the wrapper from a Linux shell inside WSL. It uses the Linux Herdr asset, Python environment, and Linux user directories rather than the Windows ones.

| Platform | Binary cache root | Generated Herdr configuration |
| --- | --- | --- |
| Windows | `%LOCALAPPDATA%\quadterm-herdr\Cache` | `%APPDATA%\quadterm-herdr\herdr-config.toml` |
| Linux / WSL | `$XDG_CACHE_HOME/quadterm-herdr` or `~/.cache/quadterm-herdr` | `$XDG_CONFIG_HOME/quadterm-herdr/herdr-config.toml` or `~/.config/quadterm-herdr/herdr-config.toml` |
| macOS | `~/Library/Caches/quadterm-herdr` | `$XDG_CONFIG_HOME/quadterm-herdr/herdr-config.toml` or `~/.config/quadterm-herdr/herdr-config.toml` |

The cached binary is under `herdr/0.9.5/<platform>/` within the cache root and is reused after installation. Set `QUADTERM_HERDR_CACHE_DIR` to change the cache root or `QUADTERM_HERDR_STATE_DIR` to change the generated config's directory. The wrapper sets `HERDR_CONFIG_PATH` for its subprocesses, so existing Herdr config files are not overwritten. The default session is named `quadterm`; use `--session NAME` for a separate workspace.

## Troubleshooting

- **Not sure what the wrapper found?** Run `quadterm-herdr --doctor` to check the platform, resolved Herdr executable, Copilot availability, resolved config, and session state. It does not download Herdr or generate its config. Use `--print-config` to inspect just the pane configuration.
- **Download unavailable or checksum mismatch?** Check network access to GitHub Releases. The wrapper refuses to install an asset that fails SHA-256 verification. If you already have a trusted, compatible Herdr executable, pass `--herdr-bin PATH`, set `QUADTERM_HERDR_BIN`, or use `--use-system-herdr` to prefer the executable on `PATH`.
- **The Rust executable is blocked or unsupported?** The upstream Windows binary is unsigned, so SmartScreen or organizational policy may block it. If you cannot download or run Herdr, use the pure-Python sibling [sumoward/quadterm](https://github.com/sumoward/quadterm). It accepts the shared `quadterm.toml` format without downloading Herdr. Install it from GitHub and run `quadterm`:

  ```bash
  pip install git+https://github.com/sumoward/quadterm.git
  quadterm
  ```

- **Copilot does not start?** Confirm `copilot` is on `PATH`. For hook setup, run Copilot once to initialize `~/.copilot` (or `COPILOT_HOME`), then use `quadterm-herdr --setup-copilot`. Without Copilot, no hook is installed and the default panes remain usable as shells.
- **Need to restart the workspace?** `--stop` stops the named server and closes its panes. An attached Herdr client may print `herdr: server shut down: server is shutting down` when another terminal stops it. A normal restart preserves the saved layout, even if you closed panes. `--fresh` stops an existing session, deletes its saved state, and makes a new four-pane layout; save work in the panes first.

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

Licensed under the [Apache License 2.0](https://github.com/sumoward/quadterm-herdr/blob/main/LICENSE). See [NOTICE](https://github.com/sumoward/quadterm-herdr/blob/main/NOTICE) for attribution.

`quadterm-herdr` wraps [Herdr](https://github.com/herdrdev/herdr) by the Herdr authors (Apache-2.0). Herdr is not affiliated with or endorsed by this project.
