"""Standalone launcher for vivo TWS Companion for Windows."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vivo_tws.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
