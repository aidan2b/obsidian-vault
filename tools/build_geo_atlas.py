#!/usr/bin/env python3
"""Bundle the vault's offline Location Atlas into _Meta/geo/vault-atlas.html.

Loads Natural Earth 50m/110m boundaries, Admin-1 polygons, vault geo notes, and
bidirectional entity links via atlas.data, injects atlas/styles.css and
atlas/js/*.js (in sorted filename order) into atlas/template.html, and writes
a single self-contained, 100% offline HTML file.

Usage:
    python3 -B .wiki/build_geo_atlas.py
    python3 -B .wiki/build_geo_atlas.py --stats-only
    python3 -B .wiki/build_geo_atlas.py --check
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from typing import Any

# Ensure .wiki/ is importable whether run as a script or imported as a module.
_WIKI_DIR = os.path.dirname(os.path.abspath(__file__))
if _WIKI_DIR not in sys.path:
    sys.path.insert(0, _WIKI_DIR)

from atlas.data import (  # noqa: E402
    OUT_HTML,
    ROOT,
    AtlasData,
    load_atlas_data,
    safe_json_dumps,
)

ATLAS_DIR = os.path.join(_WIKI_DIR, "atlas")
TEMPLATE_PATH = os.path.join(ATLAS_DIR, "template.html")
STYLES_PATH = os.path.join(ATLAS_DIR, "styles.css")
JS_DIR = os.path.join(ATLAS_DIR, "js")

PLACEHOLDER_RE = re.compile(
    r"__(?:STYLES|SCRIPTS|WORLD|ADMIN1|NOTES|ENTITIES|GENERATED|VAULT)__"
)
EXTERNAL_URL_RE = re.compile(r"https?://[^\s\"'<>\\]+", re.IGNORECASE)

REQUIRED_TEMPLATE_IDS = (
    "stage",
    "cv",
    "hud-tl",
    "btn-globe",
    "btn-flat",
    "btn-heat",
    "btn-labels",
    "btn-rings",
    "btn-grid",
    "btn-borders",
    "btn-radius",
    "btn-timeline",
    "btn-cmd",
    "btn-export",
    "btn-theme",
    "btn-help",
    "btn-sidebar",
    "ent-banner",
    "radius-banner",
    "timeline-bar",
    "tl-hist",
    "tl-min",
    "tl-max",
    "tl-label",
    "tl-presets",
    "tl-undated",
    "tl-reset",
    "tl-close",
    "hud-bl",
    "legend",
    "scale-bar",
    "scale-line",
    "scale-label",
    "cur-ll",
    "cur-zoom",
    "cur-pins",
    "hud-br",
    "btn-zin",
    "btn-zout",
    "btn-reset",
    "tip",
    "side-resizer",
    "side",
    "tabs",
    "tab-places",
    "tab-entities",
    "tab-saved",
    "crumbs",
    "controls",
    "search",
    "kpis",
    "list",
    "inspector",
    "stats",
    "help-modal",
    "cmd-modal",
    "cmd-input",
    "cmd-results",
    "btn-close-cmd",
    "toast",
)


def _escape_js_string(value: str) -> str:
    """Escape a string for safe embedding inside double quotes in JS."""
    return json.dumps(value, ensure_ascii=False)[1:-1].replace("</", "<\\/")


def load_assets(
    atlas_dir: str = ATLAS_DIR,
) -> tuple[str, str, list[tuple[str, str]]]:
    """Read template.html, styles.css, and sorted js/*.js modules."""
    template_path = os.path.join(atlas_dir, "template.html")
    styles_path = os.path.join(atlas_dir, "styles.css")
    js_dir = os.path.join(atlas_dir, "js")

    if not os.path.isfile(template_path):
        raise FileNotFoundError(f"Missing template: {template_path}")
    if not os.path.isfile(styles_path):
        raise FileNotFoundError(f"Missing stylesheet: {styles_path}")

    with open(template_path, encoding="utf-8") as fh:
        template = fh.read()
    with open(styles_path, encoding="utf-8") as fh:
        styles = fh.read()

    js_paths = sorted(glob.glob(os.path.join(js_dir, "*.js")))
    if not js_paths:
        raise FileNotFoundError(f"No JS modules found in {js_dir}")

    scripts: list[tuple[str, str]] = []
    for path in js_paths:
        with open(path, encoding="utf-8") as fh:
            scripts.append((os.path.basename(path), fh.read()))

    return template, styles, scripts


def bundle_html(
    data: AtlasData,
    template: str,
    styles: str,
    scripts: list[tuple[str, str]],
) -> str:
    """Inject styles, scripts, and serialized payloads into template.html."""
    joined_scripts = "\n\n".join(
        f"/* === {name} === */\n{src.strip()}" for name, src in scripts
    )
    replacements = {
        "__STYLES__": styles.strip(),
        "__SCRIPTS__": joined_scripts,
        "__WORLD__": safe_json_dumps(data.world),
        "__ADMIN1__": safe_json_dumps(data.admin1),
        "__NOTES__": safe_json_dumps(data.notes),
        "__ENTITIES__": safe_json_dumps(data.entities),
        "__GENERATED__": _escape_js_string(data.generated),
        "__VAULT__": _escape_js_string(data.vault_name),
    }
    return PLACEHOLDER_RE.sub(lambda m: replacements[m.group(0)], template)


