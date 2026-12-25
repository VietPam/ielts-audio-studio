"""Allow running via `python -m ielts_audio`."""

import sys
from ielts_audio.cli import main

if __name__ == "__main__":
    sys.exit(main())
