import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)  # test the source tree, not an installed copy

import elk_tui.ui.pages  # noqa: E402,F401  registers every list length with Settings
from elk_tui.settings import Settings  # noqa: E402


@pytest.fixture
def settings():
    return Settings(None)  # defaults, never written to disk
