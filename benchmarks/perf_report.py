"""Measure import time, memory, hot paths, the test suite and package size.

    python benchmarks/perf_report.py all

writes ``perf.json`` and ``perf.md`` to ``benchmarks/perf_output/``. Run it from a
source checkout with every extra and the ``dev`` group installed, plus ``build``.
Nothing calls a literature service. Building the wheel and ``--venvs`` (dependency
sizes) need a package index. See ``docs/development/performance-report.md``.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
import cProfile
from email.parser import Parser
import json
import os
from pathlib import Path
import platform
import pstats
import random
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from typing import Any
import zipfile

import defusedxml.ElementTree as DefusedET

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PACKAGE = SRC / "pyeuropepmc"
SECTIONS = ("import", "memory", "hotpaths", "tests", "package")
SEARCH_FIXTURE = ROOT / "tests" / "fixtures" / "search_cancer.json"
XML_FILES = (
    "benchmark_xmls/xml/PMC13244564.xml",
    "benchmark_xmls/xml/PMC13239679.xml",
    "benchmark_xmls/xml/PMC13145325.xml",
    "tests/fixtures/fulltext_downloads/PMC12311175.xml",
)


def child_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    return env


def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    kwargs.setdefault("env", child_env())
    kwargs.setdefault("cwd", ROOT)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, **kwargs)
    if proc.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} exited {proc.returncode}:\n{proc.stderr[-3000:]}")
    return proc


def relative(path: str) -> str:
    """A path without the checkout or interpreter directory in front."""
    for marker in ("site-packages/", f"{SRC}/", f"{ROOT}/"):
        if marker in path:
            return path.split(marker, 1)[1]
    return Path(path).name if path.startswith("/") else path


# --------------------------------------------------------------------------- import time

_MARK = "--- target import starts ---"
_IMPORT_LINE = re.compile(r"^import time:\s+(\d+) \|\s+(\d+) \| (\s*)(\S+)$")


def _import_once(target: str, python: str, env: dict[str, str], cwd: Path) -> dict[str, Any]:
    code = (
        "import sys\n"
        "before = len(sys.modules)\n"
        f"sys.stderr.write('{_MARK}\\n')\n"
        f"import {target}\n"
        "print(len(sys.modules) - before)\n"
    )
    proc = run([python, "-X", "importtime", "-c", code], env=env, cwd=cwd)
    rows = []
    for line in proc.stderr.split(_MARK, 1)[1].splitlines():
        match = _IMPORT_LINE.match(line)
        if match:
            rows.append((int(match[1]), match[4]))
    return {
        "total_ms": sum(us for us, _ in rows) / 1000,
        "modules": int(proc.stdout.split()[-1]),
        "rows": rows,
    }


def import_time(
    target: str,
    repeats: int,
    python: str = sys.executable,
    env: dict[str, str] | None = None,
    cwd: Path = ROOT,
) -> dict[str, Any]:
    env = env or child_env()
    _import_once(target, python, env, cwd)  # writes the .pyc files
    runs = sorted(
        (_import_once(target, python, env, cwd) for _ in range(repeats)),
        key=lambda r: r["total_ms"],
    )
    median = runs[len(runs) // 2]
    top = sorted(median["rows"], reverse=True)[:15]
    return {
        "target": target,
        "total_ms": round(median["total_ms"], 1),
        "min_ms": round(runs[0]["total_ms"], 1),
        "max_ms": round(runs[-1]["total_ms"], 1),
        "modules": median["modules"],
        "top_self_ms": [{"module": name, "self_ms": us / 1000} for us, name in top],
    }


def measure_import(args: argparse.Namespace) -> dict[str, Any]:
    subpackages = sorted(p.name for p in PACKAGE.iterdir() if p.is_dir() and any(p.rglob("*.py")))
    targets = ["pyeuropepmc"] + [f"pyeuropepmc.{name}" for name in subpackages]
    targets.append("pyeuropepmc.mcp.server")
    return {
        "repeats": args.repeats,
        "targets": [import_time(t, args.repeats) for t in targets],
    }


# --------------------------------------------------------------------------- memory

_MEMORY_CHILD = r"""
import asyncio, json, os, resource, socket, sys

def refuse(*args, **kwargs):
    raise RuntimeError("network access in an offline benchmark")

socket.socket.connect = refuse

