import pytest

from elk_tui.music import Music


@pytest.mark.parametrize("exe, message", [("/nonexistent/cava", "cava not found"),
                                          ("/etc/passwd", "cannot run cava")])
def test_cava_start_errors_are_reported(settings, exe, message):
    m = Music(settings, dict(exe=exe))
    m.activate(0.0)
    try:
        assert message in m.status
    finally:
        m.deactivate()
