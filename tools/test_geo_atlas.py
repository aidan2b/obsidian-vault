#!/usr/bin/env python3
"""Comprehensive test suite for the vault's offline Location Atlas.

Covers:
1. Python data pipeline unit tests (Douglas-Peucker simplification, 50m/110m &
   Admin-1 loading, zero external URLs in excerpts, entity index build, bundler).
2. Compiled HTML offline privacy audit (zero http(s):// URLs, zero external
   <script src=> or <link rel="stylesheet" href=>, valid DOM IDs & placeholders).
3. JS syntax verification (`node --check`) on individual modules and the
   compiled bundle.
4. Headless Node VM behavioral & Canvas2D rendering suite against the compiled
   _Meta/geo/vault-atlas.html:
   - Exact live dataset counts (5,065 notes, 4,445 plotted, 242 50m countries,
     1,921 Admin-1 polygons, 17k+ entities).
   - Contested neutrality (Jerusalem, Gaza City, Hebron, Golan Heights, etc.
     strictly have spatialWkey === null).
   - 3D orthographic forward/inverse round-trip (< 1e-4 deg) + multi-angle
     3D & 2D draws with 0 NaN/Infinity/errors in both Dark and Light themes.
   - Strict Z-order invariants:
     (a) Admin-1 polygon fill draws strictly BEFORE region dot halos/fills
         (California, Scotland, Bavaria in 2D & 3D, Dark & Light);
     (b) Sub-city convex hull fallback (New York City) draws strictly BEFORE
         region dot halos/fills (2D & 3D);
     (c) Entity MST geodesic arcs draw strictly BEFORE Entity A/B/Shared dots
         (2D & 3D).
   - Direct map picking: 50m pickCountry (Israel, Malta, US, UK), pickAdmin1
     (California, Texas, Bavaria, Scotland), stacked pickPins (Manhattan).
   - Entity overlay + A∩B Venn compare, Place Inspector linked entities, and
     Saved Views localStorage round-trip.
"""

from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

WIKI_DIR = os.path.dirname(os.path.abspath(__file__))
if WIKI_DIR not in sys.path:
    sys.path.insert(0, WIKI_DIR)

import build_geo_atlas as bundler  # noqa: E402
import geo_backfill  # noqa: E402
import tarfile  # noqa: E402
from atlas import data as atlas_data  # noqa: E402


ROOT = atlas_data.ROOT

_VAULT_POPULATED = os.path.isfile(atlas_data.GEO_INDEX)
_NE_CACHE = os.path.isfile(atlas_data.WORLD_50M) or os.path.isfile(atlas_data.WORLD_110M)
OUT_HTML = atlas_data.OUT_HTML
ATLAS_DIR = bundler.ATLAS_DIR
JS_DIR = bundler.JS_DIR


def _ensure_compiled_html() -> str:
    """Ensure _Meta/geo/vault-atlas.html exists and is up to date, returning its text."""
    if not os.path.isfile(OUT_HTML):
        _, html, errors = bundler.build(write=True)
        if errors:
            raise AssertionError(f"Failed to build atlas HTML: {errors}")
        return html
    with open(OUT_HTML, encoding="utf-8") as fh:
        return fh.read()