def sample():
    with open("/proc/self/status") as status:
        rss = next(int(line.split()[1]) for line in status if line.startswith("VmRSS"))
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {"rss_mb": rss / 1024, "peak_rss_mb": peak / 1024, "modules": len(sys.modules)}

out = {"interpreter": sample()}
step = sys.argv[1]
if step == "package":
    import pyeuropepmc
    out["after_import"] = sample()
else:
    import pyeuropepmc.mcp.server as server
    out["after_import"] = sample()
    out["tools"] = len(asyncio.run(server.mcp.list_tools()))
    out["after_list_tools"] = sample()
    import requests

    with open(sys.argv[2]) as fixture:
        payload = json.load(fixture)
    payload.pop("nextCursorMark", None)
    payload.pop("nextPageUrl", None)
    records = payload["resultList"]["result"]
    payload["hitCount"] = len(records)
    body = json.dumps(payload).encode()

    def fake_request(self, method, url, *args, **kwargs):
        response = requests.Response()
        response.status_code = 200
        response._content = body
        response.url = url
        response.headers["Content-Type"] = "application/json"
        return response

    requests.Session.request = fake_request
    text = str(asyncio.run(server.mcp.call_tool("search_papers", {"query": "cancer"})))
    if records[0]["id"] not in text:
        raise SystemExit("search_papers did not return the fixture records: " + text[:500])
    out["after_tool_call"] = sample()
