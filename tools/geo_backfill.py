#!/usr/bin/env python3
"""geo_backfill.py - Safely backfill blank country: and/or admin1: in ```geo``` blocks.

Uses cached local Natural Earth polygons (_Meta/geo/world-countries-50m.geojson,
world-admin1-50m.geojson, world-admin1-extra.geojson) to fill ONLY blank
`country:` and/or `admin1:` fields on plotted location notes of kind:
city, building, landmark, infrastructure, or region.

Strict OSINT & data-integrity guarantees:
- Additive only: NEVER overwrites existing country:/admin1:/kind:/lat:/lon:.
- NEVER touches prose or tags (asserted byte-for-byte on every patched file).
- NEVER touches country/admin1/landform/waterbody/historical-polity/unclassified kinds.
- NEVER touches contested places or notes in Israel/Palestine/Golan or other
  sovereignty-disputed zones.
- Requires unambiguous single-polygon containment (skips border overlaps).
- Byte-reversible with tar.gz backup + SHA-256 JSONL manifest in _Meta/geo_revision/.

Usage:
    python3 -B .wiki/geo_backfill.py           # dry run (default)
    python3 -B .wiki/geo_backfill.py --apply   # write + backup + verify manifest
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import re
import sys
import tarfile
from typing import Any
import unicodedata

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
INDEX = os.path.join(ROOT, "_Meta", "geo_index.geojson")
WORLD_50M = os.path.join(ROOT, "_Meta", "geo", "world-countries-50m.geojson")
ADMIN1_50M = os.path.join(ROOT, "_Meta", "geo", "world-admin1-50m.geojson")
ADMIN1_EXTRA = os.path.join(ROOT, "_Meta", "geo", "world-admin1-extra.geojson")
REV_DIR = os.path.join(ROOT, "_Meta", "geo_revision")

ALLOWED_KINDS: frozenset[str] = frozenset({
    "city",
    "building",
    "landmark",
    "infrastructure",
    "region",
})

# Explicit sovereignty-neutral / contested notes that must NEVER be assigned a country.
CONTESTED_TITLES: frozenset[str] = frozenset({
    "Jerusalem",
    "East Jerusalem",
    "Old City of Jerusalem",
    "Temple in Jerusalem",
    "BYU Jerusalem Center",
    "Hebron",
    "Golan Heights",
    "Holy Land",
    "Khan Younis",
    "Khan Younis, Gaza",
    "Gaza City",
    "Beit El",
    "Egypt–Gaza border",
    "Egypt-Gaza border",
    "West Bank",
    "Gaza Strip",
    "Palestine",
    "Wadi Hilweh",
    "Kashmir",
    "Korean Demilitarized Zone",
    "Korean Peninsula",
    "Crimea",
    "Taiwan",
    "Kosovo",
    "Northern Cyprus",
    "Western Sahara",
    "Somaliland",
})

# Multi-country, ancient, or non-sovereign regions that should not be collapsed to one state.
TRANSNATIONAL_TITLES: frozenset[str] = frozenset({
    "China–Russia border",
    "Detroit–Windsor",
    "Great Lakes megalopolis",
    "Ho Chi Minh trail",
    "Low Countries",
    "Bermuda Triangle",
    "Berkner Island",
    "Strait of Hormuz",
    "Sumer",
    "Misty Mountain",
    "Free City of Frankfurt",
    "Northumbria",
    "Tusculum",
})

TRANSNATIONAL_TITLE_RE = re.compile(
    r"\b(?:border|demilitarized|dmz|megalopolis|peninsula)\b", re.IGNORECASE
)

# Multi-state / macro-regions where centroid point-in-polygon must NOT guess a single admin1.
MULTI_ADMIN_REGION_RE = re.compile(
    r"\b(?:metropolitan|statistical area|territory|plateau|peninsula|united states|"
    r"manchuria|rhineland|burgundy|waziristan|champagne|sinai)\b",
    re.IGNORECASE,
)

# Disputed/contested sovereign polygons where auto-backfill is strictly forbidden.
DISPUTED_COUNTRIES: frozenset[str] = frozenset({
    "israel",
    "palestine",
    "ncyrus",
    "ncyprus",
    "northerncyprus",
    "wsahara",
    "westernsahara",
    "somaliland",
    "kosovo",
    "taiwan",
    "antarctica",
})

# Sub-national country labels already used as region buckets in the vault.
SUBNATIONAL_COUNTRIES: frozenset[str] = frozenset({
    "England",
    "Scotland",
    "Wales",
    "Bavaria",
    "Catalonia",
    "Chechnya",
    "Dagestan",
    "Utah Territory",
})

# Map Natural Earth country names -> vault canonical country names.
CANONICAL_COUNTRY: dict[str, str] = {
    "United States of America": "United States",
    "Dem. Rep. Congo": "Democratic Republic of the Congo",
    "Congo": "Republic of the Congo",
    "Bosnia and Herz.": "Bosnia and Herzegovina",
    "Central African Rep.": "Central African Republic",
    "Dominican Rep.": "Dominican Republic",
    "Eq. Guinea": "Equatorial Guinea",
    "S. Sudan": "South Sudan",
    "Solomon Is.": "Solomon Islands",
    "Falkland Is.": "Falkland Islands",
    "Cayman Is.": "Cayman Islands",
    "Br. Indian Ocean Ter.": "British Indian Ocean Territory",
    "Fr. S. Antarctic Lands": "French Southern and Antarctic Lands",
    "eSwatini": "Eswatini",
}

COUNTRY_ALIASES: dict[str, str] = {
    "usa": "unitedstatesofamerica",
    "unitedstates": "unitedstatesofamerica",
    "unitedstatesofamerica": "unitedstatesofamerica",
    "uk": "unitedkingdom",
    "unitedkingdom": "unitedkingdom",
    "greatbritain": "unitedkingdom",
    "england": "unitedkingdom",
    "scotland": "unitedkingdom",
    "wales": "unitedkingdom",
    "russia": "russia",
    "russianfederation": "russia",
    "czechia": "czechia",
    "czechrepublic": "czechia",
    "southkorea": "southkorea",
    "korea": "southkorea",
    "northkorea": "northkorea",
    "myanmar": "myanmar",
    "burma": "myanmar",
    "swaziland": "eswatini",
    "eswatini": "eswatini",
    "macedonia": "northmacedonia",
    "northmacedonia": "northmacedonia",
    "congo": "republicofthecongo",
    "republicofthecongo": "republicofthecongo",
    "drcongo": "democraticrepublicofthecongo",
    "demrepcongo": "democraticrepublicofthecongo",
    "democraticrepublicofthecongo": "democraticrepublicofthecongo",
    "easttimor": "timorleste",
    "timorleste": "timorleste",
    "bahamas": "bahamas",
    "thebahamas": "bahamas",
    "serbia": "serbia",
    "republicofserbia": "serbia",
    "germany": "germany",
    "bavaria": "germany",
    "westgermany": "germany",
    "spain": "spain",
    "catalonia": "spain",
}

GEO_BLOCK_RE = re.compile(r"```geo\n(.*?)\n```", re.S)


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return "".join(c for c in s.lower() if c.isalnum())


def country_key(raw: str) -> str:
    n = norm(raw)
    return COUNTRY_ALIASES.get(n, n)


def in_israel_palestine_zone(lon: float, lat: float) -> bool:
    """Conservative bounding guard around Israel, West Bank, Gaza, and Golan Heights."""
    return 34.1 <= lon <= 36.0 and 29.4 <= lat <= 33.4


def _pip_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / (yj - yi) + xi
        ):
            inside = not inside
        j = i
    return inside


def _pip_poly(lon: float, lat: float, poly: list[list[list[float]]]) -> bool:
    if not poly or not _pip_ring(lon, lat, poly[0]):
        return False
    for hole in poly[1:]:
        if _pip_ring(lon, lat, hole):
            return False
    return True


def _geom_bbox(geom: dict[str, Any]) -> tuple[float, float, float, float]:
    minx = miny = 1e9
    maxx = maxy = -1e9
    gtype = geom.get("type")
    polys = (
        [geom["coordinates"]]
        if gtype == "Polygon"
        else geom["coordinates"]
        if gtype == "MultiPolygon"
        else []
    )
    for poly in polys:
        for pt in poly[0]:
            x, y = pt[0], pt[1]
            if x < minx:
                minx = x
            if x > maxx:
                maxx = x
            if y < miny:
                miny = y
            if y > maxy:
                maxy = y
    return (minx, miny, maxx, maxy)


def _point_in_geom(lon: float, lat: float, geom: dict[str, Any]) -> bool:
    gtype = geom.get("type")
    if gtype == "Polygon":
        return _pip_poly(lon, lat, geom["coordinates"])
    if gtype == "MultiPolygon":
        return any(_pip_poly(lon, lat, poly) for poly in geom["coordinates"])
    return False


def load_polygons(
    world_path: str = WORLD_50M,
    admin1_50m: str = ADMIN1_50M,
    admin1_extra: str = ADMIN1_EXTRA,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load country and Admin-1 polygons with precomputed bounding boxes."""
    countries: list[dict[str, Any]] = []
    with open(world_path, encoding="utf-8") as fh:
        wdata = json.load(fh)
    for f in wdata.get("features", []):
        p = f.get("properties") or {}
        geom = f.get("geometry")
        if not geom:
            continue
        raw_name = p.get("NAME") or p.get("ADMIN") or p.get("NAME_LONG") or ""
        if not raw_name:
            continue
        canon = CANONICAL_COUNTRY.get(raw_name, raw_name)
        countries.append({
            "raw": raw_name,
            "name": canon,
            "key": country_key(canon),
            "norm": norm(raw_name),
            "bbox": _geom_bbox(geom),
            "geom": geom,
        })

    admin1: list[dict[str, Any]] = []
    for path in (admin1_50m, admin1_extra):
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as fh:
            adata = json.load(fh)
        for f in adata.get("features", []):
            p = f.get("properties") or {}
            geom = f.get("geometry")
            if not geom:
                continue
            admin_raw = p.get("admin") or ""
            if not admin_raw:
                continue
            c_key = country_key(admin_raw)
            # For UK, prefer constituent nation (England/Scotland/Wales/Northern Ireland)
            # over 232 unitary council districts to match vault convention.
            # For US, prefer `name` so District of Columbia is never mislabeled "Washington".
            if c_key == "unitedkingdom" and p.get("geonunit"):
                label = p["geonunit"]
            elif c_key == "unitedstatesofamerica":
                label = p.get("name") or p.get("name_en") or ""
            else:
                label = p.get("name_en") or p.get("name") or ""
            if not label:
                continue
            admin1.append({
                "admin": admin_raw,
                "country_key": c_key,
                "name": label,
                "bbox": _geom_bbox(geom),
                "geom": geom,
            })

    return countries, admin1