class DataPipelineTests(unittest.TestCase):
    """Unit tests for .wiki/atlas/data.py and .wiki/build_geo_atlas.py."""

    def test_dp_simplify_ring_reduces_collinear_points_and_closes_ring(self):
        # Square with dense collinear points along bottom edge
        ring = [
            [0.0, 0.0],
            [0.2, 0.001],
            [0.4, -0.001],
            [0.6, 0.002],
            [0.8, 0.0],
            [1.0, 0.0],
            [1.0, 1.0],
            [0.0, 1.0],
            [0.0, 0.0],
        ]
        simp = atlas_data.dp_simplify_ring(ring, tol=0.05, nd=2)
        self.assertEqual(simp[0], simp[-1], "Simplified ring must be closed")
        self.assertLess(len(simp), len(ring), "Collinear interior vertices should simplify")
        self.assertGreaterEqual(len(simp), 4, "Closed polygon ring must keep >= 4 vertices")

        # Small ring (<= 5 points) preserves geometry and rounds
        tri = [[1.2345, 2.3456], [3.4567, 4.5678], [5.6789, 1.1111]]
        simp_tri = atlas_data.dp_simplify_ring(tri, tol=0.5, nd=2)
        self.assertEqual(simp_tri[0], [1.23, 2.35])
        self.assertEqual(simp_tri[0], simp_tri[-1])
        self.assertEqual(len(simp_tri), 4)

    def test_round_geom_polygon_and_multipolygon(self):
        mp = {
            "type": "MultiPolygon",
            "coordinates": [
                [
                    [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0], [0.0, 0.0]],
                    [[2.0, 2.0], [4.0, 2.0], [4.0, 4.0], [2.0, 4.0], [2.0, 2.0]],
                ]
            ],
        }
        out = atlas_data.round_geom(mp, nd=2, tol=0.05)
        self.assertEqual(out["type"], "MultiPolygon")
        self.assertEqual(len(out["coordinates"]), 1)
        # Outer ring + hole both preserved
        self.assertEqual(len(out["coordinates"][0]), 2)

    def test_strip_external_urls_and_excerpt_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            note_body = textwrap.dedent(
                """\
                #city #history
                ```geo
                lat: 40.71
                lon: -74.01
                ```
                https://example.com/standalone-line
                See [official archive](https://archive.example.org/item?id=9) and visit www.example.net/docs for details about [[Target City]] and [[NonGeo Person]].
                Also linked to [[Self Note]] and ftp://files.example.edu/pub/data.zip plus http://insecure.example.com/x.
                """
            )
            with open(os.path.join(tmp, "Self Note.md"), "w", encoding="utf-8") as fh:
                fh.write(note_body)

            id_to_idx = {"Self Note": 0, "Target City": 1}
            excerpt, links = atlas_data.extract_excerpt_and_links(
                "Self Note", id_to_idx, root=tmp
            )
            self.assertEqual(links, [1], "Should include geo targets and exclude self/non-geo")
            self.assertIn("official archive", excerpt)
            self.assertIn("Target City", excerpt)
            self.assertNotRegex(excerpt, r"(?i)https?://|ftp://|www\.")

    def test_build_entity_index_bidirectional_and_filtering(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "Synthesis"), exist_ok=True)
            # Geo notes
            with open(os.path.join(tmp, "Alpha City.md"), "w", encoding="utf-8") as fh:
                fh.write("#city\nHome to [[Reverse Only Org]].\n")
            with open(os.path.join(tmp, "Beta Port.md"), "w", encoding="utf-8") as fh:
                fh.write("#city\nConnected to [[Alpha City]].\n")
            # Non-geo entity notes
            with open(os.path.join(tmp, "Ada Researcher.md"), "w", encoding="utf-8") as fh:
                fh.write("#person #scientist\nWorked in [[Alpha City]] and [[Beta Port]].\n")
            with open(os.path.join(tmp, "Reverse Only Org.md"), "w", encoding="utf-8") as fh:
                fh.write("#organization\nNo outbound geo links here.\n")
            with open(os.path.join(tmp, "Synthesis", "Regional Dossier.md"), "w", encoding="utf-8") as fh:
                fh.write("#synthesis\nCovers [[Beta Port]] and cites [[Ada Researcher]].\n")
            # Ignored root files
            with open(os.path.join(tmp, "AGENTS.md"), "w", encoding="utf-8") as fh:
                fh.write("Mentions [[Alpha City]].\n")

            id_to_idx = {"Alpha City": 0, "Beta Port": 1}
            ent_data = atlas_data.build_entity_index(id_to_idx, root=tmp)
            rows = {r[0]: r for r in ent_data["e"]}
            self.assertNotIn("AGENTS", rows)
            self.assertIn("Ada Researcher", rows)
            self.assertEqual(rows["Ada Researcher"][2], [0, 1])
            self.assertEqual(rows["Ada Researcher"][1], 1, "Inbound count from Synthesis dossier")
            self.assertIn("Reverse Only Org", rows, "Reverse pass must link location -> entity")
            self.assertEqual(rows["Reverse Only Org"][2], [0])
            self.assertIn("Synthesis/Regional Dossier", rows)
            self.assertEqual(rows["Synthesis/Regional Dossier"][2], [1])
            self.assertIn("person", ent_data["tv"])
            self.assertIn("organization", ent_data["tv"])

    @unittest.skipUnless(_NE_CACHE, "requires cached Natural Earth boundary files in _Meta/geo/")
    def test_load_world_50m_and_110m_fallback(self):
        world, is_50m = atlas_data.load_world()
        self.assertTrue(is_50m, "Live vault should load 50m Natural Earth boundaries")
        self.assertEqual(len(world), 242)
        names = {w["n"] for w in world}
        for expected in ("United States of America", "United Kingdom", "Germany", "Israel", "Malta"):
            self.assertIn(expected, names)

        # Fallback when 50m path is missing
        if os.path.exists(atlas_data.WORLD_110M):
            w110, flag = atlas_data.load_world(
                world_50m="/nonexistent/world-50m.geojson",
                world_110m=atlas_data.WORLD_110M,
            )
            self.assertFalse(flag)
            self.assertGreater(len(w110), 150)

    @unittest.skipUnless(_VAULT_POPULATED, "requires a populated vault (geo index present)")
    def test_load_admin1_live(self):
        a1 = atlas_data.load_admin1()
        self.assertEqual(len(a1), 1921)
        countries = {rec["c"] for rec in a1 if rec.get("c")}
        self.assertGreaterEqual(len(countries), 50)
        names = {rec["n"] for rec in a1}
        self.assertIn("California", names)
        self.assertIn("Texas", names)
        self.assertIn("Bavaria", names)

    @unittest.skipUnless(_VAULT_POPULATED, "requires a populated vault (geo index present)")
    def test_live_vault_excerpts_have_zero_external_urls(self):
        notes, _, meta = atlas_data.load_notes()
        self.assertEqual(len(notes), 5065)
        self.assertEqual(meta["plotted"], 4445)
        url_re = re.compile(r"(?:https?|ftp)://", re.IGNORECASE)
        leaks = [n["t"] for n in notes if "ex" in n and url_re.search(n["ex"])]
        self.assertEqual(leaks, [], f"External URLs leaked into excerpts: {leaks[:5]}")

    def test_check_bundle_catches_violations(self):
        template, styles, scripts = bundler.load_assets(ATLAS_DIR)
        dummy_data = atlas_data.AtlasData(
            world=[],
            is_50m=True,
            admin1=[],
            notes=[],
            entities={"tv": [], "e": []},
            generated="2026-01-01",
            vault_name="test-vault",
            stats={},
        )
        clean_html = bundler.bundle_html(dummy_data, template, styles, scripts)
        self.assertEqual(bundler.check_bundle(clean_html, template), [])

        dirty_url = clean_html + "\n<!-- https://evil.example/tracker.js -->"
        errs = bundler.check_bundle(dirty_url, template)
        self.assertTrue(any("external URL" in e for e in errs))

        dirty_placeholder = clean_html + "\n__WORLD__"
        errs2 = bundler.check_bundle(dirty_placeholder, template)
        self.assertTrue(any("Unreplaced" in e for e in errs2))

    def test_extract_year_range_ignores_doc_ids_urls_and_code(self):
        md = textwrap.dedent(
            """\
            #person #history
            ```geo
            lat: 40.71
            lon: -74.01
            year: 1650
            ```
            Born in 1953, investigated in 1998 and 2019.
            Ignored doc IDs: DOC00019951, DOC19991234, ID-1984001.
            Ignored URL: https://archive.example.org/1888/item-1914.html
            Ignored inline code: `ref_1776` and `1812`.
            Ignored out-of-range: 1499 and 2027.
            [^1]: Footnote from 1600 should be ignored.
            """
        )
        yr = atlas_data.extract_year_range(md)
        self.assertEqual(yr, [1953, 2019])

        # Pure doc-ID/URL/out-of-range note should yield None
        only_noise = "Document DOC00019951 at https://example.com/1984/file.pdf (`1975`)."
        self.assertIsNone(atlas_data.extract_year_range(only_noise))

    @unittest.skipUnless(_NE_CACHE, "requires cached Natural Earth boundary files in _Meta/geo/")
    def test_geo_backfill_safety_and_reversibility(self):
        # 1. Contested places & Israel/Palestine/Golan zone must NEVER be candidates
        synth_index = {
            "type": "FeatureCollection",
            "features": [
                # Contested by title
                {
                    "id": "Jerusalem",
                    "geometry": {"type": "Point", "coordinates": [35.225, 31.778]},
                    "properties": {"kind": "city", "country": "", "admin1": ""},
                },
                {
                    "id": "Gaza City",
                    "geometry": {"type": "Point", "coordinates": [34.459, 31.507]},
                    "properties": {"kind": "city", "country": "", "admin1": ""},
                },
                {
                    "id": "Golan Heights",
                    "geometry": {"type": "Point", "coordinates": [35.75, 33.0]},
                    "properties": {"kind": "region", "country": "", "admin1": ""},
                },
                # Arbitrary synthetic note inside Israel/Palestine bounding zone
                {
                    "id": "Synthetic Tel Aviv Test",
                    "geometry": {"type": "Point", "coordinates": [34.78, 32.08]},
                    "properties": {"kind": "city", "country": "", "admin1": ""},
                },
                # Disallowed kind (landform) must be skipped
                {
                    "id": "Synthetic River",
                    "geometry": {"type": "Point", "coordinates": [-119.5, 36.8]},
                    "properties": {"kind": "landform", "country": "", "admin1": ""},
                },
                # Safe, unambiguous US/California city with blank country & admin1
                {
                    "id": "Synthetic Fresno Test",
                    "geometry": {"type": "Point", "coordinates": [-119.787, 36.737]},
                    "properties": {"kind": "city", "country": "", "admin1": ""},
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            idx_path = os.path.join(tmp, "geo_index.geojson")
            with open(idx_path, "w", encoding="utf-8") as fh:
                json.dump(synth_index, fh)
            orig_md = (
                "#city #test\n"
                "```geo\n"
                "kind: city\n"
                "lat: 36.737\n"
                "lon: -119.787\n"
                "country:\n"
                "admin1:\n"
                "```\n\n"
                "Untouched prose paragraph with [[Wikilink]] and exact trailing newline.\n"
            ).encode("utf-8")
            note_path = os.path.join(tmp, "Synthetic Fresno Test.md")
            with open(note_path, "wb") as fh:
                fh.write(orig_md)

            candidates, skipped = geo_backfill.plan_backfill(index_path=idx_path)
            cand_titles = [c["title"] for c in candidates]
            self.assertEqual(cand_titles, ["Synthetic Fresno Test"])
            self.assertEqual(candidates[0]["add_country"], "United States")
            self.assertEqual(candidates[0]["add_admin1"], "California")
            self.assertGreaterEqual(skipped["contested_or_disputed"], 4)
            self.assertGreaterEqual(skipped["disallowed_kind"], 1)

            # Apply + verify SHA-256 manifest + zero prose diff + byte-exact restore
            rev_dir = os.path.join(tmp, "rev")
            applied, errs, backup_path, manifest_path = geo_backfill.apply_backfill(
                candidates, root=tmp, rev_dir=rev_dir
            )
            self.assertEqual(errs, [])
            self.assertEqual(applied, ["Synthetic Fresno Test"])
            checked, verrs = geo_backfill.verify_manifest(backup_path, manifest_path, root=tmp)
            self.assertEqual(verrs, [])
            self.assertEqual(checked, 1)

            with open(note_path, "r", encoding="utf-8") as fh:
                patched_txt = fh.read()
            self.assertIn("country: United States", patched_txt)
            self.assertIn("admin1: California", patched_txt)

            # Byte-exact reversibility from backup tar
            with tarfile.open(backup_path, "r:gz") as tar:
                restored_bytes = tar.extractfile("Synthetic Fresno Test.md").read()
            self.assertEqual(restored_bytes, orig_md)

    @unittest.skipUnless(_VAULT_POPULATED, "requires a populated vault (geo index present)")
    def test_geo_backfill_live_manifest_verified(self):
        rev_dir = geo_backfill.REV_DIR
        manifests = sorted(glob.glob(os.path.join(rev_dir, "geo-backfill-manifest-*.jsonl")))
        self.assertTrue(manifests, "Expected at least one live geo-backfill manifest in _Meta/geo_revision/")
        latest_manifest = manifests[-1]
        stamp = os.path.basename(latest_manifest).replace("geo-backfill-manifest-", "").replace(".jsonl", "")
        backup_tar = os.path.join(rev_dir, f"geo-backfill-originals-{stamp}.tar.gz")
        self.assertTrue(os.path.isfile(backup_tar), f"Missing matching backup tar: {backup_tar}")
        checked, verrs = geo_backfill.verify_manifest(backup_tar, latest_manifest, root=ROOT)
        self.assertEqual(verrs, [], f"Live backfill manifest verification failed: {verrs[:5]}")
        self.assertGreaterEqual(checked, 1000)

    @unittest.skipUnless(_VAULT_POPULATED, "requires a populated vault (geo index present)")
    def test_geo_refresh_offline_check_succeeds(self):
        proc = subprocess.run(
            [sys.executable, "-B", os.path.join(WIKI_DIR, "geo_refresh.py"), "--no-network", "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"geo_refresh --no-network --check failed:\n{proc.stderr}\n{proc.stdout}")
        self.assertIn("CHECK OK", proc.stdout)


@unittest.skipUnless(_VAULT_POPULATED, "requires a populated vault (geo index present)")
class CompiledBundleAuditTests(unittest.TestCase):
    """Offline privacy audit and JS syntax verification on _Meta/geo/vault-atlas.html."""

    @classmethod
    def setUpClass(cls):
        cls.html = _ensure_compiled_html()

    def test_zero_external_urls_anywhere_in_compiled_html(self):
        hits = re.findall(r"https?://[^\s\"'<>\\]+", self.html, flags=re.IGNORECASE)
        self.assertEqual(
            hits,
            [],
            f"Compiled HTML must contain ZERO http(s):// URLs, found {len(hits)}: {hits[:5]}",
        )

    def test_zero_external_script_or_stylesheet_tags(self):
        script_src = re.findall(r"<script\b[^>]*\bsrc\s*=", self.html, flags=re.IGNORECASE)
        link_css = re.findall(
            r"<link\b[^>]*\brel\s*=\s*['\"]?stylesheet['\"]?[^>]*\bhref\s*=",
            self.html,
            flags=re.IGNORECASE,
        )
        link_any_href = re.findall(
            r"<link\b[^>]*\bhref\s*=\s*['\"]?\s*(?:https?:|//)",
            self.html,
            flags=re.IGNORECASE,
        )
        css_url_ext = re.findall(
            r"url\(\s*['\"]?\s*(?:https?:|//)", self.html, flags=re.IGNORECASE
        )
        self.assertEqual(script_src, [], f"Found external <script src=>: {script_src}")
        self.assertEqual(link_css, [], f"Found external stylesheet <link>: {link_css}")
        self.assertEqual(link_any_href, [], f"Found external <link href=>: {link_any_href}")
        self.assertEqual(css_url_ext, [], f"Found external CSS url(): {css_url_ext}")

    def test_cli_check_command_succeeds(self):
        proc = subprocess.run(
            [sys.executable, "-B", os.path.join(WIKI_DIR, "build_geo_atlas.py"), "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"--check failed:\n{proc.stderr}\n{proc.stdout}")
        self.assertIn("CHECK OK", proc.stdout)

    def test_node_check_js_modules_and_compiled_bundle(self):
        # 1. Check each individual JS source module
        js_files = sorted(glob.glob(os.path.join(JS_DIR, "*.js")))
        self.assertGreaterEqual(len(js_files), 4)
        for path in js_files:
            proc = subprocess.run(
                ["node", "--check", path], capture_output=True, text=True, check=False
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"node --check failed for {os.path.basename(path)}:\n{proc.stderr}",
            )

        # 2. Extract inline <script> from compiled vault-atlas.html and run node --check
        scripts = re.findall(r"<script[^>]*>([\s\S]*?)</script>", self.html)
        self.assertEqual(len(scripts), 1, "Compiled HTML should contain exactly one inline script")
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(scripts[0])
            tmp_js = tf.name
        try:
            proc = subprocess.run(
                ["node", "--check", tmp_js], capture_output=True, text=True, check=False
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"node --check failed on compiled bundle script:\n{proc.stderr}",
            )
        finally:
            os.unlink(tmp_js)


# Node VM harness executed once for AtlasRuntimeVMTests to verify all live runtime
# behaviors, projections, Canvas2D rendering, strict Z-ordering, picking, UI & storage.
_NODE_HARNESS = r"""
"use strict";
const fs = require("fs");
const vm = require("vm");

const htmlPath = process.argv[2];
const html = fs.readFileSync(htmlPath, "utf8");
const scriptMatch = html.match(/<script[^>]*>([\s\S]*?)<\/script>/);
if (!scriptMatch) throw new Error("No inline <script> found in compiled HTML");
const bundleSrc = scriptMatch[1];

// Extract all element IDs from template so our minimal DOM has every real node.
const idSet = new Set();
for (const m of html.matchAll(/\bid="([^"]+)"/g)) idSet.add(m[1]);

// ---------- Recording Canvas2D Mock with NaN / Infinity Guard ----------
function createRecordingContext() {
  const ops = [];
  const nanErrors = [];
  const stateStack = [];
  let cur = {
    fillStyle: "#000",
    strokeStyle: "#000",
    lineWidth: 1,
    globalAlpha: 1,
    globalCompositeOperation: "source-over",
    font: "12px sans-serif",
    textAlign: "left",
    textBaseline: "alphabetic",
  };
  let curPathHasArc = false;
  let curPathArcR = 0;

  function checkFinite(op, vals) {
    for (let i = 0; i < vals.length; i++) {
      const v = vals[i];
      if (typeof v === "number" && !Number.isFinite(v)) {
        nanErrors.push(`${op}[${i}]=${v}`);
      }
    }
  }

  const ctx = {
    get fillStyle() { return cur.fillStyle; },
    set fillStyle(v) { cur.fillStyle = v; },
    get strokeStyle() { return cur.strokeStyle; },
    set strokeStyle(v) { cur.strokeStyle = v; },
    get lineWidth() { return cur.lineWidth; },
    set lineWidth(v) { checkFinite("lineWidth", [v]); cur.lineWidth = v; },
    get globalAlpha() { return cur.globalAlpha; },
    set globalAlpha(v) { checkFinite("globalAlpha", [v]); cur.globalAlpha = v; },
    get globalCompositeOperation() { return cur.globalCompositeOperation; },
    set globalCompositeOperation(v) { cur.globalCompositeOperation = v; },
    get font() { return cur.font; },
    set font(v) { cur.font = v; },
    get textAlign() { return cur.textAlign; },
    set textAlign(v) { cur.textAlign = v; },
    get textBaseline() { return cur.textBaseline; },
    set textBaseline(v) { cur.textBaseline = v; },

    save() { stateStack.push(Object.assign({}, cur)); },
    restore() { if (stateStack.length) cur = stateStack.pop(); },
    setTransform(a, b, c, d, e, f) { checkFinite("setTransform", [a, b, c, d, e, f]); },
    clearRect(x, y, w, h) { checkFinite("clearRect", [x, y, w, h]); },
    beginPath() { curPathHasArc = false; curPathArcR = 0; },
    closePath() {},
    clip() {},
    setLineDash() {},
    moveTo(x, y) { checkFinite("moveTo", [x, y]); },
    lineTo(x, y) { checkFinite("lineTo", [x, y]); },
    quadraticCurveTo(cpx, cpy, x, y) { checkFinite("quadraticCurveTo", [cpx, cpy, x, y]); },
    arc(x, y, r, s, e) {
      checkFinite("arc", [x, y, r, s, e]);
      curPathHasArc = true;
      curPathArcR = r;
    },
    fillRect(x, y, w, h) {
      checkFinite("fillRect", [x, y, w, h]);
      ops.push({ op: "fillRect", style: cur.fillStyle, alpha: cur.globalAlpha });
    },
    strokeRect(x, y, w, h) {
      checkFinite("strokeRect", [x, y, w, h]);
      ops.push({ op: "strokeRect", style: cur.strokeStyle, alpha: cur.globalAlpha });
    },
    fillText(txt, x, y) {
      checkFinite("fillText", [x, y]);
      ops.push({ op: "fillText", text: String(txt), style: cur.fillStyle });
    },
    measureText(txt) { return { width: String(txt).length * 6.5 }; },
    createRadialGradient(x0, y0, r0, x1, y1, r1) {
      checkFinite("createRadialGradient", [x0, y0, r0, x1, y1, r1]);
      return { addColorStop() {} };
    },
    drawImage(img, x, y, w, h) {
      checkFinite("drawImage", [x, y, w, h].filter(v => typeof v === "number"));
      ops.push({ op: "drawImage" });
    },
    fill() {
      ops.push({
        op: "fill",
        style: typeof cur.fillStyle === "string" ? cur.fillStyle : "[gradient]",
        alpha: cur.globalAlpha,
        isArc: curPathHasArc,
        r: curPathArcR,
      });
    },
    stroke() {
      ops.push({
        op: "stroke",
        style: typeof cur.strokeStyle === "string" ? cur.strokeStyle : "[gradient]",
        alpha: cur.globalAlpha,
        lineWidth: cur.lineWidth,
        isArc: curPathHasArc,
        r: curPathArcR,
      });
    },
    _reset() { ops.length = 0; nanErrors.length = 0; },
    _ops: ops,
    _nanErrors: nanErrors,
  };
  return ctx;
}

// ---------- Lightweight DOM + localStorage Mock ----------
function makeClassList() {
  const set = new Set();
  return {
    add(...xs) { xs.forEach(x => set.add(x)); },
    remove(...xs) { xs.forEach(x => set.delete(x)); },
    toggle(x, f) {
      if (f === undefined) { if (set.has(x)) { set.delete(x); return false; } set.add(x); return true; }
      if (f) set.add(x); else set.delete(x);
      return !!f;
    },
    contains(x) { return set.has(x); },
  };
}

function makeStyle() {
  const props = new Map();
  return new Proxy({
    setProperty(k, v) { props.set(k, String(v)); },
    getPropertyValue(k) { return props.get(k) || ""; },
  }, {
    get(t, p) { return p in t ? t[p] : (props.get(p) || ""); },
    set(t, p, v) { props.set(p, String(v)); return true; },
  });
}

function makeEl(id, tag = "div") {
  const attrs = new Map();
  const listeners = new Map();
  const el = {
    id: id || "",
    tagName: tag.toUpperCase(),
    classList: makeClassList(),
    style: makeStyle(),
    dataset: {},
    innerHTML: "",
    textContent: "",
    value: "",
    hidden: id === "help-modal" || id === "timeline-bar" || id === "cmd-modal",
    scrollTop: 0,
    offsetWidth: 1024,
    offsetHeight: 38,
    offsetTop: 14,
    clientWidth: id === "cv" ? 1024 : 416,
    clientHeight: id === "cv" ? 860 : 860,
    width: 1024,
    height: 860,
    setAttribute(k, v) { attrs.set(k, String(v)); if (k === "hidden") el.hidden = true; },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    removeAttribute(k) { attrs.delete(k); if (k === "hidden") el.hidden = false; },
    hasAttribute(k) { return attrs.has(k); },
    addEventListener(ev, fn) {
      if (!listeners.has(ev)) listeners.set(ev, []);
      listeners.get(ev).push(fn);
    },
    removeEventListener(ev, fn) {
      const arr = listeners.get(ev);
      if (arr) { const idx = arr.indexOf(fn); if (idx >= 0) arr.splice(idx, 1); }
    },
    dispatchEvent(ev) {
      const arr = listeners.get(ev.type) || [];
      for (const fn of arr) fn(ev);
    },
    getBoundingClientRect() {
      return { left: 0, top: 0, width: el.clientWidth, height: el.clientHeight, right: el.clientWidth, bottom: el.clientHeight };
    },
    focus() {},
    select() {},
    closest() { return null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    appendChild(c) { return c; },
    removeChild(c) { return c; },
  };
  return el;
}

const recCtx = createRecordingContext();
const elements = new Map();
for (const id of idSet) {
  const tag = (id === "cv" || id === "tl-hist") ? "canvas" : (id.startsWith("sel-") ? "select" : "div");
  const el = makeEl(id, tag);
  if (id === "cv") {
    el.getContext = () => recCtx;
    el.toDataURL = () => "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";
  } else if (id === "tl-hist") {
    const histCtx = createRecordingContext();
    el.getContext = () => histCtx;
    el.clientWidth = 420; el.clientHeight = 40;
  }
  elements.set(id, el);
}
const htmlEl = makeEl("", "html");
htmlEl.setAttribute("data-theme", "dark");
const bodyEl = makeEl("", "body");

const storageStore = new Map();
const localStorageMock = {
  getItem(k) { return storageStore.has(k) ? storageStore.get(k) : null; },
  setItem(k, v) { storageStore.set(k, String(v)); },
  removeItem(k) { storageStore.delete(k); },
  clear() { storageStore.clear(); },
  _dump() { return Object.fromEntries(storageStore.entries()); },
};

const documentMock = {
  documentElement: htmlEl,
  body: bodyEl,
  activeElement: null,
  getElementById(id) { return elements.get(id) || null; },
  createElement(tag) {
    const el = makeEl("", tag);
    if (String(tag).toLowerCase() === "canvas") {
      const offCtx = createRecordingContext();
      el._ctx = offCtx;
      el.getContext = () => offCtx;
      el.toDataURL = () => "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";
    }
    return el;
  },
  querySelectorAll() { return []; },
  querySelector() { return null; },
  addEventListener() {},
  removeEventListener() {},
  execCommand() { return true; },
};

const sandbox = {
  console,
  Math,
  Date,
  JSON,
  Map,
  Set,
  Array,
  Object,
  Number,
  String,
  Boolean,
  RegExp,
  Error,
  TypeError,
  encodeURIComponent,
  decodeURIComponent,
  isFinite,
  isNaN,
  setTimeout: () => 0,
  clearTimeout: () => {},
  performance: { now: () => 1000 },
  devicePixelRatio: 1,
  innerWidth: 1440,
  innerHeight: 900,
  localStorage: localStorageMock,
  document: documentMock,
  navigator: {},
  addEventListener() {},
  removeEventListener() {},
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
sandbox.self = sandbox;

vm.runInNewContext(bundleSrc, sandbox, { filename: "vault-atlas-bundle.js" });

const A = sandbox.Atlas;
if (!A) throw new Error("window.Atlas was not initialized");
A.viewport.W = 1024;
A.viewport.H = 860;
A.setCanvas(elements.get("cv"));

const out = {};

// 1. Dataset Counts
out.counts = {
  notes: A.NOTES.length,
  plotted: A.PLOTTED_NOTES.length,
  world: A.WORLD.length,
  admin1: A.ADMIN1.length,
  entities: A.ENTITIES.length,
  locToEntitiesLen: A.LOC_TO_ENTITIES.length,
};

// 2. Contested Neutrality
const contestedNames = [
  "Jerusalem", "Gaza City", "Hebron", "Golan Heights",
  "Holy Land", "Beit El", "Egypt–Gaza border",
];
out.contested = {};
for (const title of contestedNames) {
  const n = A.NOTES_BY_TITLE.get(title);
  out.contested[title] = n ? { found: true, spatialWkey: n.spatialWkey, wkey: n.wkey } : { found: false };
}

// 3. 3D Orthographic & 2D Flat Round-Trip
A.setMode("globe");
const rtCases = [
  { camLon: -20, camLat: 25, gZoom: 1.0, lon: -74.006, lat: 40.7128 },
  { camLon: 10, camLat: 48, gZoom: 2.5, lon: 11.576, lat: 48.137 },
  { camLon: 35, camLat: 31, gZoom: 5.0, lon: 35.225, lat: 31.778 },
  { camLon: 139, camLat: 35, gZoom: 3.0, lon: 139.691, lat: 35.689 },
  { camLon: -120, camLat: 37, gZoom: 4.0, lon: -122.419, lat: 37.775 },
  { camLon: 0, camLat: -33, gZoom: 1.8, lon: 18.424, lat: -33.925 },
];
let maxGlobeErr = 0;
let maxFlatErr = 0;
for (const c of rtCases) {
  A.cam.lon = c.camLon; A.cam.lat = c.camLat; A.cam.gZoom = c.gZoom;
  const p = A.projGlobe(Math.cos(c.lat * A.RAD), Math.sin(c.lat * A.RAD), c.lon * A.RAD, 1);
  const inv = A.unprojGlobe(p.x, p.y);
  if (!inv) throw new Error(`unprojGlobe returned null for visible point (${c.lon},${c.lat})`);
  const err = Math.max(Math.abs(inv.lon - c.lon), Math.abs(inv.lat - c.lat));
  if (err > maxGlobeErr) maxGlobeErr = err;

  A.cam.cx = c.camLon; A.cam.cy = c.camLat; A.cam.span = 60;
  const fp = A.projFlat(c.lon, c.lat);
  const finv = A.unprojFlat(fp.x, fp.y);
  const ferr = Math.max(Math.abs(finv.lon - c.lon), Math.abs(finv.lat - c.lat));
  if (ferr > maxFlatErr) maxFlatErr = ferr;
}
out.roundTrip = { maxGlobeErr, maxFlatErr };

// 4. Multi-angle 3D & 2D draws in Dark & Light themes (0 NaN / 0 errors)
const multiAngles = [
  [-98, 39, 1.2, 70],
  [10, 50, 2.5, 40],
  [35, 32, 4.0, 20],
  [125, 35, 2.0, 55],
  [179, -15, 1.4, 90],
  [0, -70, 1.1, 120],
];
const drawNanErrors = [];
let drawCalls = 0;
for (const theme of ["dark", "light"]) {
  A.setTheme(theme);
  for (const mode of ["globe", "flat"]) {
    A.setMode(mode);
    for (const [lon, lat, gz, span] of multiAngles) {
      A.cam.lon = lon; A.cam.lat = lat; A.cam.gZoom = gz;
      A.cam.cx = lon; A.cam.cy = lat; A.cam.span = span;
      recCtx._reset();
      A.draw();
      drawCalls++;
      if (recCtx._nanErrors.length) {
        drawNanErrors.push({ theme, mode, lon, lat, errs: recCtx._nanErrors.slice(0, 5) });
      }
    }
  }
}
out.multiDraw = { drawCalls, nanErrorCount: drawNanErrors.length, sample: drawNanErrors.slice(0, 3) };

// Helper: instantly position camera on bbox without waiting for rAF animation
function snapToBbox(b) {
  const cx = (b[0] + b[2]) * 0.5;
  const cy = (b[1] + b[3]) * 0.5;
  const dx = Math.max(1.2, b[2] - b[0]);
  const dy = Math.max(1.2, b[3] - b[1]);
  const span = Math.min(180, Math.max(2.2, Math.max(dx, dy * (A.viewport.W / A.viewport.H)) * 1.45));
  A.cam.lon = cx; A.cam.lat = cy;
  A.cam.gZoom = Math.max(1.0, Math.min(26, 135 / Math.max(4.5, span)));
  A.cam.cx = cx; A.cam.cy = cy; A.cam.span = span;
}

function checkRegionZOrder(wkey, regName, expectAdmin1, mode, theme) {
  A.setTheme(theme);
  A.setMode(mode);
  A.clearEntities();
  A.openRegion(wkey, regName);
  const polys = A.findAdmin1Polygons(wkey, regName);
  if (expectAdmin1) {
    if (!polys.length) throw new Error(`Expected Admin-1 polygons for ${wkey}/${regName}`);
    snapToBbox(A.admin1Bbox(polys));
  } else {
    if (polys.length) throw new Error(`Expected NO Admin-1 polygons (hull fallback) for ${wkey}/${regName}`);
    const pts = A.NOTES.filter(n => n.wkey === wkey && n.region === regName && n.hasCoords);
    let minX = 1e9, maxX = -1e9, minY = 1e9, maxY = -1e9;
    for (const p of pts) {
      if (p.lon < minX) minX = p.lon; if (p.lon > maxX) maxX = p.lon;
      if (p.lat < minY) minY = p.lat; if (p.lat > maxY) maxY = p.lat;
    }
    snapToBbox([minX, minY, maxX, maxY]);
  }
  recCtx._reset();
  A.draw();
  const pal = A.getPalette();
  const shapeFillStyle = expectAdmin1 ? pal.regionSel.fill : pal.hullSel.fill;
  const shapeStrokeStyle = expectAdmin1 ? pal.regionSel.stroke : pal.hullSel.stroke;
  const ops = recCtx._ops;

  let lastShapeIdx = -1;
  let firstHaloIdx = Infinity;
  let firstPinStrokeIdx = Infinity;
  let haloCount = 0;
  let pinStrokeCount = 0;

  for (let i = 0; i < ops.length; i++) {
    const o = ops[i];
    if ((o.op === "fill" && o.style === shapeFillStyle) || (o.op === "stroke" && o.style === shapeStrokeStyle)) {
      lastShapeIdx = i;
    }
    if (o.op === "fill" && o.isArc && o.style === pal.haloRegion) {
      if (i < firstHaloIdx) firstHaloIdx = i;
      haloCount++;
    }
    if (o.op === "stroke" && o.isArc && o.style === pal.pinHighlightStroke) {
      if (i < firstPinStrokeIdx) firstPinStrokeIdx = i;
      pinStrokeCount++;
    }
  }
  return {
    wkey, regName, expectAdmin1, mode, theme,
    lastShapeIdx, firstHaloIdx, firstPinStrokeIdx,
    haloCount, pinStrokeCount,
    ok: lastShapeIdx >= 0 && haloCount > 0 && pinStrokeCount > 0 &&
        lastShapeIdx < firstHaloIdx && lastShapeIdx < firstPinStrokeIdx,
    nanErrors: recCtx._nanErrors.length,
  };
}

// 5. Strict Z-Order Invariants
const usKey = A.pickCountry(-98.5, 39.8).key;
const ukKey = A.pickCountry(-1.5, 52.5).key;
const deKey = A.pickCountry(10.5, 51.2).key;

out.zOrderAdmin1 = [];
for (const [wkey, reg] of [[usKey, "California"], [ukKey, "Scotland"], [deKey, "Bavaria"]]) {
  for (const mode of ["flat", "globe"]) {
    out.zOrderAdmin1.push(checkRegionZOrder(wkey, reg, true, mode, "dark"));
  }
}
// Also verify California in light theme
out.zOrderAdmin1.push(checkRegionZOrder(usKey, "California", true, "flat", "light"));

out.zOrderHull = [];
for (const mode of ["flat", "globe"]) {
  out.zOrderHull.push(checkRegionZOrder(usKey, "New York City", false, mode, "dark"));
}

// 5c. Entity MST geodesic arcs strictly BEFORE Entity A/B/Shared dots
const entCandidates = A.ENTITIES.filter(e => e.plotted >= 5 && e.plotted <= 35);
let entA = null, entB = null, sharedCount = 0;
for (const cand of entCandidates) {
  const co = A.coOccurringEntities(cand, 10);
  const partner = co.find(x => x.ent.plotted >= 4 && x.shared >= 2);
  if (partner) {
    entA = cand;
    entB = partner.ent;
    sharedCount = partner.shared;
    break;
  }
}
if (!entA || !entB) throw new Error("Could not find co-occurring entity pair with plotted footprints");

out.zOrderEntity = [];
for (const mode of ["flat", "globe"]) {
  A.setTheme("dark");
  A.setMode(mode);
  A.goGlobe();
  A.openEntity(entA);
  A.pickEntityB(entB);
  // Center on entA's first plotted point so MST arcs and dots are on screen
  const aPts = entA.locs.map(i => A.NOTES[i]).filter(n => n && n.hasCoords);
  const bPts = entB.locs.map(i => A.NOTES[i]).filter(n => n && n.hasCoords);
  const allPts = aPts.concat(bPts);
  let minX = 1e9, maxX = -1e9, minY = 1e9, maxY = -1e9;
  for (const p of allPts) {
    if (p.lon < minX) minX = p.lon; if (p.lon > maxX) maxX = p.lon;
    if (p.lat < minY) minY = p.lat; if (p.lat > maxY) maxY = p.lat;
  }
  if (maxX - minX > 160) {
    // Center on cluster around first shared point
    const shPt = aPts.find(p => entB.locSet.has(p.i)) || aPts[0];
    A.cam.lon = shPt.lon; A.cam.lat = shPt.lat; A.cam.gZoom = 1.2;
    A.cam.cx = 0; A.cam.cy = 25; A.cam.span = 340;
  } else {
    snapToBbox([minX, minY, maxX, maxY]);
  }
  recCtx._reset();
  A.draw();
  const pal = A.getPalette();
  const ops = recCtx._ops;
  let lastArcIdx = -1;
  let arcCount = 0;
  let firstEntDotIdx = Infinity;
  let entDotCount = 0;
  const entColors = new Set([pal.haloA, pal.haloB, pal.haloShared, pal.pinA, pal.pinB, pal.pinShared]);
  for (let i = 0; i < ops.length; i++) {
    const o = ops[i];
    if (o.op === "stroke" && !o.isArc && (o.style === pal.arcA || o.style === pal.arcB)) {
      lastArcIdx = i;
      arcCount++;
    }
    if (o.op === "fill" && o.isArc && o.alpha >= 0.99 && entColors.has(o.style)) {
      if (i < firstEntDotIdx) firstEntDotIdx = i;
      entDotCount++;
    }
  }
  out.zOrderEntity.push({
    mode,
    entA: entA.n,
    entB: entB.n,
    sharedCount,
    lastArcIdx,
    arcCount,
    firstEntDotIdx,
    entDotCount,
    ok: arcCount > 0 && entDotCount > 0 && lastArcIdx < firstEntDotIdx,
    nanErrors: recCtx._nanErrors.length,
  });
}

// 6. Direct Map Picking: 50m pickCountry, pickAdmin1, stacked pickPins (Manhattan)
A.clearEntities();
A.goGlobe();
out.pickCountry = {
  Israel: A.pickCountry(34.85, 32.08)?.n || null,
  Malta: A.pickCountry(14.43, 35.89)?.n || null,
  US: A.pickCountry(-98.5, 39.8)?.n || null,
  UK: A.pickCountry(-1.5, 52.5)?.n || null,
};
const a1CA = A.pickAdmin1(usKey, -119.5, 36.8);
const a1TX = A.pickAdmin1(usKey, -99.3, 31.5);
const a1BV = A.pickAdmin1(deKey, 11.5, 48.8);
const a1SC = A.pickAdmin1(ukKey, -4.2, 56.8);
out.pickAdmin1 = {
  California: a1CA ? a1CA.n : null,
  Texas: a1TX ? a1TX.n : null,
  Bavaria: a1BV ? a1BV.n : null,
  ScotlandRaw: a1SC ? a1SC.n : null,
  ScotlandMapped: a1SC ? A.matchAdmin1ToVaultRegion(ukKey, a1SC) : null,
};

// Stacked pins at Manhattan / New York City
A.setMode("flat");
A.openCountry(usKey);
A.cam.cx = -73.99; A.cam.cy = 40.73; A.cam.span = 1.5;
A.draw();
const nyc = A.NOTES_BY_TITLE.get("New York City");
const nycPt = A.projFlat(nyc.lon, nyc.lat);
const stacked = A.pickPins(nycPt.x, nycPt.y);
out.stackedManhattan = {
  count: stacked.length,
  sample: stacked.slice(0, 5).map(n => n.t),
};

// 7. Entity Overlay + A∩B Venn Compare UI + Clear
A.openEntity(entA);
A.startCompare();
const pickingBeforeB = A.state.pickingB;
A.pickEntityB(entB);
const bannerHtml = elements.get("ent-banner").innerHTML;
const entityCompare = {
  pickingBeforeB,
  hasA: A.state.entityA === entA,
  hasB: A.state.entityB === entB,
  pickingAfterB: A.state.pickingB,
  bannerHasA: bannerHtml.includes(entA.n),
  bannerHasB: bannerHtml.includes(entB.n),
  bannerHasShared: bannerHtml.includes("shared"),
};
A.clearEntities();
entityCompare.clearedCleanly = (A.state.entityA === null && A.state.entityB === null);
out.entityCompare = entityCompare;

// 8. Place Inspector Linked Entities
A.selectNote(nyc, false);
const insHtml = elements.get("inspector").innerHTML;
const nycEnts = A.LOC_TO_ENTITIES[nyc.i] || [];
out.inspector = {
  titleShown: insHtml.includes("New York City"),
  hasObsidianLink: insHtml.includes("obsidian://open?vault="),
  linkedEntityCount: nycEnts.length,
  showsEntitySection: insHtml.includes("entities") || insHtml.includes("Entities"),
  showsTopEntity: nycEnts.length > 0 && insHtml.includes(A.ENTITIES[nycEnts[0]].n),
};

// 9. Saved Views localStorage Round-Trip
localStorageMock.clear();
A.setTheme("light");
A.setMode("flat");
A.openRegion(usKey, "California");
A.cam.cx = -119.5; A.cam.cy = 36.8; A.cam.span = 12;
const saved = A.saveView("California Research");
const rawStored = localStorageMock.getItem("mud_atlas_saved_views");
const renamed = A.renameView(saved.id, "CA Deep Dive");
const renamedOk = !!renamed && A.getSavedViews().some(v => v.name === "CA Deep Dive");
const rawRenamed = localStorageMock.getItem("mud_atlas_saved_views");
// Mutate state away
A.setTheme("dark");
A.setMode("globe");
A.goGlobe();
// Restore from saved view
const loaded = A.loadView(saved.id);
const restored = {
  mode: A.state.mode,
  level: A.state.level,
  curKey: A.state.curKey,
  curRegion: A.state.curRegion,
  camSpan: A.cam.span,
};
const deleted = A.deleteView(saved.id);
out.savedViews = {
  savedId: saved && saved.id,
  persistedInLocalStorage: !!rawStored && rawStored.includes("California Research") && !!rawRenamed && rawRenamed.includes("CA Deep Dive"),
  renamedOk,
  loadedOk: !!loaded,
  restored,
  deletedOk: !!deleted && A.getSavedViews().length === 0,
};

// =========================================================================
// ROUND 2 UPGRADE VERIFICATION
// =========================================================================

// 10. Temporal / Year Filter + Histogram
A.goGlobe();
A.clearCaseEntities();
A.clearRadiusQuery();
const yb = A.getYearBounds();
const hist = A.getYearHistogram(10);
const totalNotesAll = A.filtered.notes.length;
A.setIncludeUndated(false);
A.setYearRange([1970, 1985]);
const datedOnly7085 = A.filtered.notes.length;
const ents7085 = A.getFilteredEntities().length;
A.setIncludeUndated(true);
const withUndated7085 = A.filtered.notes.length;
A.setYearRange(null);
const restoredNotesAll = A.filtered.notes.length;
out.temporal = {
  bounds: yb,
  bucketCount: hist.buckets.length,
  maxBucketCount: hist.maxCount,
  totalNotesAll,
  datedOnly7085,
  withUndated7085,
  ents7085,
  restoredNotesAll,
};

// 11. Spatial Radius Query (NYC & DC) + Strict Z-Order (2D & 3D, Dark & Light)
A.setRadiusQuery(40.758, -73.9855, 25);
const radNYC = A.getRadiusSummary();
const nycSorted = radNYC.notes.every((x, i, arr) => i === 0 || arr[i - 1].km <= x.km);
const nycBannerHtml = elements.get("radius-banner").innerHTML;

const zOrderRadius = [];
for (const [mode, theme] of [["flat", "dark"], ["globe", "dark"], ["flat", "light"], ["globe", "light"]]) {
  A.setTheme(theme);
  A.setMode(mode);
  A.cam.cx = -73.9855; A.cam.cy = 40.758; A.cam.span = 2.0;
  A.cam.lon = -73.9855; A.cam.lat = 40.758; A.cam.gZoom = 22;
  recCtx._reset();
  A.draw();
  const pal = A.getPalette();
  const ops = recCtx._ops;
  let lastRadShapeIdx = -1;
  let firstRadHaloIdx = Infinity;
  let firstRadPinStrokeIdx = Infinity;
  let radHaloCount = 0;
  for (let i = 0; i < ops.length; i++) {
    const o = ops[i];
    if ((o.op === "fill" && o.style === pal.radiusStyle.fill) || (o.op === "stroke" && o.style === pal.radiusStyle.stroke)) {
      lastRadShapeIdx = i;
    }
    if (o.op === "fill" && o.isArc && o.style === pal.haloRadius) {
      if (i < firstRadHaloIdx) firstRadHaloIdx = i;
      radHaloCount++;
    }
    if (o.op === "stroke" && o.isArc && o.style === pal.pinHighlightStroke) {
      if (i < firstRadPinStrokeIdx) firstRadPinStrokeIdx = i;
    }
  }
  zOrderRadius.push({
    mode, theme, lastRadShapeIdx, firstRadHaloIdx, firstRadPinStrokeIdx, radHaloCount,
    ok: lastRadShapeIdx >= 0 && radHaloCount > 0 && lastRadShapeIdx < firstRadHaloIdx && lastRadShapeIdx < firstRadPinStrokeIdx,
    nanErrors: recCtx._nanErrors.length,
  });
}

A.setRadiusQuery(38.9072, -77.0369, 25);
const radDC = A.getRadiusSummary();
const dcSorted = radDC.notes.every((x, i, arr) => i === 0 || arr[i - 1].km <= x.km);
A.clearRadiusQuery();
out.radius = {
  nycNotes: radNYC.notes.length,
  nycEntities: radNYC.totalEntities,
  nycTags: radNYC.tags.length,
  nycSorted,
  nycBannerHasKm: nycBannerHtml.includes("25"),
  dcNotes: radDC.notes.length,
  dcEntities: radDC.totalEntities,
  dcSorted,
  clearedOk: A.state.radiusQuery === null,
  zOrderRadius,
};

// 12. Multi-Entity Case Layer (3 entities) + Convergence Hotspots + Strict Z-Order + MD & PNG Export
A.setTheme("dark");
A.clearCaseEntities();
const eA = A.ENTITIES_BY_NAME.get("Example Alpha");
const eB = A.ENTITIES_BY_NAME.get("Example Beta");
const eG = A.ENTITIES_BY_NAME.get("Example Gamma");
A.addCaseEntity(eA);
A.addCaseEntity(eB);
A.addCaseEntity(eG);
const caseSum = A.getCaseSummary();
const caseBanner = elements.get("ent-banner").innerHTML;

const zOrderCase = [];
for (const mode of ["flat", "globe"]) {
  A.setMode(mode);
  A.cam.cx = -25; A.cam.cy = 32; A.cam.span = 180;
  A.cam.lon = -40; A.cam.lat = 32; A.cam.gZoom = 1.1;
  recCtx._reset();
  A.draw();
  const pal = A.getPalette();
  const ops = recCtx._ops;
  const arcColors = new Set([pal.arcA, pal.arcB, A.caseEntityColor(2, "dark")]);
  const pinColors = new Set([pal.hotspotOuterHalo, pal.haloShared, pal.pinShared, pal.haloA, pal.haloB, pal.pinA, pal.pinB, A.caseEntityColor(2, "dark")]);
  let lastArcIdx = -1;
  let arcCount = 0;
  let firstPinIdx = Infinity;
  let hotspotHaloCount = 0;
  for (let i = 0; i < ops.length; i++) {
    const o = ops[i];
    if (o.op === "stroke" && !o.isArc && arcColors.has(o.style)) {
      lastArcIdx = i;
      arcCount++;
    }
    if (o.op === "fill" && o.isArc && o.alpha >= 0.99 && pinColors.has(o.style)) {
      if (i < firstPinIdx) firstPinIdx = i;
    }
    if (o.op === "fill" && o.isArc && (o.style === pal.hotspotOuterHalo || o.style === pal.haloShared)) {
      hotspotHaloCount++;
    }
  }
  zOrderCase.push({
    mode, lastArcIdx, arcCount, firstPinIdx, hotspotHaloCount,
    ok: arcCount > 0 && hotspotHaloCount > 0 && lastArcIdx < firstPinIdx,
    nanErrors: recCtx._nanErrors.length,
  });
}

const caseMd = A.generateCaseMarkdown();
const pngUrl = A.exportMapPNG("Case QA Export");

// Saved View round-trip with Case Entities + Year Range + Radius
A.setYearRange([1980, 2020]);
A.setRadiusQuery(40.758, -73.9855, 50);
const sv2 = A.saveView("Full Investigation State");
A.clearCaseEntities();
A.setYearRange(null);
A.clearRadiusQuery();
A.loadView(sv2.id);
const sv2Restored = {
  caseLen: A.state.caseEntities.length,
  yearRange: A.state.yearRange,
  radiusKm: A.state.radiusQuery ? A.state.radiusQuery.km : null,
};
A.deleteView(sv2.id);
A.clearCaseEntities();
A.setYearRange(null);
A.clearRadiusQuery();

out.caseLayer = {
  entityCount: caseSum.entities.length,
  hotspotCount: caseSum.hotspots.length,
  hasExamplePlace3: caseSum.hotspots.some(h => h.note.t === "Example Place" && h.count === 3),
  bannerHasAll3: caseBanner.includes("Example Alpha") && caseBanner.includes("Example Beta") && caseBanner.includes("Example Gamma"),
  bannerHasHotspots: caseBanner.includes("hotspot"),
  zOrderCase,
  mdHasWikilinks: caseMd.includes("[[Example Alpha]]") && caseMd.includes("[[Example Place]]"),
  mdHasZeroUrls: !/https?:\/\//i.test(caseMd),
  pngStartsValid: typeof pngUrl === "string" && pngUrl.startsWith("data:image/png;base64,"),
  sv2Restored,
};

// 13. Globe Decluttering + Map-Space Spiderfy
A.setTheme("dark");
A.setMode("globe");
A.goGlobe();
A.cam.lon = -20; A.cam.lat = 24; A.cam.gZoom = 1.0;
recCtx._reset();
A.draw();
let declutteredStubs = 0;
let prominentHubs = 0;
for (const o of recCtx._ops) {
  if (o.op === "fill" && o.isArc && o.r === 1.25 && Math.abs(o.alpha - 0.52) < 0.01) declutteredStubs++;
  if (o.op === "fill" && o.isArc && o.r >= 2.2 && o.alpha >= 0.99) prominentHubs++;
}

// Spiderfy on dense Manhattan cluster
A.setMode("flat");
A.openCountry(usKey);
A.cam.cx = -73.99; A.cam.cy = 40.73; A.cam.span = 1.5;
A.draw();
const spPt = A.projFlat(nyc.lon, nyc.lat);
const clusterHits = A.pickPins(spPt.x, spPt.y);
const openedSp = A.openSpiderfy(clusterHits, nyc.lat, nyc.lon);
recCtx._reset();
A.draw();
const palD = A.getPalette();
let lastSpokeIdx = -1;
let firstFannedFillIdx = Infinity;
for (let i = 0; i < recCtx._ops.length; i++) {
  const o = recCtx._ops[i];
  if (o.op === "stroke" && !o.isArc && o.style === palD.spiderSpoke) lastSpokeIdx = i;
  if (lastSpokeIdx >= 0 && i > lastSpokeIdx && o.op === "fill" && o.isArc && o.r >= 4.5) {
    if (i < firstFannedFillIdx) firstFannedFillIdx = i;
  }
}
const spCount = A.state.spiderfy ? A.state.spiderfy.notes.length : 0;
const clearedSp = A.clearSpiderfy();
out.declutterAndSpiderfy = {
  declutteredStubs,
  prominentHubs,
  openedSp,
  spCount,
  lastSpokeIdx,
  firstFannedFillIdx,
  spokeBeforePins: lastSpokeIdx >= 0 && firstFannedFillIdx > lastSpokeIdx && firstFannedFillIdx < Infinity,
  clearedSp: !!clearedSp && A.state.spiderfy === null,
};

// 14. Ctrl+K Command Palette Search Across Categories
A.saveView("Saved Palette Probe");
A.ui.openCmdModal();
const cmdOpen = !elements.get("cmd-modal").hidden;
const resCal = A.ui.searchCommandPalette("California");
const resEnt = A.ui.searchCommandPalette("Central Intelligence");
const resTag = A.ui.searchCommandPalette("#policy");
const resSaved = A.ui.searchCommandPalette("Palette Probe");
const resCtry = A.ui.searchCommandPalette("Germany");
const flatItems = (groups) => groups.flatMap(g => g.items || []);
const categories = new Set([
  ...flatItems(resCal).map(r => r.cat),
  ...flatItems(resEnt).map(r => r.cat),
  ...flatItems(resTag).map(r => r.cat),
  ...flatItems(resSaved).map(r => r.cat),
  ...flatItems(resCtry).map(r => r.cat),
]);
A.ui.closeCmdModal();
const cmdClosed = !!elements.get("cmd-modal").hidden;
out.cmdPalette = {
  cmdOpen,
  cmdClosed,
  calCount: flatItems(resCal).length,
  entCount: flatItems(resEnt).length,
  tagCount: flatItems(resTag).length,
  savedCount: flatItems(resSaved).length,
  categories: [...categories],
};

process.stdout.write(JSON.stringify(out));
"""


@unittest.skipUnless(_VAULT_POPULATED, "requires a populated vault (geo index present)")
class AtlasRuntimeVMTests(unittest.TestCase):
    """Headless Node VM behavioral & rendering verification of vault-atlas.html."""

    @classmethod
    def setUpClass(cls):
        _ensure_compiled_html()
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(_NODE_HARNESS)
            harness_path = tf.name
        try:
            proc = subprocess.run(
                ["node", harness_path, OUT_HTML],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        finally:
            os.unlink(harness_path)
        if proc.returncode != 0:
            raise AssertionError(
                f"Node VM verification harness failed (rc={proc.returncode}):\n"
                f"STDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout[:1000]}"
            )
        cls.res = json.loads(proc.stdout)

    def test_dataset_counts(self):
        c = self.res["counts"]
        self.assertEqual(c["notes"], 5065)
        self.assertEqual(c["plotted"], 4445)
        self.assertEqual(c["world"], 242)
        self.assertEqual(c["admin1"], 1921)
        self.assertGreaterEqual(c["entities"], 17000)
        self.assertEqual(c["locToEntitiesLen"], 5065)

    def test_contested_neutrality(self):
        contested = self.res["contested"]
        for name in ("Jerusalem", "Gaza City", "Hebron", "Golan Heights", "Holy Land", "Beit El"):
            rec = contested[name]
            self.assertTrue(rec["found"], f"Expected contested note {name!r} to exist")
            self.assertIsNone(
                rec["spatialWkey"],
                f"Contested neutrality violated for {name!r}: spatialWkey={rec['spatialWkey']!r}",
            )

    def test_3d_orthographic_and_2d_round_trip(self):
        rt = self.res["roundTrip"]
        self.assertLess(
            rt["maxGlobeErr"],
            1e-4,
            f"3D orthographic round-trip error {rt['maxGlobeErr']} >= 1e-4 deg",
        )
        self.assertLess(
            rt["maxFlatErr"],
            1e-6,
            f"2D flat round-trip error {rt['maxFlatErr']} >= 1e-6 deg",
        )

    def test_multi_angle_draws_dark_and_light_zero_nan(self):
        md = self.res["multiDraw"]
        self.assertGreaterEqual(md["drawCalls"], 24)
        self.assertEqual(
            md["nanErrorCount"],
            0,
            f"Found NaN/Infinity Canvas2D coordinates: {md['sample']}",
        )

    def test_z_order_admin1_polygon_strictly_before_region_dots(self):
        for case in self.res["zOrderAdmin1"]:
            self.assertEqual(case["nanErrors"], 0, f"NaN in {case}")
            self.assertTrue(
                case["ok"],
                f"Z-order violated for Admin-1 region {case['regName']} "
                f"({case['mode']}/{case['theme']}): lastShape={case['lastShapeIdx']}, "
                f"firstHalo={case['firstHaloIdx']}, firstPinStroke={case['firstPinStrokeIdx']}, "
                f"halos={case['haloCount']}, pins={case['pinStrokeCount']}",
            )

    def test_z_order_subcity_hull_fallback_strictly_before_dots(self):
        for case in self.res["zOrderHull"]:
            self.assertEqual(case["nanErrors"], 0, f"NaN in {case}")
            self.assertTrue(
                case["ok"],
                f"Z-order violated for NYC convex hull ({case['mode']}): "
                f"lastShape={case['lastShapeIdx']}, firstHalo={case['firstHaloIdx']}, "
                f"firstPinStroke={case['firstPinStrokeIdx']}",
            )

    def test_z_order_entity_mst_arcs_strictly_before_entity_dots(self):
        for case in self.res["zOrderEntity"]:
            self.assertEqual(case["nanErrors"], 0, f"NaN in {case}")
            self.assertTrue(
                case["ok"],
                f"Z-order violated for Entity MST arcs ({case['mode']}): "
                f"lastArc={case['lastArcIdx']} ({case['arcCount']} arcs), "
                f"firstEntDot={case['firstEntDotIdx']} ({case['entDotCount']} dots)",
            )

    def test_direct_map_picking_50m_admin1_and_stacked_pins(self):
        pc = self.res["pickCountry"]
        self.assertEqual(pc["Israel"], "Israel")
        self.assertEqual(pc["Malta"], "Malta")
        self.assertEqual(pc["US"], "United States of America")
        self.assertEqual(pc["UK"], "United Kingdom")

        pa = self.res["pickAdmin1"]
        self.assertEqual(pa["California"], "California")
        self.assertEqual(pa["Texas"], "Texas")
        self.assertEqual(pa["Bavaria"], "Bavaria")
        self.assertIsNotNone(pa["ScotlandRaw"])
        self.assertEqual(pa["ScotlandMapped"], "Scotland")

        st = self.res["stackedManhattan"]
        self.assertGreaterEqual(
            st["count"],
            5,
            f"Expected stacked pin cluster in Manhattan/NYC, got {st}",
        )

    def test_entity_overlay_and_venn_compare(self):
        ec = self.res["entityCompare"]
        self.assertTrue(ec["pickingBeforeB"])
        self.assertTrue(ec["hasA"])
        self.assertTrue(ec["hasB"])
        self.assertFalse(ec["pickingAfterB"])
        self.assertTrue(ec["bannerHasA"])
        self.assertTrue(ec["bannerHasB"])
        self.assertTrue(ec["bannerHasShared"])
        self.assertTrue(ec["clearedCleanly"])

    def test_place_inspector_linked_entities(self):
        ins = self.res["inspector"]
        self.assertTrue(ins["titleShown"])
        self.assertTrue(ins["hasObsidianLink"])
        self.assertGreater(ins["linkedEntityCount"], 10)
        self.assertTrue(ins["showsEntitySection"])
        self.assertTrue(ins["showsTopEntity"])

    def test_saved_views_localstorage_round_trip(self):
        sv = self.res["savedViews"]
        self.assertTrue(sv["savedId"])
        self.assertTrue(sv["persistedInLocalStorage"])
        self.assertTrue(sv["renamedOk"])
        self.assertTrue(sv["loadedOk"])
        self.assertEqual(sv["restored"]["mode"], "flat")
        self.assertEqual(sv["restored"]["level"], "region")
        self.assertEqual(sv["restored"]["curRegion"], "California")
        self.assertAlmostEqual(sv["restored"]["camSpan"], 12.0, places=3)
        self.assertTrue(sv["deletedOk"])

    def test_temporal_year_filter_and_histogram(self):
        t = self.res["temporal"]
        self.assertGreaterEqual(t["bounds"]["datedNotes"], 1000)
        self.assertGreaterEqual(t["bounds"]["datedEntities"], 14000)
        self.assertGreater(t["bucketCount"], 20)
        self.assertGreater(t["maxBucketCount"], 50)
        self.assertLess(t["datedOnly7085"], t["totalNotesAll"])
        self.assertGreater(t["datedOnly7085"], 50)
        self.assertGreater(t["withUndated7085"], t["datedOnly7085"])
        self.assertGreater(t["ents7085"], 100)
        self.assertEqual(t["restoredNotesAll"], t["totalNotesAll"])

    def test_spatial_radius_query_and_z_order(self):
        r = self.res["radius"]
        self.assertGreaterEqual(r["nycNotes"], 80)
        self.assertGreaterEqual(r["nycEntities"], 400)
        self.assertGreater(r["nycTags"], 0)
        self.assertTrue(r["nycSorted"])
        self.assertTrue(r["nycBannerHasKm"])
        self.assertGreaterEqual(r["dcNotes"], 40)
        self.assertGreaterEqual(r["dcEntities"], 800)
        self.assertTrue(r["dcSorted"])
        self.assertTrue(r["clearedOk"])
        for case in r["zOrderRadius"]:
            self.assertEqual(case["nanErrors"], 0, f"NaN in radius draw {case}")
            self.assertTrue(
                case["ok"],
                f"Radius Z-order violated ({case['mode']}/{case['theme']}): "
                f"lastShape={case['lastRadShapeIdx']}, firstHalo={case['firstRadHaloIdx']}, "
                f"firstPinStroke={case['firstRadPinStrokeIdx']}, halos={case['radHaloCount']}",
            )

    def test_multi_entity_case_layer_hotspots_z_order_and_exports(self):
        cl = self.res["caseLayer"]
        self.assertEqual(cl["entityCount"], 3)
        self.assertGreaterEqual(cl["hotspotCount"], 5)
        self.assertTrue(cl["hasExamplePlace3"], "Expected Example Place convergence hotspot with count=3")
        self.assertTrue(cl["bannerHasAll3"])
        self.assertTrue(cl["bannerHasHotspots"])
        for case in cl["zOrderCase"]:
            self.assertEqual(case["nanErrors"], 0, f"NaN in 3-entity case draw {case}")
            self.assertTrue(
                case["ok"],
                f"Case MST Z-order violated ({case['mode']}): "
                f"lastArc={case['lastArcIdx']} ({case['arcCount']} arcs), "
                f"firstPin={case['firstPinIdx']}, hotspotHalos={case['hotspotHaloCount']}",
            )
        self.assertTrue(cl["mdHasWikilinks"])
        self.assertTrue(cl["mdHasZeroUrls"])
        self.assertTrue(cl["pngStartsValid"])
        self.assertEqual(cl["sv2Restored"]["caseLen"], 3)
        self.assertEqual(cl["sv2Restored"]["yearRange"], [1980, 2020])
        self.assertEqual(cl["sv2Restored"]["radiusKm"], 50)

    def test_globe_decluttering_and_map_space_spiderfy(self):
        ds = self.res["declutterAndSpiderfy"]
        self.assertGreater(ds["declutteredStubs"], 100, "Expected low-link stubs softened on global zoom")
        self.assertGreater(ds["prominentHubs"], 50, "Expected prominent hubs kept full-opacity on global zoom")
        self.assertTrue(ds["openedSp"])
        self.assertGreaterEqual(ds["spCount"], 5)
        self.assertTrue(ds["spokeBeforePins"], f"Spiderfy spokes must draw before fanned pins: {ds}")
        self.assertTrue(ds["clearedSp"])

    def test_command_palette_search_across_categories(self):
        cp = self.res["cmdPalette"]
        self.assertTrue(cp["cmdOpen"])
        self.assertTrue(cp["cmdClosed"])
        self.assertGreater(cp["calCount"], 0)
        self.assertGreater(cp["entCount"], 0)
        self.assertGreater(cp["tagCount"], 0)
        self.assertGreater(cp["savedCount"], 0)
        self.assertGreaterEqual(
            len(cp["categories"]),
            4,
            f"Expected >= 4 categories matched in Command Palette, got {cp['categories']}",
        )


if __name__ == "__main__":
    unittest.main()
