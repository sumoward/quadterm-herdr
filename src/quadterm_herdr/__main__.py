"""Allow running quadterm-herdr via `python -m quadterm_herdr`."""

from quadterm_herdr.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
