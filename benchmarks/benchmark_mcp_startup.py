"""Measure what starting the MCP server costs.

Each measurement runs in a fresh interpreter and reports the time of the import, the
wall time of the whole process, the number of loaded modules and the peak resident
set size. Prints a table of medians.

    python benchmarks/benchmark_mcp_startup.py
    python benchmarks/benchmark_mcp_startup.py --repeats 15
    python -X importtime -c "import pyeuropepmc.mcp.server"   # per-module times

Needs no network. Run it with the interpreter the server is installed in. The first
run of each target may compile bytecode, so it is not counted.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time

TARGETS: dict[str, str] = {
    "bare python": "",
    "import pyeuropepmc": "import pyeuropepmc",
    "import mcp.server": "import mcp.server",
    "import pyeuropepmc.mcp.server": "import pyeuropepmc.mcp.server",
}

# VmHWM starts again at exec; ru_maxrss can carry over the parent's peak.
_CHILD = """
import sys, time
started = time.perf_counter()
exec(sys.argv[1])
seconds = time.perf_counter() - started
modules = len(sys.modules)
try:
    with open("/proc/self/status") as status:
        rss_mb = next(int(line.split()[1]) for line in status if line.startswith("VmHWM")) / 1024
except OSError:
    import resource
    unit = 1024 * 1024 if sys.platform == "darwin" else 1024
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / unit
import json
print(json.dumps({"seconds": seconds, "modules": modules, "rss_mb": rss_mb}))
"""


def measure(statement: str) -> dict[str, float]:
    """Run ``statement`` in a fresh interpreter and return its cost."""
    started = time.perf_counter()
    done = subprocess.run(
        [sys.executable, "-c", _CHILD, statement],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    wall = time.perf_counter() - started
    if done.returncode != 0:
        raise RuntimeError(f"{statement!r} failed:\n{done.stderr}")
    result: dict[str, float] = json.loads(done.stdout.splitlines()[-1])
    result["wall_seconds"] = wall
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()

    print(f"{'target':32} {'import s':>9} {'process s':>10} {'modules':>8} {'peak RSS MB':>12}")
    for label, statement in TARGETS.items():
        measure(statement)
        runs = [measure(statement) for _ in range(args.repeats)]
        median = {key: statistics.median(run[key] for run in runs) for key in runs[0]}
        print(
            f"{label:32} {median['seconds']:9.3f} {median['wall_seconds']:10.3f} "
            f"{median['modules']:8.0f} {median['rss_mb']:12.1f}"
        )


if __name__ == "__main__":
    main()
