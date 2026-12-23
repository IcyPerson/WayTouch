#!/usr/bin/env python3
"""Regression check: product versions, Cargo.lock and release metadata agree."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import version_sync  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(version_sync.main())
