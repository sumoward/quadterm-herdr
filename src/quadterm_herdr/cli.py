"""Command-line entrypoint for quadterm-herdr."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from quadterm_herdr import HERDR_VERSION, __version__
from quadterm_herdr.binary import (
    BinaryError,
    BinaryNotCachedError,
    detect_platform_key,
    ensure_herdr_binary,
)
from quadterm_herdr.config import (
    CONFIG_NAME,
    DEFAULT_COMMAND,
    ConfigError,
    init_config,
    load_config,
)
from quadterm_herdr.herdr_config import ensure_herdr_config, generated_config_path
from quadterm_herdr.launcher import (
    DEFAULT_SESSION,
    LaunchError,
    build_herdr_env,
    copilot_config_dir,
    ensure_copilot_integration,
    is_session_running,
    launch_quadterm,
    stop_session,
)

HERDR_FALLBACK_HINT = (
    "If you cannot download or run the Herdr executable, try the pure-Python "
    "sumoward/quadterm (https://github.com/sumoward/quadterm).\n"
    "Install: pip install git+https://github.com/sumoward/quadterm.git\n"
    "Run `quadterm` with the same quadterm.toml; check `quadterm --help` for its options."
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="quadterm-herdr",
        description=(
            "Launch a 4-pane (2x2) Herdr terminal workspace preconfigured for GitHub Copilot CLI."
        ),
    )
    parser.add_argument(
        "--config",
        metavar="PATH",
        help="Path to quadterm.toml (default: ./quadterm.toml, then user config dir).",
    )
    parser.add_argument(
        "--cwd",
        metavar="DIR",
        help=(
            "Open all 4 panes in DIR (overrides quadterm.toml; use with --fresh for a running "
            "session)."
        ),
    )
    parser.add_argument(
        "--init-config",
        action="store_true",
        help=(
            "Create a starter quadterm.toml in your user config folder, print its path, and exit."
        ),
    )
    parser.add_argument(
        "--session",
        default=DEFAULT_SESSION,
        metavar="NAME",
        help=f"Herdr session name (default: {DEFAULT_SESSION}).",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Stop any existing session with this name and recreate all 4 panes.",
    )
    parser.add_argument(
        "--no-attach",
        action="store_true",
        help="Start and lay out the 4 panes without attaching to the terminal.",
    )
    parser.add_argument(
        "--shell-only",
        action="store_true",
        help="Start plain shells in all 4 panes even if GitHub Copilot CLI is installed.",
    )
    parser.add_argument(
        "--herdr-bin",
        metavar="PATH",
        help="Path to an existing Herdr executable (overrides bundled or cached Herdr).",
    )
    parser.add_argument(
        "--use-system-herdr",
        action="store_true",
        help="Prefer a `herdr` binary already on PATH over bundled or cached Herdr.",
    )
    parser.add_argument(
        "--no-copilot-hook",
        action="store_true",
        help="Skip automatic `herdr integration install copilot` on launch.",
    )
    parser.add_argument(
        "--setup-copilot",
        action="store_true",
        help="Install Herdr's GitHub Copilot CLI integration hook and exit.",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="Check platform, Herdr binary, Copilot CLI, and config status, then exit.",
    )
    parser.add_argument(
        "--print-config",
        action="store_true",
        help="Print resolved 4-pane config and generated Herdr config path, then exit.",
    )
    parser.add_argument(
        "--stop",
        action="store_true",
        help="Stop the named Herdr session and exit.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"quadterm-herdr {__version__} (Herdr v{HERDR_VERSION})",
    )
    return parser


def _prepare_herdr_config() -> Path:
    try:
        return ensure_herdr_config()
    except RuntimeError as exc:
        raise ConfigError(f"Could not resolve generated Herdr config path: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"Could not write generated Herdr config: {exc}") from exc


def _run_doctor(args: argparse.Namespace) -> int:
    print(f"quadterm-herdr: {__version__} (pinned Herdr v{HERDR_VERSION})")
    try:
        pkey = detect_platform_key()
        print(f"platform:       {pkey} (supported)")
    except BinaryError as exc:
        print(f"platform:       unsupported ({exc})")

    herdr_path: Path | None = None
    try:
        herdr_path = ensure_herdr_binary(
            herdr_bin=args.herdr_bin,
            use_system=args.use_system_herdr,
            download=False,
        )
        print(f"herdr binary:   {herdr_path}")
    except BinaryNotCachedError:
        print("herdr binary:   not yet cached (will download v0.9.5 on first launch)")
    except BinaryError as exc:
        print(f"herdr binary:   unavailable ({exc})")
        print(HERDR_FALLBACK_HINT, file=sys.stderr)

    copilot_path = shutil.which(DEFAULT_COMMAND)
    print(f"copilot cli:    {copilot_path or 'not found on PATH (will fall back to shell)'}")

    try:
        cdir = copilot_config_dir()
    except RuntimeError as exc:
        print(f"copilot dir:    unavailable ({exc})")
    else:
        print(f"copilot dir:    {cdir} ({'present' if cdir.is_dir() else 'missing'})")

    try:
        herdr_cfg = generated_config_path()
    except RuntimeError as exc:
        raise ConfigError(f"Could not resolve generated Herdr config path: {exc}") from exc
    print(f"herdr config:   {herdr_cfg} ({'present' if herdr_cfg.is_file() else 'not generated'})")

    cfg = load_config(
        explicit=args.config,
        cwd_override=args.cwd,
        shell_only=args.shell_only,
    )
    print(f"quadterm.toml:  {cfg.config_path or 'none (using built-in 4-pane defaults)'}")
    for idx, pane in enumerate(cfg.panes, start=1):
        cmd_desc = pane.command if pane.command else "<default shell>"
        print(f"  pane {idx}: name={pane.name!r} command={cmd_desc!r} cwd={pane.cwd}")

    if herdr_path is not None:
        env = build_herdr_env(herdr_cfg)
        running = is_session_running(herdr_path, args.session, env=env)
        print(f"session {args.session!r}: {'running' if running else 'stopped'}")
    return 0


def _run_init_config() -> int:
    try:
        path, created = init_config()
    except (OSError, RuntimeError) as exc:
        print(f"Error: could not write starter config: {exc}", file=sys.stderr)
        return 1
    action = "Created" if created else "Already there, left unchanged"
    print(f"{action}: {path}")
    local = Path.cwd() / CONFIG_NAME
    if local.is_file() and local.resolve() != path:
        print(f"Note: started from this folder, quadterm-herdr reads {local} instead.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.init_config:
        return _run_init_config()

    try:
        if args.doctor:
            return _run_doctor(args)

        herdr_cfg = _prepare_herdr_config()

        if args.stop:
            herdr_bin = ensure_herdr_binary(
                herdr_bin=args.herdr_bin,
                use_system=args.use_system_herdr,
                status_stream=sys.stderr,
            )
            env = build_herdr_env(herdr_cfg)
            stopped = stop_session(herdr_bin, args.session, env=env)
            print(
                f"Stopped session '{args.session}'."
                if stopped
                else f"Session '{args.session}' is not running."
            )
            return 0

        config = load_config(
            explicit=args.config,
            cwd_override=args.cwd,
            shell_only=args.shell_only,
        )

        if args.print_config:
            print(f"quadterm.toml: {config.config_path or '<defaults>'}")
            print(f"herdr_config:  {herdr_cfg}")
            for idx, pane in enumerate(config.panes, start=1):
                cmd_desc = pane.command if pane.command else "<default shell>"
                print(f"pane {idx}: {pane.name} | {cmd_desc} | {pane.cwd}")
            return 0

        herdr_bin = ensure_herdr_binary(
            herdr_bin=args.herdr_bin,
            use_system=args.use_system_herdr,
            status_stream=sys.stderr,
        )

        if args.setup_copilot:
            env = build_herdr_env(herdr_cfg)
            res = ensure_copilot_integration(
                herdr_bin,
                env=env,
                copilot_available=config.copilot_available,
            )
            print(res.message)
            return 0 if res.installed else 1

        return launch_quadterm(
            herdr_bin=herdr_bin,
            herdr_config_path=herdr_cfg,
            config=config,
            cwd_overridden=args.cwd is not None,
            session=args.session,
            fresh=args.fresh,
            no_attach=args.no_attach,
            install_copilot_hook=not args.no_copilot_hook,
            status_stream=sys.stderr,
        )
    except (ConfigError, BinaryError, LaunchError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        if isinstance(exc, (BinaryError, LaunchError)):
            print(HERDR_FALLBACK_HINT, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
