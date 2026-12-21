#!/usr/bin/env python3
"""Run two installed AnTT kernels on a single, immutable elaboration.

The two processes must independently finish. As in the native 'both' command,
only the proved process prints expanded statements by default. Request
show_both to inspect a named proof through both kernels.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def contents(cache):
    files = {}
    for f in sorted(cache.rglob("*")):
        require(not f.is_symlink() and (f.is_file() or f.is_dir()), f"Bad cache entry {f}")
        files[f] = None if f.is_dir() else digest(f)
    require(any(files.values()), "Empty proof cache")
    return files


@contextmanager
def frozen(cache):
    require(cache.is_dir() and not cache.is_symlink(), "A real cache folder is required")
    initial = contents(cache)
    modes = {p: p.stat().st_mode & 0o777 for p in [cache, *initial]}
    key = hashlib.sha256(
        json.dumps([(str(f.relative_to(cache)), h) for f, h in initial.items()]).encode()
    ).hexdigest()
    try:
        for p, mode in modes.items():
            p.chmod(mode & ~0o222)
        yield key
        require(initial == contents(cache), "Cache changed between checks")
    finally:
        for p, mode in modes.items():
            if p.exists() and not p.is_symlink():
                p.chmod(mode)


def accepted(header, kernel, last, code=0):
    require(code == 0 and last.strip() == "passed", f"{kernel}: exit {code}, last line {last[:140]}")
    require(re.findall(r"^kernel: (\w+)$", header, re.M) == [kernel], f"Unexpected kernel {kernel}")
    counts = re.findall(r"^checked: (\d+) items?$", header, re.M)
    modules = re.findall(r"(\d+) modules? checked; not checked: ([^;]+);", header)
    require(
        len(counts) == len(modules) == 1 and int(counts[0]) > 0 and int(modules[0][0]) > 0,
        "Missing or repeated count",
    )
    require(
        modules[0][1] == "0 files with statements alone, 0 second files with the same items",
        "Incomplete kernel check",
    )
    require(
        "not checked:" not in header.replace("not checked: " + modules[0][1] + ";", "", 1),
        "Additional omissions",
    )
    return {"items": int(counts[0]), "modules": int(modules[0][0])}


def pair(cache, verify, expected=None, parallel=True):
    def run(kernel):
        start = time.time()
        result = verify(kernel)
        return dict(result, start=start, end=time.time())

    with frozen(cache) as h:
        with ThreadPoolExecutor(max_workers=2 if parallel else 1) as pool:
            futures = {k: pool.submit(run, k) for k in ("new", "proved")}
            results = {k: f.result() for k, f in futures.items()}
        a, b = results.values()
        require(a["items"] == b["items"] and a["modules"] == b["modules"], "Different kernel counts")
        require(expected is None or a["items"] == expected, "Unexpected kernel count")
        if parallel:
            require(max(a["start"], b["start"]) < min(a["end"], b["end"]), "Kernel runs did not overlap")
    return {"cache_sha256": h, "parallel": parallel, "kernels": results}


def run_pair(cache, common, expected=None, parallel=True, show=(), echo=True, show_both=False):
    reports = {}

    def verify(kernel):
        args = ["antt-core", "--kernel", kernel, *common]
        if kernel == "proved" or show_both:
            for name in show:
                args.extend(["--show", name])
        p = subprocess.run([*args, str(cache)], stdout=subprocess.PIPE, text=True)
        info = accepted(p.stdout, kernel, p.stdout.rstrip().split("\n")[-1], p.returncode)
        reports[kernel] = p.stdout
        return info

    result = pair(cache, verify, expected, parallel)
    if echo:
        # Keep the timing line and both reports on one stream. Container
        # clients may interleave stdout and stderr between individual writes.
        sys.stdout.write("Kernel verification " + json.dumps(result, sort_keys=True) + "\n")
        for k in ("new", "proved"):
            sys.stdout.write(reports[k])
        sys.stdout.flush()
    return result
