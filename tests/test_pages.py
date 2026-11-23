"""Pages are curses-free, so every row and info line can be exercised headless."""
import time

import pytest
from helpers import FakeLink

from elk_tui.controller import Controller
from elk_tui.device import Proto
from elk_tui.engine import Engine
from elk_tui.music import Music
from elk_tui.output import Output
from elk_tui.screen import ScreenSource
from elk_tui.settings import Settings
from elk_tui.ui.pages import PAGES, source_label

STYLES = {None, "dim", "bold", "alert", "red", "green", "blue", "yellow", "cyan", "magenta"}


@pytest.fixture
def ctl(settings):
    link, proto = FakeLink(), Proto(0)
    output = Output(link, proto, settings)
    return Controller(settings, link, proto, output, Engine(settings, output, link, proto),
                      Music(settings, {}), ScreenSource(settings))


@pytest.mark.parametrize("Page", PAGES, ids=lambda P: P.title)
def test_every_row_and_info_line_works(ctl, settings, Page):
    page = Page(ctl)
    for view in ("hsv", "rgb"):
        settings.view = view
        for _ in range(3):
            for i in range(len(page.rows())):
                row = page.rows()[i]
                for direction, big in ((1, False), (-1, True), (1, True)):
                    if row.kind == "action":
                        continue  # actions are covered by the controller tests
                    result = row.adjust(direction, big)
                    assert result is None or isinstance(result, str)
            for text, style in page.info(time.monotonic()):
                assert isinstance(text, str) and style in STYLES
    for key, value in settings._data.items():
        assert Settings.clean(key, value) == value   # everything stayed valid


def test_source_label(settings):
    assert source_label(settings) == "Colour"
    settings.source, settings.music_mode = "music", 1
    assert source_label(settings) == "Music: Beat flash"
