"""Entry point for `python -m slipfind`."""

import sys

from slipfind.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
