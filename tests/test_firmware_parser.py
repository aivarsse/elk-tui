"""Compile and run the firmware's Adalight parser test on the PC (needs g++)."""
import os
import shutil
import subprocess

import pytest
from helpers import ROOT


def test_firmware_parser(tmp_path):
    if not shutil.which("g++"):
        pytest.skip("needs g++")
    exe = tmp_path / "parser_test"
    subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O1",
                    "-I", os.path.join(ROOT, "firmware", "elk_strip", "src"),
                    os.path.join(ROOT, "tests", "firmware", "parser_test.cpp"), "-o", str(exe)],
                   check=True, capture_output=True, text=True)
    out = subprocess.run([str(exe)], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "ALL PASSED" in out.stdout


@pytest.mark.parametrize("flags", [[], ["-DARDUINO_USB_CDC_ON_BOOT=1", "-DLED_PIN=4"], ["-DLED_TYPE=WS2815", "-DMAX_LEDS=120"]])
def test_firmware_main_compiles_against_api_stubs(flags):
    """The ESP32 toolchain isn't available here, so main.cpp is syntax-checked
    against small stand-ins for Arduino.h / FastLED.h (tests/firmware/stubs)."""
    if not shutil.which("g++"):
        pytest.skip("needs g++")
    res = subprocess.run(["g++", "-std=c++17", "-fsyntax-only", "-Wall", "-Wextra", "-Werror", *flags,
                          "-I", os.path.join(ROOT, "tests", "firmware", "stubs"),
                          "-I", os.path.join(ROOT, "firmware", "elk_strip", "src"),
                          os.path.join(ROOT, "firmware", "elk_strip", "src", "main.cpp")],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
