#!/usr/bin/env python3
"""Copy the SDLC core the project manager plugin reads .sdlc/ with into pm/core/.

The pm plugin is installed on its own, so it can't import from the SDLC plugin's folder. Run this after changing
core/sdlc.py, core/workflow.py, core/usage.py, core/pack.py, core/neutral.py, core/portable.py or core/workflows/; tests/test_pm.py fails while the copies differ.
"""
import os
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHARED = ["sdlc.py", "workflow.py", "usage.py", "pack.py", "neutral.py", "testcases.py", "portable.py", "steering.md", "workflows"]


def main():
    for name in SHARED:
        src, dst = os.path.join(ROOT, "core", name), os.path.join(ROOT, "pm", "core", name)
        if os.path.isdir(src):
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(src, dst)
        print(f"core/{name} -> pm/core/{name}")


if __name__ == "__main__":
    main()
