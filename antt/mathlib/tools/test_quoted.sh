#!/usr/bin/env bash
# Integration test with the matching Lean toolchain and the stock AnTT programs.
set -euo pipefail
tools=$(cd "$(dirname "$0")" && pwd)
antt=$(cd "$tools/../.." && pwd)
: "${TR_OV:?Set TR_OV to the overrides.dump for this Lean bridge}"
export TR_OV=$(realpath "$TR_OV")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
export LEAN_PATH="$work${LEAN_PATH:+:$LEAN_PATH}" TR_THREADS="${JOBS:-2}" JOBS="${JOBS:-2}"
cp "$tools/translate/ReadingDemo.lean" .
lean -o ReadingDemo.olean ReadingDemo.lean
names=(ReadingDemo.words ReadingDemo.sameName ReadingDemo.empty ReadingDemo.mixed)
printf '%s\n' "${names[@]}" > names
lean-dump lean.dump -i ReadingDemo -f names
mkdir -p original/out formatted
lean-to-antt run lean.dump original/out "$tools/translate/base" "${names[@]}"
cp -R original/out formatted/out
python3 -B "$tools/check.py" --expanded original "$antt" "${names[@]}"
python3 -B "$tools/check.py" formatted "$antt" "${names[@]}"
test ! -s formatted/left-out.tsv
python3 -B "$tools/quote_project.py" original/tree reread \
  --edits formatted/tree/reading -j "$JOBS" --check
diff -r formatted/tree/src reread/src
cp -R formatted/tree/reading edited
python3 -B - <<'PY'
import json
from pathlib import Path

def receipt(folder):
    pair = json.loads(Path(folder, "kernels.json").read_text())
    assert pair["parallel"] is True
    a, b = pair["kernels"].values()
    assert a["items"] == b["items"]
    assert min(a["end"], b["end"]) > max(a["start"], b["start"])
    return a["items"]

assert receipt("formatted") == receipt("original") + 6
p = Path("edited/src/ReadingDemo.antt.in")
text = p.read_text(encoding="utf-8")
assert text.count("אַהֲרֹן") >= 2
assert "אַהֲרֹן" not in Path("reread/src/ReadingDemo.antt").read_text(encoding="utf-8")
p.write_text(text.replace("אַהֲרֹן", "בַהֲרֹן", 1), encoding="utf-8")
PY
if python3 -B "$tools/quote_project.py" original/tree changed \
    --edits edited -j "$JOBS" --check >changed.log 2>&1; then
    echo "The proof survived a changed letter" >&2
    exit 1
fi
grep -F "TypeMismatch" changed.log | grep -F "same_name" || { tail -20 changed.log >&2; exit 1; }
echo "Both layouts passed and a wrong letter failed."
