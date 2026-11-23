#!/usr/bin/env python3
"""Build dist/elk_tui.pyz: the whole app as one runnable file (python elk_tui.pyz).

Dependencies (bleak, mss, jeepney) are not bundled; install them as usual."""
import os
import shutil
import tempfile
import zipapp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    out = os.path.join(ROOT, "dist", "elk_tui.pyz")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with tempfile.TemporaryDirectory() as stage:
        shutil.copytree(os.path.join(ROOT, "elk_tui"), os.path.join(stage, "elk_tui"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        zipapp.create_archive(stage, out, interpreter="/usr/bin/env python3",
                              main="elk_tui.__main__:main", compressed=True)
    print(f"built {os.path.relpath(out, ROOT)} ({os.path.getsize(out) // 1024} KB)")


if __name__ == "__main__":
    main()