def pick_unambiguous_country(
    lon: float, lat: float, countries: list[dict[str, Any]]
) -> dict[str, Any] | None:
    hits: list[dict[str, Any]] = []
    for c in countries:
        b = c["bbox"]
        if lon < b[0] or lon > b[2] or lat < b[1] or lat > b[3]:
            continue
        if _point_in_geom(lon, lat, c["geom"]):
            hits.append(c)
    return hits[0] if len(hits) == 1 else None


def pick_unambiguous_admin1(
    lon: float, lat: float, expected_ckey: str, admin1: list[dict[str, Any]]
) -> str | None:
    hits: set[str] = set()
    for a in admin1:
        if a["country_key"] != expected_ckey:
            continue
        b = a["bbox"]
        if lon < b[0] or lon > b[2] or lat < b[1] or lat > b[3]:
            continue
        if _point_in_geom(lon, lat, a["geom"]):
            hits.add(a["name"])
    return next(iter(hits)) if len(hits) == 1 else None


def patch_note(
    raw: bytes, new_country: str | None = None, new_admin1: str | None = None
) -> bytes:
    """Fill ONLY blank country:/admin1: lines inside ```geo```; assert byte-reversibility & zero prose diff."""
    text = raw.decode("utf-8")
    m = GEO_BLOCK_RE.search(text)
    if not m:
        raise ValueError("Missing ```geo``` block")

    block = m.group(1)
    new_block = block
    replacements: list[tuple[str, str]] = []

    if new_country:
        cm = re.search(r"^country:[ \t]*$", new_block, flags=re.M)
        if not cm:
            raise ValueError("country: is not blank — refusing to overwrite")
        old_line = cm.group(0)
        new_line = f"country: {new_country}"
        new_block = (
            new_block[: cm.start()] + new_line + new_block[cm.end() :]
        )
        replacements.append((new_line, old_line))

    if new_admin1:
        am = re.search(r"^admin1:[ \t]*$", new_block, flags=re.M)
        if not am:
            raise ValueError("admin1: is not blank — refusing to overwrite")
        old_line = am.group(0)
        new_line = f"admin1: {new_admin1}"
        new_block = (
            new_block[: am.start()] + new_line + new_block[am.end() :]
        )
        replacements.append((new_line, old_line))

    if new_block == block:
        raise ValueError("No-op patch")

    new_text = text[: m.start()] + "```geo\n" + new_block + "\n```" + text[m.end() :]

    # Strict zero-prose-diff check (everything outside ```geo``` is byte-identical)
    prose_before = GEO_BLOCK_RE.sub("", text, count=1)
    prose_after = GEO_BLOCK_RE.sub("", new_text, count=1)
    assert prose_before == prose_after, "Prose or tags changed!"

    # Strict byte-reversibility check
    restored = new_text
    for new_line, old_line in replacements:
        restored = restored.replace(new_line, old_line, 1)
    assert restored == text, "Patch is not byte-reversible!"

    return new_text.encode("utf-8")


