#!/usr/bin/env python3
"""Golden-file test for convert.py.

Usage: python3 -I tests/golden.py <path to betaflight/config checkout> [--update]

Converts the boards named in BOARDS and compares
target.h and open-items.txt with the stored copies. The comparison skips the
"// Commit:" line trailing whitespace and trailing blank lines. The golden files belong to one betaflight/config revision,
recorded in tests/golden/REVISION.txt; another revision stops the test with
status 2, because a changed reference config would fail it for the wrong reason.
"""

import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOLDEN = os.path.join(ROOT, "tests", "golden")
BOARDS = ["FOXEERF722V4", "TUNERCF405", "TMOTORF7", "PYRODRONEF7", "SKYSTARSF405AIO", "MATEKH743"]
FILES = ["target.h", "resources/open-items.txt"]


def read(path):
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="latin-1", newline="") as f:
        lines = [ln.rstrip() for ln in f.read().split("\n")]
    lines = [ln for ln in lines if not ln.startswith("// Commit:")]
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cfg = os.path.abspath(argv[1])
    update = "--update" in argv[2:]
    rev = subprocess.run(["git", "-C", cfg, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    rev_file = os.path.join(GOLDEN, "REVISION.txt")
    if update:
        os.makedirs(GOLDEN, exist_ok=True)
        with open(rev_file, "w") as f:
            f.write(rev + "\n")
    else:
        with open(rev_file) as f:
            want = f.read().strip()
        if rev != want:
            print(f"betaflight/config is at {rev[:8]}, golden files belong to {want[:8]}: skipped")
            return 2
    env = dict(os.environ, TARGET_CONVERT_CONFIG_DIR=cfg)
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        for board in BOARDS:
            p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "convert.py"), board, tmp],
                               env=env, cwd=ROOT, capture_output=True, text=True)
            if p.returncode != 0:
                print(f"FAIL {board}: convert.py exit {p.returncode}")
                failed += 1
                continue
            for rel in FILES:
                got = read(os.path.join(tmp, board, rel))
                gold_path = os.path.join(GOLDEN, board, rel)
                if update:
                    if got is None and os.path.exists(gold_path):
                        print(f"obsolete golden file, remove it by hand: {gold_path}")
                        failed += 1
                    if got is not None:
                        os.makedirs(os.path.dirname(gold_path), exist_ok=True)
                        with open(gold_path, "w", encoding="latin-1", newline="") as f:
                            f.write("\n".join(got) + "\n")
                    continue
                if got != read(gold_path):
                    print(f"FAIL {board}: {rel} differs from the golden file")
                    failed += 1
    print(("updated" if update else f"boards: {len(BOARDS)}  failed: {failed}"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
