"""Five-benchmark runner. Use --help for model selection, stages and concurrency."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from subversion.study.runner import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
