#!/usr/bin/env python3
"""Parity check: convert.sh and convert.py must write the same definitions.

Usage: python3 -I tests/parity.py [--variant crlf|noeol] <path to betaflight/config checkout> [board ...]

--variant converts a copy of every config first (CRLF line ends, or no final
newline) to test input the reference configs do not hold.

With no board, every configs/<MFR>/<BOARD>/config.h is converted. Both tools run
offline: convert.py reads TARGET_CONVERT_CONFIG_DIR, convert.sh gets a stub wget
that serves the same checkout. Compared files: target.h, resources/config.h and
resources/open-items.txt (as a sorted list). Whitespace runs outside double-quoted
strings and character literals are collapsed; blank lines, string contents and config.h bytes are compared
exactly. Exit status 1 on any other difference.
"""

import concurrent.futures
import difflib
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STUB_WGET = """#!/bin/sh
# stub for convert.sh: serves a local betaflight/config checkout
out=""
url=""
while [ $# -gt 0 ]; do
    case "$1" in
        -O) out="$2"; shift 2 ;;
        -qO-) out="-"; shift ;;
        -*) shift ;;
        *) url="$1"; shift ;;
    esac
done
case "$url" in
    *git/trees/*) src="$PARITY_TREE" ;;
    *configs/*/config.h) src="$PARITY_CONFIG_DIR/configs/${url##*configs/}" ;;
    *) exit 1 ;;
esac
[ -f "$src" ] || exit 1
if [ "$out" = "-" ]; then cat "$src"; else cp "$src" "$out"; fi
"""


LITERAL = re.compile(r'("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')')


def squeeze(line):
    """Collapse whitespace runs outside double-quoted strings and character literals."""
    parts = LITERAL.split(line)
    return "".join(p if i % 2 else re.sub(r"[ \t\r]+", " ", p) for i, p in enumerate(parts)).strip()


def norm_lines(path, sort=False, exact=False):
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        raw = f.read().decode("latin-1")
    if exact:
        return [raw]
    out = [squeeze(ln) for ln in raw.split("\n")]
    return sorted(ln for ln in out if ln) if sort else out


PROGRESS = re.compile(r"(creating |resolving manufacturer|manufacturer: |downloading|MCU: |config\.h: )")


def run(cmd, env, cwd):
    p = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True, errors="replace")
    if not p.returncode:
        return 0, []
    lines = [ln for ln in p.stdout.split("\n") if ln and not PROGRESS.match(ln)]
    return p.returncode, lines[-2:]


def compare(board, work, env_sh, env_py):
    dir_sh = os.path.join(work, "sh")
    dir_py = os.path.join(work, "py")
    os.makedirs(dir_sh, exist_ok=True)
    os.makedirs(dir_py, exist_ok=True)
    rc_sh, msg_sh = run(["bash", os.path.join(ROOT, "convert.sh"), board, dir_sh], env_sh, ROOT)
    rc_py, msg_py = run([sys.executable, "-I", os.path.join(ROOT, "convert.py"), board, dir_py], env_py, ROOT)
    diffs = []
    if rc_sh != rc_py:
        diffs.append(f"exit status: convert.sh={rc_sh} convert.py={rc_py}")
    elif msg_sh != msg_py:
        diffs.append(f"abort message: convert.sh={msg_sh} convert.py={msg_py}")
    for rel, sort, exact in (("target.h", False, False), ("resources/config.h", False, True),
                             ("resources/open-items.txt", True, False)):
        a = norm_lines(os.path.join(dir_sh, board, rel), sort, exact)
        b = norm_lines(os.path.join(dir_py, board, rel), sort, exact)
        if a != b:
            if a is None or b is None:
                diffs.append(f"{rel}: written by {'convert.sh' if b is None else 'convert.py'} only")
            else:
                diffs.extend(difflib.unified_diff(a, b, f"convert.sh {rel}", f"convert.py {rel}", lineterm="", n=0))
    return board, rc_sh, diffs


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    argv = list(argv)
    variant = None
    if argv[1] == "--variant":
        if len(argv) < 4 or argv[2] not in ("crlf", "noeol"):
            print(__doc__)
            return 2
        variant = argv[2]
        del argv[1:3]
    cfg = os.path.abspath(argv[1])
    boards = argv[2:]
    if variant:
        variant_tmp = tempfile.TemporaryDirectory(prefix="parity-variant-")
        vdir = variant_tmp.name
        shutil.copytree(os.path.join(cfg, "configs"), os.path.join(vdir, "configs"))
        for dp, _, fns in os.walk(os.path.join(vdir, "configs")):
            for fn in fns:
                if fn == "config.h":
                    fp = os.path.join(dp, fn)
                    data = open(fp, "rb").read()
                    if variant == "crlf":
                        data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                    elif variant == "noeol":
                        data = data.rstrip(b"\n")
                    open(fp, "wb").write(data)
        cfg = vdir
    root = os.path.join(cfg, "configs")
    listing = []
    for mfr in sorted(os.listdir(root)):
        mdir = os.path.join(root, mfr)
        if os.path.isdir(mdir):
            for b in sorted(os.listdir(mdir)):
                if os.path.isfile(os.path.join(mdir, b, "config.h")):
                    listing.append((mfr, b))
    if not boards:
        boards = [b for _, b in listing]

    with tempfile.TemporaryDirectory() as tmp:
        bindir = os.path.join(tmp, "bin")
        os.makedirs(bindir)
        stub = os.path.join(bindir, "wget")
        with open(stub, "w") as f:
            f.write(STUB_WGET)
        os.chmod(stub, 0o755)
        tree = os.path.join(tmp, "tree.json")
        with open(tree, "w") as f:
            f.write("\n".join(f'"path": "configs/{m}/{b}/config.h",' for m, b in listing) + "\n")

        env_sh = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"],
                      PARITY_TREE=tree, PARITY_CONFIG_DIR=cfg)
        env_sh.pop("TARGET_CONVERT_CONFIG_DIR", None)
        env_py = dict(os.environ, TARGET_CONVERT_CONFIG_DIR=cfg)

        results = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            futs = []
            for i, b in enumerate(boards):
                work = os.path.join(tmp, f"w{i}")
                futs.append(ex.submit(compare, b, work, env_sh, env_py))
            for fu in futs:
                results.append(fu.result())

    bad = [(b, d) for b, _, d in results if d]
    converted = sum(1 for _, rc, d in results if rc == 0)
    aborted = len(results) - converted
    print(f"boards: {len(results)}  converted: {converted}  aborted by both: {aborted - sum(1 for b, d in bad if any(x.startswith('exit status') for x in d))}  differing: {len(bad)}")
    for b, d in bad:
        print(f"--- {b}")
        for line in d[:40]:
            print(line)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
