#!/usr/bin/env python3
"""geo_refresh.py - One-click refresh pipeline for the vault's offline Location Atlas.

Chains:
  1. geo_schema.py apply [--apply]
  2. geo_coords.py --terrestrial --wikidata [--apply]   (skipped with --no-network)
  3. geo_backfill.py [--apply]
  4. geo_schema.py export                               (skipped with --check)
  5. build_geo_atlas.py [--check]

Usage:
    python3 -B .wiki/geo_refresh.py                 # full refresh + rebuild HTML
    python3 -B .wiki/geo_refresh.py --no-network    # offline-only refresh + rebuild HTML
    python3 -B .wiki/geo_refresh.py --no-network --check  # non-destructive dry-run check
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from typing import Sequence

WIKI_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(WIKI_DIR, ".."))


def build_pipeline(
    *, no_network: bool = False, check_only: bool = False
) -> list[tuple[str, list[str]]]:
    """Return ordered (label, argv) steps for the refresh pipeline."""
    py = [sys.executable, "-B"]
    steps: list[tuple[str, list[str]]] = []

    if check_only:
        steps.append(("geo_schema apply (dry-run)", py + [os.path.join(WIKI_DIR, "geo_schema.py"), "apply"]))
        if not no_network:
            steps.append((
                "geo_coords --terrestrial --wikidata (dry-run)",
                py + [os.path.join(WIKI_DIR, "geo_coords.py"), "--terrestrial", "--wikidata"],
            ))
        steps.append(("geo_backfill (dry-run)", py + [os.path.join(WIKI_DIR, "geo_backfill.py")]))
        steps.append(("build_geo_atlas --check", py + [os.path.join(WIKI_DIR, "build_geo_atlas.py"), "--check"]))
    else:
        steps.append((
            "geo_schema apply --apply",
            py + [os.path.join(WIKI_DIR, "geo_schema.py"), "apply", "--apply"],
        ))
        if not no_network:
            steps.append((
                "geo_coords --terrestrial --wikidata --apply",
                py + [os.path.join(WIKI_DIR, "geo_coords.py"), "--terrestrial", "--wikidata", "--apply"],
            ))
        steps.append((
            "geo_backfill --apply",
            py + [os.path.join(WIKI_DIR, "geo_backfill.py"), "--apply"],
        ))
        steps.append((
            "geo_schema export",
            py + [os.path.join(WIKI_DIR, "geo_schema.py"), "export"],
        ))
        steps.append((
            "build_geo_atlas",
            py + [os.path.join(WIKI_DIR, "build_geo_atlas.py")],
        ))
        steps.append((
            "build_geo_atlas --check",
            py + [os.path.join(WIKI_DIR, "build_geo_atlas.py"), "--check"],
        ))

    return steps


def run_step(label: str, cmd: Sequence[str], *, cwd: str = ROOT) -> int:
    """Execute one pipeline step, streaming output and reporting elapsed time."""
    t0 = time.monotonic()
    print(f"==> {label}", flush=True)
    proc = subprocess.run(list(cmd), cwd=cwd)
    dt_s = time.monotonic() - t0
    if proc.returncode != 0:
        print(f"FAILED ({proc.returncode}) after {dt_s:.1f}s: {label}", file=sys.stderr, flush=True)
        return proc.returncode
    print(f"    OK ({dt_s:.1f}s)", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="One-click refresh pipeline for the vault's offline Location Atlas."
    )
    ap.add_argument(
        "--no-network",
        action="store_true",
        help="Skip Wikipedia/Wikidata coordinate geocoding (100% local offline run).",
    )
    ap.add_argument(
        "--check",
        action="store_true",
        help="Non-destructive dry-run verification without modifying notes or overwriting HTML.",
    )
    args = ap.parse_args(argv)

    t_start = time.monotonic()
    steps = build_pipeline(no_network=args.no_network, check_only=args.check)
    for label, cmd in steps:
        rc = run_step(label, cmd, cwd=ROOT)
        if rc != 0:
            return rc

    total_s = time.monotonic() - t_start
    mode = "CHECK OK" if args.check else "REFRESH OK"
    net = "offline" if args.no_network else "with-coords"
    print(f"\n{mode} ({net}, {len(steps)} steps in {total_s:.1f}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
