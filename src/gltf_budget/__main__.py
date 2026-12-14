"""Module entrypoint for python -m gltf_budget."""

from __future__ import annotations

import sys

from gltf_budget.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
