"""Allow invoking the CLI via `python -m autolang`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
