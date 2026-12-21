#!/usr/bin/env python3
"""Make a new stock AnTT project with an editable, quoted Lean source overlay."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from lean_strings import LEAN_TEXT, fold, stock_file

EXTENSIONS = ["nat", "char", "string"]
AXIOMS = ["Prim.Axiom.ac", "Prim.Axiom.lem", "ml.Base.Choice.eps"]


def layout(text, edit=None):
    """Layout a single translated module. None means it has no overlay."""
    if edit is None and "Char-of_nat" not in text and "String-of_list" not in text:
        return text, None, {}
    counts = Counter()
    readable = fold(text, counts) if edit is None else edit
    if readable == text:
        return text, None, counts
    compiled = stock_file(readable)
    return compiled, readable, counts


def file(job):
    source, out, edits, rel, reading = job
    raw = (source / rel).read_bytes()
    overlay = Path(str(rel) + ".in")
    edited = edits and (edits / overlay).exists()
    if edited and ((edits / overlay).is_symlink() or not (edits / overlay).resolve().is_relative_to(edits)):
        raise ValueError(f"Invalid overlay path {overlay}")
    if edited or b"Char-of_nat" in raw or b"String-of_list" in raw:
        try:
            code, readable, counts = layout(raw.decode("utf-8"), (edits / overlay).read_text("utf-8") if edited else None)
        except ValueError as e:
            raise ValueError(f"{rel}: {e}") from e
        data = code.encode("utf-8")
    else:
        data, readable, counts = raw, None, Counter()
    if readable is not None:
        if rel.as_posix() in ("src/Lib.antt", "src/Init/Prelude.antt"):
            raise ValueError(f"The text helper cannot depend on itself in {rel}")
        if reading:
            target = out / "reading" / overlay
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(readable, encoding="utf-8")
        counts["changed"] += 1
    path = out / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return counts, data.startswith(b"from ml.LeanText use ")


def enable(src):
    """Write the stock definitions once. Only for the ordinary ml bridge."""
    prelude = (src / "Init/Prelude.antt").read_text("utf-8")
    for name in ("Char-of_nat", "String-of_list"):
        if not re.search(r"^(?:abbrev )?pub " + name + r" :", prelude, re.M):
            raise ValueError(f"Translated Prelude does not provide {name}")
    helper = src / "LeanText.antt"
    root = src / "Lib.antt"
    if helper.exists() or not root.is_file():
        raise ValueError("Expected a fresh ml library with no LeanText module")
    helper.write_text(LEAN_TEXT, encoding="utf-8")
    root.write_text(root.read_text("utf-8").rstrip("\n") + "\npub mod LeanText\n", encoding="utf-8")


def convert(source, target, edits=None, jobs=1, reading=True):
    """Never overwrite an archive or mistake an earlier cache for a check."""
    source = source.resolve()
    target = target.absolute()
    edits = edits.resolve() if edits else None
    if target.exists() or target.is_symlink() or target.resolve().is_relative_to(source):
        raise ValueError("Choose a new output directory outside the input project")
    if not 1 <= jobs <= 256:
        raise ValueError("A positive, bounded worker count is required")
    config = json.loads((source / "antt-project.json").read_text("utf-8"))
    if config.get("name") != "ml" or config.get("native-extensions") != ["nat"]:
        raise ValueError("Input must be an unmodified ml bridge project with native nat only")
    files = []
    for path in (source / "src").rglob("*"):
        if path.is_symlink() or not path.resolve().is_relative_to(source):
            raise ValueError(f"Unexpected link {path}")
        if path.is_file():
            if path.suffix != ".antt":
                raise ValueError(f"Unexpected project file {path}")
            files.append(path.relative_to(source))
    if Path("src/Lib.antt") not in files or Path("src/LeanText.antt") in files:
        raise ValueError("Expected an unmodified ml project with src/Lib.antt")
    if edits:
        supplied = {p.relative_to(edits) for p in edits.rglob("*.antt.in")}
        if not supplied or supplied - {Path(str(p) + ".in") for p in files}:
            raise ValueError("Missing overlay or unexpected module in the edits directory")
    target.parent.mkdir(parents=True, exist_ok=True)
    total = Counter()
    needed = False
    with TemporaryDirectory(dir=target.parent, prefix=".quoted-") as tmp:
        output = Path(tmp) / "project"
        work = ((source, output, edits, rel, reading) for rel in sorted(files))
        with ProcessPoolExecutor(max_workers=jobs) if jobs > 1 else nullcontext() as pool:
            rows = pool.map(file, work, chunksize=8) if pool else map(file, work)
            for counts, uses in rows:
                total.update(counts)
                needed |= uses
        if needed:
            enable(output / "src")
            config["native-extensions"] = EXTENSIONS
        (output / "antt-project.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        if target.exists() or target.is_symlink():
            raise FileExistsError(target)
        output.rename(target)
    total["files"] = len(files)
    return dict(total)


def check(folder, jobs, workers, memory="6GiB", expected=None):
    """Use stock programs. Never let an input manifest expand the axiom policy."""
    import kernel_pair
    if not 1 <= jobs <= 256 or not 1 <= workers <= 256:
        raise ValueError("Use between 1 and 256 workers")
    folder = folder.resolve()
    config = json.loads((folder / "antt-project.json").read_text("utf-8"))
    extensions = config["native-extensions"]
    if extensions not in (["nat"], EXTENSIONS) or sorted(config["axioms"]) != sorted(AXIOMS):
        raise ValueError("Unexpected extension or axiom list")
    common = ["--memory-limit", memory, "--step-limit", "500000000"]
    with TemporaryDirectory(prefix="elaboration-", dir=folder) as tmp:
        front = subprocess.run(
            ["antt", "check", "-j", str(jobs), *common, "src"], cwd=folder,
            env={**os.environ, "ANTT_CACHE_DIR": tmp}, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        if (front.returncode or "1 library checked together:" not in front.stdout
                or re.search(r"\b[1-9]\d* (?:rejected|with holes|not\b)", front.stdout)):
            raise ValueError(f"Elaboration failed ({front.returncode})\n{front.stdout[-3000:]}")
        return kernel_pair.run_pair(
            Path(tmp), ["-j", str(workers), *common, "--arena-nodes", "1073741823",
                        "--allow-native-ext", ",".join(extensions), "--allow-axioms", ",".join(AXIOMS)],
            expected=expected, parallel=True, echo=False,
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path, help="unmodified extracted ml project")
    p.add_argument("output", type=Path, help="new output directory")
    p.add_argument("--edits", type=Path, help="edited reading/ directory from a previous run")
    p.add_argument("--stock-only", action="store_true", help="omit the editable mirror")
    p.add_argument("-j", "--jobs", type=int, default=1, help="threads or processes for layout and elaboration")
    p.add_argument("--check", action="store_true", help="elaborate and run both stock kernels in parallel")
    p.add_argument("--workers", type=int, help="threads per kernel, defaults to half of -j, rounded down")
    p.add_argument("--memory", default="6GiB", help="task memory limit for AnTT")
    args = p.parse_args()
    if args.workers is not None and not 1 <= args.workers <= 256:
        p.error("--workers must be positive and at most 256")
    try:
        result = convert(args.source, args.output, args.edits, args.jobs, not args.stock_only)
        print("Generated", json.dumps(result, sort_keys=True), flush=True)
        if args.check:
            audit = check(args.output, args.jobs, args.workers or max(1, args.jobs // 2), args.memory)
            print("Both kernels passed", json.dumps(audit, sort_keys=True), flush=True)
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        p.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
