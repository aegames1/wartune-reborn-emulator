"""Run serial pytest under an external memory watchdog.

Usage: uv run --with psutil python tools/test_safe.py [pytest arguments]
Exit 75 means the watchdog stopped the run. No test result is implied.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

import psutil

GIB = 1024**3
MAX_PROCESS_MEMORY = float(os.environ.get("WARTUNE_TEST_MAX_GIB", "2")) * GIB
MIN_AVAILABLE = float(os.environ.get("WARTUNE_TEST_RESERVE_GIB", "4")) * GIB


def main() -> int:
    args = sys.argv[1:]
    if any(a.startswith(("-n", "--numprocesses", "--dist", "--tx")) for a in args):
        print("Parallel execution is disabled in the guarded runner.", file=sys.stderr)
        return 2
    if MAX_PROCESS_MEMORY <= 0 or MIN_AVAILABLE <= 0:
        print("Memory limits must be positive.", file=sys.stderr)
        return 2
    if psutil.virtual_memory().available < MIN_AVAILABLE:
        print("Not enough available memory to start tests safely.", file=sys.stderr)
        return 75
    print(
        f"Memory watchdog: {MAX_PROCESS_MEMORY / GIB:g} GiB process limit, "
        f"{MIN_AVAILABLE / GIB:g} GiB system reserve.",
        flush=True,
    )
    env = dict(os.environ)
    env.pop("PYTEST_ADDOPTS", None)
    child = subprocess.Popen([sys.executable, "-m", "pytest", *args], env=env)
    process = psutil.Process(child.pid)
    peak = 0
    try:
        while child.poll() is None:
            try:
                info = process.memory_info()
                # Windows private committed bytes, rather than just working set.
                used = max(info.rss, getattr(info, "private", 0))
                peak = max(peak, used)
            except psutil.NoSuchProcess:
                break
            available = psutil.virtual_memory().available
            if used > MAX_PROCESS_MEMORY or available < MIN_AVAILABLE:
                print(
                    f"Memory watchdog stopped pytest: {used / GIB:.2f} GiB process, "
                    f"{available / GIB:.2f} GiB available. Run incomplete.",
                    file=sys.stderr, flush=True,
                )
                return 75
            time.sleep(0.1)
        return child.wait()
    except KeyboardInterrupt:
        return 130
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()
        print(f"Peak observed pytest memory: {peak / GIB:.2f} GiB", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