print(json.dumps(out))
"""


def _wall(code: str, repeats: int) -> float:
    times = []
    for _ in range(repeats):
        start = time.perf_counter()
        run([sys.executable, "-c", code])
        times.append(time.perf_counter() - start)
    return statistics.median(times)


def measure_memory(args: argparse.Namespace) -> dict[str, Any]:
    out: dict[str, Any] = {"repeats": args.repeats, "tool": "search_papers"}
    for step in ("package", "mcp"):
        runs = []
        for _ in range(args.repeats):
            with tempfile.TemporaryDirectory() as home:
                proc = run(
                    [sys.executable, "-c", _MEMORY_CHILD, step, str(SEARCH_FIXTURE)],
                    env={**child_env(), "HOME": home},
                    cwd=Path(home),
                )
            runs.append(json.loads(proc.stdout.strip().splitlines()[-1]))
        if "tools" in runs[0]:
            out["tools"] = runs[0]["tools"]
        out[step] = {
            key: {
                field: round(statistics.median(r[key][field] for r in runs), 1)
                for field in runs[0][key]
            }
            for key in runs[0]
            if key != "tools"
        }
    out["wall_s"] = {
        code: round(_wall(code, args.repeats), 3)
        for code in ("pass", "import pyeuropepmc", "import pyeuropepmc.mcp.server")
    }
    return out


# --------------------------------------------------------------------------- hot paths


def top_functions(profile: cProfile.Profile) -> list[dict[str, Any]]:
    stats = pstats.Stats(profile).stats  # type: ignore[attr-defined]
    ordered = sorted(stats.items(), key=lambda item: item[1][3], reverse=True)
    rows = []
    for (filename, line, name), (_, calls, own, cumulative, _) in ordered:
        if "_lsprof.Profiler" in name:
            continue
        where = name if filename == "~" else f"{relative(filename)}:{line}({name})"
        rows.append(
            {
                "function": where,
                "calls": calls,
                "own_ms": round(own * 1000, 3),
                "cumulative_ms": round(cumulative * 1000, 3),
            }
        )
        if len(rows) == 10:
            break
    return rows


def timed(
    name: str, func: Callable[[], Any], repeats: int, once: bool = False, **extra: Any
) -> dict[str, Any]:
    """Median of ``repeats`` calls after one warm-up, then one call under cProfile.

    With ``once`` the call is timed a single time and not profiled, for cases that
    run for minutes.
    """
    samples = []
    if not once:
        func()
    for _ in range(1 if once else repeats):
        start = time.perf_counter()
        func()
        samples.append(time.perf_counter() - start)
    profile = cProfile.Profile()
    if not once:
        profile.enable()
        func()
        profile.disable()
    median = statistics.median(samples)
    print(f"  {name}: {median * 1000:.2f} ms", file=sys.stderr, flush=True)
    return {
        "case": name,
        "median_ms": round(median * 1000, 3),
        "min_ms": round(min(samples) * 1000, 3),
        "max_ms": round(max(samples) * 1000, 3),
        "repeats": len(samples),
        **extra,
        "profile": [] if once else top_functions(profile),
    }


def _words(rng: random.Random, n: int) -> str:
    syllables = ("ba", "cor", "di", "fen", "gly", "hex", "ion", "lym", "myo", "neu", "pro", "vi")
    return " ".join(
        "".join(rng.choice(syllables) for _ in range(rng.randint(2, 4))) for _ in range(n)
    )


def synthetic_records(count: int, seed: int = 1) -> list[dict[str, Any]]:
    """Europe PMC shaped records; about 30 % repeat an earlier one.

    ``publication_year`` is the key the merger blocks title comparisons on; without
    it every title is compared with every other.

    A repeat keeps the DOI and PMID, keeps only the DOI, or keeps only the title
    (upper-cased, no identifiers), so identifier, exact and fuzzy title passes all
    have work to do.
    """
    rng = random.Random(seed)
    originals: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    for i in range(count):
        if originals and rng.random() < 0.3:
            record = dict(rng.choice(originals))
            kind = rng.randrange(3)
            if kind:
                record.pop("pmid")
                record.pop("id")
            if kind == 2:
                record.pop("doi")
                record["title"] = record["title"].upper()
            record["source"] = rng.choice(["semantic_scholar", "openalex", "crossref"])
        else:
            names = [f"{_words(rng, 1).title()} A", f"{_words(rng, 1).title()} B"]
            journal = _words(rng, 2).title()
            year = rng.randint(2000, 2025)
            record = {
                "id": str(10_000_000 + i),
                "source": "europepmc",
                "pmid": str(10_000_000 + i),
                "doi": f"10.1000/bench.{i}",
                "title": _words(rng, rng.randint(8, 14)).capitalize() + ".",
                "authorString": ", ".join(names) + ".",
                "authors": names,
                "journalTitle": journal,
                "journal": journal,
                "pubYear": str(year),
                "publication_year": year,
                "year": year,
                "citedByCount": rng.randrange(500),
                "isOpenAccess": rng.choice(["Y", "N"]),
                "abstractText": _words(rng, 120),
            }
            originals.append(record)
        records.append(record)
    return records


def fulltext_cases(repeats: int) -> list[dict[str, Any]]:
    from pyeuropepmc.features.fulltext.fulltext_parser import FullTextXMLParser

    def extract(xml: str) -> None:
        parser = FullTextXMLParser(xml)
        parser.extract_metadata()
        parser.extract_authors_detailed()
        parser.extract_references()
        parser.extract_tables()
        parser.get_full_text_sections_structured()

    cases = []
    for relative_path in XML_FILES:
        path = ROOT / relative_path
        xml = path.read_text(encoding="utf-8")
        if xml.startswith("version https://git-lfs"):
            raise RuntimeError(f"{relative_path} is a Git LFS pointer; run `git lfs pull`")
        size = {"bytes": path.stat().st_size}
        operations: dict[str, Callable[[], Any]] = {
            "XML load": lambda xml=xml: FullTextXMLParser(xml),
            "full extraction": lambda xml=xml: extract(xml),
            "plain text": lambda xml=xml: FullTextXMLParser(xml).to_plaintext(),
            "markdown": lambda xml=xml: FullTextXMLParser(xml).to_markdown(),
        }
        for operation, func in operations.items():
            cases.append(timed(f"{operation} {path.name}", func, repeats, **size))
    return cases


def query_cases(repeats: int) -> list[dict[str, Any]]:
    from pyeuropepmc import QueryBuilder
    from pyeuropepmc.mcp import _query

    def builder(validate: bool) -> None:
        for _ in range(100):
            (
                QueryBuilder(validate=validate)
                .keyword("cancer", field="title")
                .and_()
                .keyword("immunotherapy", field="abstract")
                .build(validate=validate)
            )

    query = '(TITLE:crispr OR ABSTRACT:"gene editing") AND PUB_YEAR:[2020 TO 2025] NOT SRC:PPR'

    def lint() -> None:
        for _ in range(100):
            if _query.lint(query).errors:
                raise RuntimeError("the benchmark query no longer lints cleanly")

    def build() -> None:
        for _ in range(100):
            _query.build(["cancer", "TITLE:crispr"], ["mouse", "human"], ["review"])

    return [
        timed("QueryBuilder build x100", lambda: builder(False), repeats),
        timed("QueryBuilder build + validate x100", lambda: builder(True), repeats),
        timed("MCP query lint x100", lint, repeats),
        timed("MCP query build x100", build, repeats),
    ]


def cache_cases(repeats: int, tmp: Path) -> list[dict[str, Any]]:
    from pyeuropepmc import CacheBackend, CacheConfig, CacheLayer

    backend = CacheBackend(CacheConfig(enabled=True, cache_dir=tmp / "cache", enable_l2=True))
    value = {"hitCount": 25, "resultList": {"result": synthetic_records(25)}}
    keys = [f"search:bench:{i}" for i in range(1000)]

    def write() -> None:
        for key in keys:
            backend.set(key, value)

    def read(layer: Any) -> None:
        for key in keys:
            if backend.get(key, layer=layer) is None:
                raise RuntimeError(f"cache miss for {key} in {layer}")

    cases = [
        timed("cache write x1000 (L1 and L2)", write, repeats),
        timed("cache read x1000 (L1, memory)", lambda: read(CacheLayer.L1), repeats),
        timed("cache read x1000 (L2, disk)", lambda: read(CacheLayer.L2), repeats),
    ]
    backend.close()
    return cases


def export_cases(repeats: int) -> list[dict[str, Any]]:
    from pyeuropepmc.features.bibliography.bibtex import BibtexManager
    from pyeuropepmc.features.bibliography.conversion import CitationConverter
    from pyeuropepmc.mcp import _export
    from pyeuropepmc.utils.export import to_csv, to_json

    records = synthetic_records(1000)

    def normalise() -> list[Any]:
        converted = [_export.to_paper(r) for r in records]
        _export.assign_keys(converted)
        return converted

    papers = normalise()
    bibtex = _export.to_bibtex(papers)
    manager = BibtexManager()
    converter = CitationConverter()
    library = manager.parse_string(bibtex)
    if len(library) != len(records):
        raise RuntimeError(f"parsed {len(library)} of {len(records)} BibTeX entries")
    ris = [converter.to_ris(e) for e in library.entries]

    cases: dict[str, Callable[[], Any]] = {
        "export CSV (utils.export, pandas)": lambda: to_csv(records),
        "export JSON (utils.export)": lambda: to_json(records),
        "record normalisation (MCP export)": normalise,
        "export BibTeX (MCP export)": lambda: _export.to_bibtex(papers),
        "export RIS (MCP export)": lambda: _export.to_ris(papers),
        "export CSL-JSON (MCP export)": lambda: json.dumps([_export.csl_item(p) for p in papers]),
        "BibTeX parse (BibtexManager)": lambda: manager.parse_string(bibtex),
        "BibTeX write (BibtexManager)": lambda: manager.write_string(library),
        "BibTeX to RIS (CitationConverter)": lambda: [
            converter.to_ris(e) for e in library.entries
        ],
        "RIS to reference (CitationConverter)": lambda: [converter.from_ris(t) for t in ris],
        "BibTeX to CSL-JSON (CitationConverter)": lambda: [
            converter.to_csl_json(e) for e in library.entries
        ],
    }
    return [timed(f"{name} x1000", func, repeats) for name, func in cases.items()]


def dedup_cases(repeats: int) -> list[dict[str, Any]]:
    from pyeuropepmc import detect_duplicates, remove_duplicates
    from pyeuropepmc.features.enrich.merger import LiteratureMerger, deduplicate_by_identifier

    cases = []
    for count in (1_000, 10_000):
        records = synthetic_records(count)
        sources: dict[str, list[dict[str, Any]]] = {}
        for record in records:
            sources.setdefault(record["source"], []).append(record)
        lists = list(sources.values())

        kept: list[int] = []

        def merge(lists: list[list[dict[str, Any]]] = lists, kept: list[int] = kept) -> None:
            copies = [[dict(r) for r in rs] for rs in lists]
            kept.append(len(LiteratureMerger().merge_results(copies)[0]))

        case = timed(f"LiteratureMerger.merge_results {count}", merge, repeats, count > 1_000)
        cases.append({**case, "kept": kept[-1]})
        operations: dict[str, Callable[[], Any]] = {
            "deduplicate_by_identifier": lambda r=records: deduplicate_by_identifier(r),
            "detect_duplicates title": lambda r=records: detect_duplicates(r),
            "remove_duplicates doi": lambda r=records: remove_duplicates(r, method="doi"),
        }
        for name, func in operations.items():
            cases.append(timed(f"{name} {count}", func, repeats))
    return cases


def measure_hotpaths(args: argparse.Namespace) -> dict[str, Any]:
    def refuse(*_: Any, **__: Any) -> None:
        raise RuntimeError("network access in an offline benchmark")

    connect = socket.socket.connect
    socket.socket.connect = refuse  # type: ignore[assignment,method-assign]
    sys.path.insert(0, str(SRC))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            cases = (
                fulltext_cases(args.repeats)
                + query_cases(args.repeats)
                + cache_cases(args.repeats, Path(tmp))
                + export_cases(args.repeats)
                + dedup_cases(args.repeats)
            )
    finally:
        socket.socket.connect = connect  # type: ignore[method-assign]
    return {"repeats": args.repeats, "cases": cases}


# --------------------------------------------------------------------------- test suite

_DURATION = re.compile(r"^(\d+\.\d+)s\s+(call|setup|teardown)\s+(\S+)")


def _pytest(extra: list[str], env: dict[str, str]) -> tuple[float, int, str]:
    cmd = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *extra]
    start = time.perf_counter()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    return time.perf_counter() - start, proc.returncode, proc.stdout + proc.stderr


def _coverage_groups(files: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    totals: dict[str, list[int]] = {}
    keys = ("num_statements", "covered_lines", "num_branches", "covered_branches")
    for name, summary in files.items():
        parts = Path(name).parts[1:]
        group = parts[0] if len(parts) > 1 else "(top-level modules)"
        if group == "features" and len(parts) > 2:
            group = f"features/{parts[1]}"
        total = totals.setdefault(group, [0, 0, 0, 0])
        for i, key in enumerate(keys):
            total[i] += summary[key]
    return {
        group: {
            "statements": s,
            "branches": b,
            "percent": round(100 * (cs + cb) / (s + b), 1) if s + b else 100.0,
        }
        for group, (s, cs, b, cb) in sorted(totals.items())
    }


def measure_tests(args: argparse.Namespace) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        junit = Path(tmp) / "junit.xml"
        env = {**child_env(), "COVERAGE_FILE": str(Path(tmp) / ".coverage")}
        wall, code, output = _pytest(["--durations=20", f"--junitxml={junit}"], env)
        (args.out / "pytest.log").write_text(output)
        if not junit.exists():
            raise RuntimeError(f"pytest wrote no junit file:\n{output[-3000:]}")
        suite = DefusedET.parse(junit).getroot().find("testsuite")
        if suite is None:
            raise RuntimeError("the junit file has no testsuite element")
        report = Path(tmp) / "coverage.json"
        cov_wall, cov_code, cov_output = _pytest(["--cov", f"--cov-report=json:{report}"], env)
        (args.out / "pytest-cov.log").write_text(cov_output)
        if not report.exists():
            raise RuntimeError(f"no coverage report:\n{cov_output[-3000:]}")
        coverage = json.loads(report.read_text())

    files = {
        relative(str((ROOT / name).resolve())): data["summary"]
        for name, data in coverage["files"].items()
    }
    return {
        "wall_s": round(wall, 1),
        "returncode": code,
        "counts": {k: int(suite.get(k, 0)) for k in ("tests", "failures", "errors", "skipped")},
        "slowest": [
            {"seconds": float(m[1]), "phase": m[2], "test": m[3]}
            for m in map(_DURATION.match, output.splitlines())
            if m
        ],
        "coverage_wall_s": round(cov_wall, 1),
        "coverage_returncode": cov_code,
        "coverage_total_percent": round(coverage["totals"]["percent_covered"], 2),
        "coverage_totals": coverage["totals"],
        "coverage_groups": _coverage_groups(files),
        "coverage_files": {
            name: {
                "statements": s["num_statements"],
                "missing": s["missing_lines"],
                "percent": round(s["percent_covered"], 1),
            }
            for name, s in sorted(files.items())
        },
    }


# --------------------------------------------------------------------------- package size


def _by_type(entries: list[tuple[str, int]]) -> dict[str, Any]:
    types: dict[str, dict[str, int]] = {}
    for name, size in entries:
        suffix = Path(name).suffix or Path(name).name
        item = types.setdefault(suffix, {"files": 0, "bytes": 0})
        item["files"] += 1
        item["bytes"] += size
    return dict(sorted(types.items(), key=lambda kv: kv[1]["bytes"], reverse=True))


def _artifact(path: Path, entries: list[tuple[str, int]]) -> dict[str, Any]:
    ordered = sorted(entries, key=lambda e: e[1], reverse=True)
    return {
        "name": path.name,
        "bytes": path.stat().st_size,
        "files": len(entries),
        "unpacked_bytes": sum(size for _, size in entries),
        "by_type": _by_type(entries),
        "non_python": [{"path": n, "bytes": s} for n, s in ordered if not n.endswith(".py")],
        "largest": [{"path": n, "bytes": s} for n, s in ordered[:15]],
    }


def build_artifacts(tmp: Path) -> tuple[dict[str, Any], Path, list[str]]:
    # A copy, so that building leaves no build/ or dist/ behind in the checkout.
    tree = tmp / "tree"
    tree.mkdir()
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy(ROOT / name, tree / name)
    shutil.copytree(SRC, tree / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    dist = tmp / "dist"
    run([sys.executable, "-m", "build", "--outdir", str(dist), str(tree)], cwd=tmp)
    wheel = next(dist.glob("*.whl"))
    sdist = next(dist.glob("*.tar.gz"))
    with zipfile.ZipFile(wheel) as archive:
        wheel_entries = [(i.filename, i.file_size) for i in archive.infolist() if not i.is_dir()]
        metadata_name = next(n for n, _ in wheel_entries if n.endswith(".dist-info/METADATA"))
        metadata = Parser().parsestr(archive.read(metadata_name).decode())
    with tarfile.open(sdist) as tar:
        sdist_entries = [(m.name.split("/", 1)[1], m.size) for m in tar.getmembers() if m.isfile()]
    artifacts = {
        "wheel": _artifact(wheel, wheel_entries),
        "sdist": _artifact(sdist, sdist_entries),
    }
    return artifacts, wheel, metadata.get_all("Requires-Dist") or []


def direct_dependencies(requirements: list[str]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {"base": []}
    for requirement in requirements:
        name = re.match(r"[A-Za-z0-9_.-]+", requirement)[0]  # type: ignore[index]
        for extra in re.findall(r'extra == "([^"]+)"', requirement) or ["base"]:
            groups.setdefault(extra, []).append(name)
    return groups


_SIZES_CHILD = r"""
import json, os
from importlib.metadata import distributions

