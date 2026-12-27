"""Imported first by every test: points Kearsage at a throwaway data folder, never yours."""

import os
import sys
import tempfile
from pathlib import Path

os.environ["KEARSAGE_DATA"] = tempfile.mkdtemp(prefix="kearsage-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
