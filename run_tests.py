#!/usr/bin/env python3
"""Run the test suite without pytest installed: python3 run_tests.py

Modules are discovered from tests/test_*.py. They used to be imported by
hand, which meant a new test file ran nowhere and the count looked unchanged.
"""

import importlib
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

names = sorted(p.stem for p in (ROOT / "tests").glob("test_*.py"))
only = [a for a in sys.argv[1:] if not a.startswith("-")]
if only:
    names = [n for n in names if any(o in n for o in only)]

failures = ran = 0
for name in names:
    mod = importlib.import_module(f"tests.{name}")
    for test in sorted(dir(mod)):
        if not test.startswith("test_"):
            continue
        ran += 1
        try:
            getattr(mod, test)()
            print(f"  PASS  {mod.__name__}.{test}")
        except Exception:
            failures += 1
            print(f"  FAIL  {mod.__name__}.{test}")
            traceback.print_exc(limit=3)

print(f"\n{ran - failures}/{ran} passed  ({len(names)} modules)")
sys.exit(1 if failures else 0)