def used(path):
    try:
        # Apparent size: compressing file systems report fewer blocks, late at that.
        return os.lstat(path).st_size
    except FileNotFoundError:
        return 0

out = {}
for dist in distributions():
    out[dist.metadata["Name"].lower().replace("_", "-")] = {
        "version": dist.version,
        "bytes": sum(used(dist.locate_file(f)) for f in dist.files or []),
    }
print(json.dumps(out))
"""


def _site_packages(python: str, cwd: Path, env: dict[str, str]) -> tuple[int, dict[str, Any]]:
    code = "import sysconfig; print(sysconfig.get_paths()['purelib'])"
    site = run([python, "-c", code], env=env, cwd=cwd).stdout.strip()
    total = int(run(["du", "-s", "--apparent-size", "-B1", site], cwd=cwd).stdout.split()[0])
    dists = json.loads(run([python, "-c", _SIZES_CHILD], env=env, cwd=cwd).stdout)
    return total, dists


def install_sizes(
    wheel: Path, extras: list[str], constraints: Path | None, tmp: Path, repeats: int
) -> dict[str, Any]:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    out: dict[str, Any] = {}
    base: dict[str, Any] = {}
    preinstalled: set[str] = set()
    for extra in ["base", *extras]:
        venv = tmp / f"venv-{extra}"
        run([sys.executable, "-m", "venv", str(venv)], cwd=tmp)
        python = str(venv / "bin" / "python")
        if not preinstalled:
            preinstalled = set(_site_packages(python, tmp, env)[1])
        spec = str(wheel) if extra == "base" else f"{wheel}[{extra}]"
        cmd = [python, "-m", "pip", "install", "--disable-pip-version-check", spec]
        if constraints:
            cmd += ["-c", str(constraints)]
        print(f"  installing {extra}", file=sys.stderr, flush=True)
        run(cmd, env=env, cwd=tmp)
        total, dists = _site_packages(python, tmp, env)
        installed = {k: v for k, v in dists.items() if k not in preinstalled}
        own = installed.pop("pyeuropepmc")
        added = {k: v for k, v in installed.items() if k not in base}
        if extra == "base":
            base = installed
            out["pyeuropepmc_bytes"] = own["bytes"]
            out["imports"] = [
                import_time(t, repeats, python, env, tmp)
                for t in ("pyeuropepmc", "pyeuropepmc.mcp.server")
            ]
        out[extra] = {
            "site_packages_bytes": total,
            "distributions": len(installed),
            "added_distributions": len(added),
            "added_bytes": sum(v["bytes"] for v in added.values()),
            "added": dict(sorted(added.items(), key=lambda kv: kv[1]["bytes"], reverse=True)),
        }
        shutil.rmtree(venv)
    return out


def measure_package(args: argparse.Namespace) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        artifacts, wheel, requirements = build_artifacts(tmp)
        direct = direct_dependencies(requirements)
        out: dict[str, Any] = {**artifacts, "direct_dependencies": direct}
        if args.venvs:
            constraints = args.constraints.resolve() if args.constraints else None
            extras = sorted(e for e in direct if e != "base")
            out["installed"] = install_sizes(wheel, extras, constraints, tmp, args.repeats)
    return out


# --------------------------------------------------------------------------- report


def table(header: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return [*lines, ""]


def kb(size: float) -> str:
    return f"{size / 1024:,.1f}"


def mb(size: float) -> str:
    return f"{size / 1024 / 1024:,.1f}"


def md_import(data: dict[str, Any]) -> list[str]:
    lines = ["## Import time", ""]
    lines += table(
        ["Import", "Median ms", "Min", "Max", "Modules"],
        [
            [t["target"], t["total_ms"], t["min_ms"], t["max_ms"], t["modules"]]
            for t in data["targets"]
        ],
    )
    for t in data["targets"]:
        if t["target"] in ("pyeuropepmc", "pyeuropepmc.mcp.server"):
            lines += [f"### Largest self time: {t['target']}", ""]
            lines += table(
                ["Module", "Self ms"],
                [[f"`{m['module']}`", f"{m['self_ms']:.1f}"] for m in t["top_self_ms"]],
            )
    return lines


def md_memory(data: dict[str, Any]) -> list[str]:
    rows = [
        [process, step, s["rss_mb"], s["peak_rss_mb"], int(s["modules"])]
        for process in ("package", "mcp")
        for step, s in data[process].items()
    ]
    lines = ["## Memory", "", f"MCP tools registered: {data['tools']}", ""]
    lines += table(["Process", "Point", "RSS MB", "Peak RSS MB", "Modules"], rows)
    lines += table(["`python -c`", "Wall s"], [[k, v] for k, v in data["wall_s"].items()])
    return lines


def md_hotpaths(data: dict[str, Any]) -> list[str]:
    lines = ["## Hot paths", ""]
    lines += table(
        ["Case", "Bytes", "Median ms", "Min", "Max", "Runs"],
        [
            [
                c["case"],
                c.get("bytes", ""),
                c["median_ms"],
                c["min_ms"],
                c["max_ms"],
                c["repeats"],
            ]
            for c in data["cases"]
        ],
    )
    for case in (c for c in data["cases"] if c["profile"]):
        lines += [f"### Profile: {case['case']}", ""]
        lines += table(
            ["Function", "Calls", "Own ms", "Cumulative ms"],
            [
                [f"`{r['function']}`", r["calls"], r["own_ms"], r["cumulative_ms"]]
                for r in case["profile"]
            ],
        )
    return lines


def md_tests(data: dict[str, Any]) -> list[str]:
    lines = ["## Test suite", ""]
    lines += table(
        ["Measure", "Value"],
        [
            ["Wall time, s", data["wall_s"]],
            ["Wall time with coverage, s", data["coverage_wall_s"]],
            *[[k, v] for k, v in data["counts"].items()],
            ["Coverage (lines and branches), %", data["coverage_total_percent"]],
        ],
    )
    lines += table(
        ["Seconds", "Phase", "Test"],
        [[s["seconds"], s["phase"], f"`{s['test']}`"] for s in data["slowest"]],
    )
    lines += table(
        ["Module", "Statements", "Branches", "Covered %"],
        [
            [name, g["statements"], g["branches"], g["percent"]]
            for name, g in data["coverage_groups"].items()
        ],
    )
    return lines


def md_package(data: dict[str, Any]) -> list[str]:
    lines = ["## Package size", ""]
    lines += table(
        ["Artifact", "KB", "Files", "Unpacked KB"],
        [
            [a["name"], kb(a["bytes"]), a["files"], kb(a["unpacked_bytes"])]
            for a in (data["wheel"], data["sdist"])
        ],
    )
    for name in ("wheel", "sdist"):
        lines += [f"### File types in the {name}", ""]
        lines += table(
            ["Type", "Files", "KB"],
            [[k, v["files"], kb(v["bytes"])] for k, v in data[name]["by_type"].items()],
        )
    direct = data["direct_dependencies"]
    installed = data.get("installed")
    if not installed:
        lines += table(
            ["Install", "Direct dependencies"], [[k, len(v)] for k, v in direct.items()]
        )
        return lines
    lines += [f"pyeuropepmc installed: {mb(installed['pyeuropepmc_bytes'])} MB", ""]
    lines += table(
        ["Install", "Direct", "Distributions", "Added", "Added MB", "site-packages MB"],
        [
            [
                extra,
                len(direct[extra]),
                installed[extra]["distributions"],
                installed[extra]["added_distributions"],
                mb(installed[extra]["added_bytes"]),
                mb(installed[extra]["site_packages_bytes"]),
            ]
            for extra in ["base", *sorted(e for e in direct if e != "base")]
        ],
    )
    for extra in direct:
        lines += [f"### Largest distributions added by {extra}", ""]
        lines += table(
            ["Distribution", "Version", "MB"],
            [
                [k, v["version"], mb(v["bytes"])]
                for k, v in list(installed[extra]["added"].items())[:12]
            ],
        )
    lines += ["### Imports in the base install", ""]
    lines += table(
        ["Import", "Median ms", "Modules"],
        [[t["target"], t["total_ms"], t["modules"]] for t in installed["imports"]],
    )
    return lines


def markdown(result: dict[str, Any]) -> str:
    env = result["environment"]
    lines = [
        "# pyEuropePMC measurements",
        "",
        f"Commit {env['commit']}, {env['date']}, CPython {env['python']}, "
        f"{env['system']} {env['machine']}, {env['cores']} cores, load {env['load']}.",
        "",
    ]
    renderers = {
        "import": md_import,
        "memory": md_memory,
        "hotpaths": md_hotpaths,
        "tests": md_tests,
        "package": md_package,
    }
    for name in SECTIONS:
        if name in result:
            lines += renderers[name](result[name])
    return "\n".join(lines)


def environment(commit: str | None) -> dict[str, Any]:
    if commit is None:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False
        )
        commit = proc.stdout.strip() if proc.returncode == 0 else "unknown"
    return {
        "commit": commit,
        "date": time.strftime("%Y-%m-%d"),
        "python": platform.python_version(),
        "system": platform.system(),
        "machine": platform.machine(),
        "cores": os.cpu_count(),
        "load": [round(x, 1) for x in os.getloadavg()],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="pyEuropePMC performance and size benchmark")
    parser.add_argument("section", choices=("all", "report", *SECTIONS))
    parser.add_argument("--out", type=Path, default=ROOT / "benchmarks" / "perf_output")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--commit", help="commit to record when there is no .git directory")
    parser.add_argument(
        "--venvs",
        action="store_true",
        help="install the wheel and each extra into fresh environments",
    )
    parser.add_argument("--constraints", type=Path, help="pip constraints file for --venvs")
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)

    # Sections run one at a time accumulate in the same file.
    json_path = args.out / "perf.json"
    result = json.loads(json_path.read_text()) if json_path.exists() else {}
    if args.section != "report":
        result["environment"] = environment(args.commit)
        measures = {
            "import": measure_import,
            "memory": measure_memory,
            "hotpaths": measure_hotpaths,
            "tests": measure_tests,
            "package": measure_package,
        }
        for name in SECTIONS if args.section == "all" else (args.section,):
            print(f"measuring {name}", file=sys.stderr, flush=True)
            result[name] = measures[name](args)
            json_path.write_text(json.dumps(result, indent=1))
    (args.out / "perf.md").write_text(markdown(result))
    print(f"wrote {json_path} and {args.out / 'perf.md'}")


if __name__ == "__main__":
    main()
