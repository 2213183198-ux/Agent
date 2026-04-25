from __future__ import annotations

import sys
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
RUNTIME_DEPS_DIR = ROOT_DIR / ".runtime_deps"

for path in (BACKEND_DIR, RUNTIME_DEPS_DIR):
    if path.exists():
        path_str = str(path)
        if path_str not in sys.path:
            sys.path.insert(0, path_str)
