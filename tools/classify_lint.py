#!/usr/bin/env python3
"""Classify obsidian-wiki lint "broken_links" into actionable vs. known-noise.

Background: the lint tool cannot see root notes (<vault root>/<Name>.md), so every
[[Root Note]] link inside a category page is reported "broken". AGENTS.md
documents this, but at scale the raw count (~1000+) drowns the handful of real
breaks. This classifier splits findings into:

  ROOT_NOTE_OK   target exists as a root note           -> valid, per AGENTS.md
  ATTACHMENT     target looks like an embed/attachment  -> check manually
                 (Obsidian resolves these via attachment settings, not paths)
  REAL_BREAK     target resolves nowhere               -> fix these
  AMBIGUOUS      multiple candidates (root + category)  -> look, don't guess

Usage (from the vault's .wiki/):
    obsidian-wiki lint . --json 2>/dev/null | python3 classify_lint.py -
  or:
    python3 classify_lint.py /tmp/lint.json
Options:
    --vault PATH   vault root override (default: parent of this script's dir)
    --quiet        print only REAL_BREAK and AMBIGUOUS rows

Read-only. Never edits anything. Exit code 0 always (reporting tool);
grep for REAL_BREAK in CI-style checks if needed.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from collections import Counter

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_VAULT = HERE.parent  # .wiki/ -> vault root
CATEGORIES = ("Concepts", "References", "Skills", "Synthesis", "Projects", "Journal")
CATEGORY_MAP = {c.lower(): c for c in CATEGORIES}

ATTACHMENT_RE = re.compile(
    r"\.(png|jpe?g|gif|webp|bmp|svg|pdf|mp[34]|mov|wav|ogg|m4a|canvas|base)$", re.I
)


def normalize(stem: str) -> str:
    """De-slug a note title for matching: casefold, drop non-alphanumerics (Unicode-safe).
    'Example Entity' -> 'exampleentity'; tool slug 'example-entity' matches."""
    return re.sub(r"[\W_]+", "", stem.casefold(), flags=re.UNICODE)


def load_root_index(vault: pathlib.Path) -> dict[str, str]:
    # normalized key -> real stem, so we can report the actual note name
    return {normalize(p.stem): p.stem for p in vault.glob("*.md") if normalize(p.stem)}


def load_category_index(vault: pathlib.Path) -> dict[str, list[str]]:
    """normalized stem -> [category/relative paths] for folder notes."""
    idx: dict[str, list[str]] = {}
    for cat in CATEGORIES:
        d = vault / cat
        if not d.is_dir():
            continue
        for p in d.rglob("*.md"):
            key = normalize(p.stem)
            if not key:
                continue
            rel = str(p.relative_to(vault))
            idx.setdefault(key, []).append(rel)
    return idx


def classify(
    target: str,
    roots: dict[str, str],
    cats: dict[str, list[str]],
    vault: pathlib.Path | None = None,
) -> str:
    v = vault if vault is not None else DEFAULT_VAULT
    t = target.strip().replace("\\", "/")
    if not t:
        return "EMPTY_TARGET"
    if ATTACHMENT_RE.search(t):
        return "ATTACHMENT"
    # explicit category-path links: [[References/foo]] etc.
    if "/" in t:
        cand = t if t.lower().endswith(".md") else t + ".md"
        if (v / cand).exists() or (v / t).exists():
            return "CATEGORY_PATH_OK"
        parts = t.split("/")
        real_cat = CATEGORY_MAP.get(parts[0].lower())
        if real_cat:
            rel_tail = "/".join(parts[1:])
            tail_md = rel_tail if rel_tail.lower().endswith(".md") else rel_tail + ".md"
            if (v / real_cat / tail_md).exists():
                return "CATEGORY_PATH_OK"
            stem_key = normalize(parts[-1].removesuffix(".md"))
            if stem_key and any(
                p.startswith(real_cat + "/") for p in cats.get(stem_key, ())
            ):
                return "CATEGORY_PATH_OK"
        return "REAL_BREAK"
    key = normalize(t.removesuffix(".md"))
    if not key:
        return "REAL_BREAK"
    in_root = key in roots
    in_cat = key in cats
    if in_root and in_cat:
        return "AMBIGUOUS"
    if in_root:
        return "ROOT_NOTE_OK"
    if in_cat:
        return "CATEGORY_PAGE_OK"
    return "REAL_BREAK"


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "lint_json",
        nargs="?",
        default="-",
        help="path to `obsidian-wiki lint --json` output, or - for stdin",
    )
    ap.add_argument("--vault", default=str(DEFAULT_VAULT))
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    raw = sys.stdin.read() if args.lint_json == "-" else pathlib.Path(args.lint_json).read_text()
    data = json.loads(raw)
    findings = data.get("findings", data)
    broken = findings.get("broken_links", [])
    if not isinstance(broken, list):
        print("no broken_links list found in lint output", file=sys.stderr)
        return 2

    vault = pathlib.Path(args.vault).resolve()
    roots = load_root_index(vault)
    cats = load_category_index(vault)

    rows: list[tuple[str, str, str]] = []
    counts: Counter = Counter()
    for item in broken:
        page = item.get("page", "?")
        target = item.get("target", "")
        cls = classify(target, roots, cats, vault=vault)
        counts[cls] += 1
        rows.append((cls, page, target))

    order = {
        "REAL_BREAK": 0,
        "AMBIGUOUS": 1,
        "ATTACHMENT": 2,
        "EMPTY_TARGET": 3,
        "CATEGORY_PATH_OK": 4,
        "CATEGORY_PAGE_OK": 5,
        "ROOT_NOTE_OK": 6,
    }
    rows.sort(key=lambda r: (order.get(r[0], 9), r[1], r[2]))

    if not args.quiet:
        print(f"lint broken_links total: {len(broken)}")
        for cls in sorted(counts, key=lambda c: order.get(c, 9)):
            print(f"  {counts[cls]:>5}  {cls}")
        print()
        print("Legend: ROOT_NOTE_OK / CATEGORY_PAGE_OK / CATEGORY_PATH_OK are valid per")
        print("AGENTS.md (tool cannot see root notes). ATTACHMENT = embeds Obsidian")
        print("resolves via attachment settings - verify a sample manually once.")
        print("Fix REAL_BREAK; inspect AMBIGUOUS by hand.\n")

    for cls, page, target in rows:
        if args.quiet and cls not in ("REAL_BREAK", "AMBIGUOUS"):
            continue
        if not args.quiet and cls in ("ROOT_NOTE_OK", "CATEGORY_PATH_OK", "CATEGORY_PAGE_OK"):
            continue
        print(f"{cls:<18} {page:<50} -> [[{target}]]")

    n_real = counts.get("REAL_BREAK", 0) + counts.get("AMBIGUOUS", 0)
    print(f"\nactionable: {n_real} (REAL_BREAK + AMBIGUOUS)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