def check_bundle(html: str, template: str) -> list[str]:
    """Validate offline privacy, placeholder completeness, and template DOM contract."""
    errors: list[str] = []

    leftover = sorted(set(PLACEHOLDER_RE.findall(html)))
    if leftover:
        errors.append(f"Unreplaced template placeholders: {', '.join(leftover)}")

    ext_urls = EXTERNAL_URL_RE.findall(html)
    if ext_urls:
        sample = ", ".join(ext_urls[:5])
        errors.append(
            f"Found {len(ext_urls)} external URL(s) in bundle (offline invariant violated): {sample}"
        )

    missing_ids = [
        dom_id
        for dom_id in REQUIRED_TEMPLATE_IDS
        if f'id="{dom_id}"' not in template
    ]
    if missing_ids:
        errors.append(f"Missing required DOM IDs in template.html: {', '.join(missing_ids)}")

    return errors


def format_stats(
    data: AtlasData,
    *,
    out_path: str | None = None,
    byte_size: int | None = None,
    js_names: list[str] | None = None,
) -> str:
    """Format concise human-readable build statistics."""
    s = data.stats
    lines: list[str] = []
    if out_path and byte_size is not None:
        lines.append(f"wrote {out_path} ({byte_size / 1024:.0f} KB)")
    elif byte_size is not None:
        lines.append(f"bundle size: {byte_size / 1024:.0f} KB")
    if js_names:
        lines.append(f"assets: styles.css + {', '.join(js_names)}")
    lines.append(
        f"countries: {s['countries']} (50m={s['is_50m']})  "
        f"admin1: {s['admin1']}  "
        f"notes: {s['notes']}  "
        f"plotted: {s['plotted']}  "
        f"excerpts: {s['excerpts']}  "
        f"dated-notes: {s.get('notes_with_years', 0)}  "
        f"geo-links: {s['geo_links']}  "
        f"entities: {s['entities']} (dated={s.get('entities_with_years', 0)}, {s['entity_links']} links)"
    )
    return "\n".join(lines)


def build(
    *,
    root: str = ROOT,
    atlas_dir: str = ATLAS_DIR,
    out_path: str = OUT_HTML,
    write: bool = True,
) -> tuple[AtlasData, str, list[str]]:
    """Load data + assets, bundle HTML, validate, and optionally write output."""
    data = load_atlas_data(root=root)
    template, styles, scripts = load_assets(atlas_dir=atlas_dir)
    html = bundle_html(data, template, styles, scripts)
    errors = check_bundle(html, template)
    if write and not errors:
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(html)
    return data, html, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the offline Location Atlas (_Meta/geo/vault-atlas.html)."
    )
    parser.add_argument(
        "--stats-only",
        action="store_true",
        help="Load vault/geo data and print build stats without writing HTML.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate data, assets, template IDs, placeholders, and zero external URLs without writing HTML.",
    )
    parser.add_argument(
        "--output",
        default=OUT_HTML,
        help=f"Output HTML path (default: {OUT_HTML}).",
    )
    args = parser.parse_args(argv)

    if args.stats_only:
        data = load_atlas_data(root=ROOT)
        print(format_stats(data))
        return 0

    try:
        data, html, errors = build(
            root=ROOT,
            atlas_dir=ATLAS_DIR,
            out_path=args.output,
            write=not args.check,
        )
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    js_names = [
        os.path.basename(p)
        for p in sorted(glob.glob(os.path.join(JS_DIR, "*.js")))
    ]
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    if args.check:
        print("CHECK OK")
        print(
            format_stats(
                data,
                byte_size=len(html.encode("utf-8")),
                js_names=js_names,
            )
        )
        return 0

    print(
        format_stats(
            data,
            out_path=args.output,
            byte_size=os.path.getsize(args.output),
            js_names=js_names,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
