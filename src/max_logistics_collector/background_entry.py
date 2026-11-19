"""Absolute entry used by Windows Run with isolated Python and pinned package path."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if __name__ == '__main__':
    from multiprocessing import freeze_support
    freeze_support()
    from max_logistics_collector.background import main
    raise SystemExit(main())