def plan_backfill(
    *,
    index_path: str = INDEX,
    world_path: str = WORLD_50M,
    admin1_50m: str = ADMIN1_50M,
    admin1_extra: str = ADMIN1_EXTRA,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Compute safe, unambiguous backfill candidates without modifying any files."""
    countries, admin1 = load_polygons(
        world_path=world_path,
        admin1_50m=admin1_50m,
        admin1_extra=admin1_extra,
    )
    with open(index_path, encoding="utf-8") as fh:
        idx = json.load(fh)

    candidates: list[dict[str, Any]] = []
    skipped = {
        "disallowed_kind": 0,
        "unplaced": 0,
        "already_complete": 0,
        "contested_or_disputed": 0,
        "transnational": 0,
        "ambiguous_or_offshore": 0,
    }

    for f in idx.get("features", []):
        p = f.get("properties") or {}
        title = p.get("title") or f.get("id") or ""
        kind = p.get("kind") or "unclassified"
        geom = f.get("geometry")

        if kind not in ALLOWED_KINDS:
            skipped["disallowed_kind"] += 1
            continue
        if not (geom and geom.get("coordinates")):
            skipped["unplaced"] += 1
            continue

        existing_country = (p.get("country") or "").strip()
        existing_admin1 = (p.get("admin1") or "").strip()
        if existing_country and existing_admin1:
            skipped["already_complete"] += 1
            continue

        lon, lat = float(geom["coordinates"][0]), float(geom["coordinates"][1])

        # Strict contested & Israel/Palestine/Golan safety barrier
        if title in CONTESTED_TITLES or in_israel_palestine_zone(lon, lat):
            skipped["contested_or_disputed"] += 1
            continue
        if existing_country and country_key(existing_country) in DISPUTED_COUNTRIES:
            skipped["contested_or_disputed"] += 1
            continue

        # Never collapse transnational / border regions into a single country
        if not existing_country and (
            title in TRANSNATIONAL_TITLES or TRANSNATIONAL_TITLE_RE.search(title)
        ):
            skipped["transnational"] += 1
            continue

        add_country: str | None = None
        add_admin1: str | None = None

        if not existing_country:
            hit_c = pick_unambiguous_country(lon, lat, countries)
            if not hit_c:
                skipped["ambiguous_or_offshore"] += 1
                continue
            if hit_c["key"] in DISPUTED_COUNTRIES or hit_c["norm"] in DISPUTED_COUNTRIES:
                skipped["contested_or_disputed"] += 1
                continue
            add_country = hit_c["name"]
            eff_ckey = hit_c["key"]
        else:
            eff_ckey = country_key(existing_country)

        allow_admin1 = (
            not existing_admin1
            and existing_country not in SUBNATIONAL_COUNTRIES
            and not (kind == "region" and MULTI_ADMIN_REGION_RE.search(title))
        )
        if allow_admin1:
            hit_a1 = pick_unambiguous_admin1(lon, lat, eff_ckey, admin1)
            if hit_a1 and norm(hit_a1) != norm(title):
                add_admin1 = hit_a1
            elif hit_a1 and kind != "region":
                add_admin1 = hit_a1

        if not add_country and not add_admin1:
            skipped["ambiguous_or_offshore"] += 1
            continue

        candidates.append({
            "title": title,
            "kind": kind,
            "lat": lat,
            "lon": lon,
            "existing_country": existing_country,
            "existing_admin1": existing_admin1,
            "add_country": add_country,
            "add_admin1": add_admin1,
        })

    return candidates, skipped


def verify_manifest(
    backup_path: str, manifest_path: str, root: str = ROOT
) -> tuple[int, list[str]]:
    """Verify 100% SHA-256 match and zero-prose-diff against backup tar & current disk files."""
    errors: list[str] = []
    checked = 0
    with tarfile.open(backup_path, "r:gz") as tar, open(
        manifest_path, encoding="utf-8"
    ) as mf:
        for line in mf:
            if not line.strip():
                continue
            rec = json.loads(line)
            title = rec["title"]
            member_name = title + ".md"
            try:
                fobj = tar.extractfile(member_name)
                if fobj is None:
                    errors.append(f"{title}: missing from backup tar")
                    continue
                orig_raw = fobj.read()
            except KeyError:
                errors.append(f"{title}: missing from backup tar")
                continue

            if hashlib.sha256(orig_raw).hexdigest() != rec["sha256_before"]:
                errors.append(f"{title}: tar sha256_before mismatch")
                continue

            disk_path = os.path.join(root, member_name)
            if not os.path.exists(disk_path):
                errors.append(f"{title}: missing on disk")
                continue
            with open(disk_path, "rb") as df:
                disk_raw = df.read()
            if hashlib.sha256(disk_raw).hexdigest() != rec["sha256_after"]:
                errors.append(f"{title}: disk sha256_after mismatch")
                continue

            prose_before = GEO_BLOCK_RE.sub("", orig_raw.decode("utf-8"), count=1)
            prose_after = GEO_BLOCK_RE.sub("", disk_raw.decode("utf-8"), count=1)
            if prose_before != prose_after:
                errors.append(f"{title}: prose/tags differ from original!")
                continue
            checked += 1
    return checked, errors


def apply_backfill(
    candidates: list[dict[str, Any]],
    *,
    root: str = ROOT,
    rev_dir: str = REV_DIR,
) -> tuple[list[str], list[tuple[str, str]], str | None, str | None]:
    """Apply backfill patches with atomic tar.gz backup and SHA-256 JSONL manifest."""
    if not candidates:
        return [], [], None, None

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    os.makedirs(rev_dir, exist_ok=True)
    backup_path = os.path.join(rev_dir, f"geo-backfill-originals-{stamp}.tar.gz")
    manifest_path = os.path.join(rev_dir, f"geo-backfill-manifest-{stamp}.jsonl")

    applied: list[str] = []
    errors: list[tuple[str, str]] = []

    with tarfile.open(backup_path, "w:gz") as tar, open(
        manifest_path, "w", encoding="utf-8"
    ) as mf:
        for item in sorted(candidates, key=lambda x: x["title"]):
            title = item["title"]
            path = os.path.join(root, title + ".md")
            try:
                with open(path, "rb") as fh:
                    raw = fh.read()
                new_raw = patch_note(
                    raw,
                    new_country=item["add_country"],
                    new_admin1=item["add_admin1"],
                )
                info = tarfile.TarInfo(name=title + ".md")
                info.size = len(raw)
                info.mtime = 0
                tar.addfile(info, io.BytesIO(raw))

                with open(path, "wb") as fh:
                    fh.write(new_raw)

                mf.write(
                    json.dumps(
                        {
                            "title": title,
                            "kind": item["kind"],
                            "country_added": item["add_country"],
                            "admin1_added": item["add_admin1"],
                            "sha256_before": hashlib.sha256(raw).hexdigest(),
                            "sha256_after": hashlib.sha256(new_raw).hexdigest(),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                applied.append(title)
            except Exception as exc:
                errors.append((title, str(exc)))

    return applied, errors, backup_path, manifest_path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Safely backfill blank country:/admin1: fields in ```geo``` blocks from local polygons."
    )
    ap.add_argument(
        "--apply",
        action="store_true",
        help="Write patches with tar.gz backup + SHA-256 manifest (default: dry run).",
    )
    ap.add_argument(
        "--sample",
        type=int,
        default=15,
        help="Number of sample candidates to display in dry-run summary (default: 15).",
    )
    args = ap.parse_args(argv)

    candidates, skipped = plan_backfill()
    c_only = sum(1 for x in candidates if x["add_country"] and not x["add_admin1"])
    a_only = sum(1 for x in candidates if x["add_admin1"] and not x["add_country"])
    both = sum(1 for x in candidates if x["add_country"] and x["add_admin1"])

    print(
        f"BACKFILL PLAN: {len(candidates)} notes "
        f"(both={both}, country_only={c_only}, admin1_only={a_only})"
    )
    print(f"SKIPPED: {skipped}")
    for item in candidates[: args.sample]:
        parts = []
        if item["add_country"]:
            parts.append(f"+country={item['add_country']}")
        if item["add_admin1"]:
            parts.append(f"+admin1={item['add_admin1']}")
        print(f"  [{item['kind']}] {item['title']}: {', '.join(parts)}")

    if not args.apply:
        print("\nDRY RUN — nothing written. Re-run with --apply.")
        return 0

    if not candidates:
        print("Nothing to backfill.")
        return 0

    applied, errs, backup_path, manifest_path = apply_backfill(candidates)
    print(f"\nAPPLIED: {len(applied)} notes ({len(errs)} errors)")
    for t, e in errs[:10]:
        print(f"  ERR {t}: {e}", file=sys.stderr)
    if backup_path and manifest_path:
        checked, verrs = verify_manifest(backup_path, manifest_path)
        print(f"VERIFY: {checked}/{len(applied)} manifest SHA-256 & zero-prose-diff OK ({len(verrs)} errors)")
        for ve in verrs[:10]:
            print(f"  VERIFY ERR: {ve}", file=sys.stderr)
        print(f"backup:   {backup_path}")
        print(f"manifest: {manifest_path}")
        if errs or verrs:
            return 1
    return 1 if errs else 0


if __name__ == "__main__":
    raise SystemExit(main())
