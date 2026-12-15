"""Double-click (or use the Start menu / desktop shortcut) to open Transcript Puller — no console window."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tp.app import main  # noqa: E402

sys.exit(main())
