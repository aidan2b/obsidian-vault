"""Data pipeline for the vault's offline Location Atlas.

Loads Natural Earth 50m/110m country boundaries, Admin-1 state/province
polygons, geocoded vault location notes (with clean URL-free excerpts and
inter-location links), and bidirectional entity <-> location references across
the vault. Pure local I/O; zero network access.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import os
import re
from typing import Any, Sequence
import unicodedata

ROOT: str = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
WORLD_50M: str = os.path.join(ROOT, "_Meta", "geo", "world-countries-50m.geojson")
WORLD_110M: str = os.path.join(ROOT, "_Meta", "geo", "world-countries.geojson")
ADMIN1_50M: str = os.path.join(ROOT, "_Meta", "geo", "world-admin1-50m.geojson")
ADMIN1_EXTRA: str = os.path.join(ROOT, "_Meta", "geo", "world-admin1-extra.geojson")
GEO_INDEX: str = os.path.join(ROOT, "_Meta", "geo_index.geojson")
OUT_HTML: str = os.path.join(ROOT, "_Meta", "geo", "vault-atlas.html")
VAULT_NAME: str = os.path.basename(ROOT)

GEO_TAGS: frozenset[str] = frozenset({
    "location",
    "city",
    "country",
    "state",
    "land",
    "water",
    "building",
    "infrastructure",
    "region",
    "landmark",
    "historical-polity",
})

BLOCK_RE: re.Pattern[str] = re.compile(r"```geo\n.*?\n```", re.S)
FENCE_RE: re.Pattern[str] = re.compile(r"```.*?```", re.S)
LINK_RE: re.Pattern[str] = re.compile(r"\[\[([^\]|#]+)(?:\|([^\]]+))?\]\]")
TAG_RE: re.Pattern[str] = re.compile(r"#([A-Za-z0-9][A-Za-z0-9_-]*)")
WS_RE: re.Pattern[str] = re.compile(r"\s+")
MD_IMG_RE: re.Pattern[str] = re.compile(r"!\[[^\]]*\]\([^)]+\)")
MD_LINK_RE: re.Pattern[str] = re.compile(r"\[([^\]]+)\]\([^)]+\)")
FOOTNOTE_RE: re.Pattern[str] = re.compile(r"\[\^[^\]]+\]")
FOOTNOTE_DEF_RE: re.Pattern[str] = re.compile(r"^\[\^[^\]]+\]:.*$", re.M)
INLINE_CODE_RE: re.Pattern[str] = re.compile(r"`[^`]+`")
DOC_ID_RE: re.Pattern[str] = re.compile(r"\b[A-Z]{2,10}[\s_-]*\d{5,}\b", re.IGNORECASE)
URL_RE: re.Pattern[str] = re.compile(
    r"<?(?:https?|ftp|file)://[^\s<>)\"']*>?", re.IGNORECASE
)
WWW_RE: re.Pattern[str] = re.compile(
    r"\bwww\.[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:/[^\s<>)\"']*)?", re.IGNORECASE
)
# Strict 4-digit historical years (1500..2026) avoiding IDs, decimals, currencies, and URLs.
YEAR_RE: re.Pattern[str] = re.compile(
    r"(?<![A-Za-z0-9_.$£€¥#])(1[5-9]\d{2}|20(?:[01]\d|2[0-6]))"
    r"(?:(?:'?s)?(?![A-Za-z0-9_]))(?!\.\d)(?!,\d{3})"
)


@dataclass
class AtlasData:
    """Complete serialized-ready dataset for the offline Location Atlas."""

    world: list[dict[str, Any]]
    is_50m: bool
    admin1: list[dict[str, Any]]
    notes: list[dict[str, Any]]
    entities: dict[str, Any]
    generated: str
    vault_name: str
    stats: dict[str, Any]


def norm(name: str) -> str:
    """Normalize a place name for accent- and punctuation-insensitive matching."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return "".join(c for c in s.lower() if c.isalnum())


def strip_external_urls(text: str) -> str:
    """Remove any external URLs or bare www links so zero URLs leak into excerpts."""
    cleaned = URL_RE.sub("", text)
    cleaned = WWW_RE.sub("", cleaned)
    return cleaned


def extract_year_range(text: str, title: str = "") -> list[int] | None:
    """Extract [min_year, max_year] for historical years (1500..2026) from note prose.

    Strips fenced blocks (including ```geo), footnote citation lines, inline code,
    markdown link targets, external URLs, and document IDs before scanning
    strict word-bounded 4-digit years.
    """
    cleaned = FENCE_RE.sub(" ", text)
    cleaned = FOOTNOTE_DEF_RE.sub(" ", cleaned)
    cleaned = INLINE_CODE_RE.sub(" ", cleaned)
    cleaned = MD_IMG_RE.sub(" ", cleaned)
    cleaned = MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = strip_external_urls(cleaned)
    cleaned = DOC_ID_RE.sub(" ", cleaned)
    cleaned = LINK_RE.sub(lambda m: m.group(2) or m.group(1), cleaned)
    cleaned = TAG_RE.sub(" ", cleaned)

    haystack = f"{title} {cleaned}" if title else cleaned
    years = [int(m.group(1)) for m in YEAR_RE.finditer(haystack)]
    if not years:
        return None
    return [min(years), max(years)]


def safe_json_dumps(obj: Any) -> str:
    """Serialize JSON compactly and escape '</' to prevent premature </script> breaks."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )


def dp_simplify_ring(
    ring: Sequence[Sequence[float]], tol: float, nd: int = 2
) -> list[list[float]]:
    """Simplify a polygon ring with iterative Douglas-Peucker and round coordinates."""
    if not ring:
        return []
    if tol <= 0 or len(ring) <= 5:
        out = [[round(float(p[0]), nd), round(float(p[1]), nd)] for p in ring]
        if out and out[0] != out[-1]:
            out.append(out[0])
        return out

    pts = list(ring[:-1]) if ring[0] == ring[-1] else list(ring)
    n = len(pts)
    if n <= 4:
        out = [[round(float(p[0]), nd), round(float(p[1]), nd)] for p in ring]
        if out and out[0] != out[-1]:
            out.append(out[0])
        return out

    keep = [False] * n
    keep[0] = keep[n - 1] = True
    stack: list[tuple[int, int]] = [(0, n - 1)]
    tol2 = tol * tol

    while stack:
        a, b = stack.pop()
        if b - a <= 1:
            continue
        x1, y1 = pts[a][0], pts[a][1]
        x2, y2 = pts[b][0], pts[b][1]
        dx, dy = x2 - x1, y2 - y1
        denom = dx * dx + dy * dy
        best_i, best_d2 = -1, -1.0
        for i in range(a + 1, b):
            px, py = pts[i][0], pts[i][1]
            if denom < 1e-12:
                d2 = (px - x1) ** 2 + (py - y1) ** 2
            else:
                t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / denom))
                d2 = (px - (x1 + t * dx)) ** 2 + (py - (y1 + t * dy)) ** 2
            if d2 > best_d2:
                best_d2, best_i = d2, i
        if best_d2 > tol2 and best_i > 0:
            keep[best_i] = True
            stack.append((a, best_i))
            stack.append((best_i, b))

    out = [
        [round(float(pts[i][0]), nd), round(float(pts[i][1]), nd)]
        for i in range(n)
        if keep[i]
    ]
    if len(out) < 3:
        out = [[round(float(p[0]), nd), round(float(p[1]), nd)] for p in ring[:4]]
    if out and out[0] != out[-1]:
        out.append(out[0])
    return out


def round_geom(geom: dict[str, Any], nd: int = 2, tol: float = 0.0) -> dict[str, Any]:
    """Simplify and round a GeoJSON Polygon or MultiPolygon geometry."""
    gtype = geom.get("type")
    if gtype == "Polygon":
        return {
            "type": "Polygon",
            "coordinates": [dp_simplify_ring(r, tol, nd) for r in geom["coordinates"]],
        }
    if gtype == "MultiPolygon":
        parts: list[list[list[list[float]]]] = []
        for poly in geom["coordinates"]:
            outer = dp_simplify_ring(poly[0], tol, nd)
            if len(outer) >= 4:
                holes = [dp_simplify_ring(h, tol, nd) for h in poly[1:]]
                parts.append([outer] + [h for h in holes if len(h) >= 4])
        if not parts and geom["coordinates"]:
            parts = [[dp_simplify_ring(geom["coordinates"][0][0], tol, nd)]]
        return {"type": "MultiPolygon", "coordinates": parts}
    return geom


def load_world(
    world_50m: str = WORLD_50M,
    world_110m: str = WORLD_110M,
    tol_50m: float = 0.04,
) -> tuple[list[dict[str, Any]], bool]:
    """Load 50m world countries GeoJSON (falling back to 110m if unavailable)."""
    is_50m = os.path.exists(world_50m)
    world_path = world_50m if is_50m else world_110m
    world_tol = tol_50m if is_50m else 0.0

    with open(world_path, encoding="utf-8") as fh:
        world = json.load(fh)

    feats: list[dict[str, Any]] = []
    for f in world.get("features", []):
        p = f.get("properties") or {}
        geom = f.get("geometry")
        if not geom:
            continue
        lx, ly = p.get("LABEL_X"), p.get("LABEL_Y")
        if lx is None or lx == -99 or ly is None or ly == -99:
            b = f.get("bbox") or [-180, -90, 180, 90]
            lx, ly = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        # Never include SOVEREIGNT here — it collides territories with parent states.
        alias_names: list[str] = []
        for field in ("NAME", "NAME_LONG", "ADMIN", "BRK_NAME"):
            v = p.get(field)
            if v and v not in alias_names:
                alias_names.append(v)
        feats.append({
            "n": p.get("NAME") or p.get("NAME_LONG") or "",
            "nl": p.get("NAME_LONG") or p.get("NAME") or "",
            "al": alias_names,
            "iso": p.get("ISO_A3_EH") or "",
            "ct": p.get("CONTINENT") or "",
            "sr": p.get("SUBREGION") or "",
            "lx": round(float(lx), 3),
            "ly": round(float(ly), 3),
            "g": round_geom(geom, nd=2, tol=world_tol),
        })
    return feats, is_50m


def load_admin1(
    admin1_50m: str = ADMIN1_50M,
    admin1_extra: str = ADMIN1_EXTRA,
    tol_50m: float = 0.05,
    tol_extra: float = 0.06,
) -> list[dict[str, Any]]:
    """Load cached 50m + extracted European/global Admin-1 state/province polygons."""
    out: list[dict[str, Any]] = []
    sources = [(admin1_50m, tol_50m), (admin1_extra, tol_extra)]
    for path, tol in sources:
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        for f in data.get("features", []):
            p = f.get("properties") or {}
            geom = f.get("geometry")
            if not geom:
                continue
            name = p.get("name_en") or p.get("name") or ""
            if not name:
                continue
            al: list[str] = []
            for fld in ("name_en", "name", "woe_name", "postal"):
                v = p.get(fld)
                if v and v not in al:
                    al.append(v)
            rec: dict[str, Any] = {
                "c": p.get("admin") or "",
                "n": name,
                "al": al,
                "g": round_geom(geom, nd=2, tol=tol),
            }
            if p.get("region"):
                rec["rg"] = p["region"]
            if p.get("geonunit"):
                rec["gu"] = p["geonunit"]
            out.append(rec)
    return out


def _extract_note_details(
    title: str, id_to_idx: dict[str, int], root: str = ROOT
) -> tuple[str, list[int], list[int] | None]:
    """Extract clean prose excerpt, up to 24 outbound geo-note indices, and [minY, maxY]."""
    path = os.path.join(root, title + ".md")
    if not os.path.exists(path):
        return "", [], None
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            txt = fh.read()
    except OSError:
        return "", [], None

    linked: list[int] = []
    seen: set[str] = set()
    for m in LINK_RE.finditer(txt):
        target = m.group(1).strip()
        if target == title or target in seen:
            continue
        idx = id_to_idx.get(target)
        if idx is not None:
            seen.add(target)
            linked.append(idx)

    lines = txt.splitlines()
    body = BLOCK_RE.sub("", "\n".join(lines[1:])).strip()
    prose_lines: list[str] = []
    for line in body.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith(("http://", "https://", "ftp://", "#", "---", "![", ">", "|", "```", "[^")):
            continue
        # Strip markdown images, links, wikilinks, footnote markers, and any bare external URLs
        s = MD_IMG_RE.sub("", s)
        s = MD_LINK_RE.sub(r"\1", s)
        s = LINK_RE.sub(lambda m: m.group(2) or m.group(1), s)
        s = FOOTNOTE_RE.sub("", s)
        s = strip_external_urls(s)
        s = s.replace("**", "").replace("__", "").strip("-*• ").strip()
        s = WS_RE.sub(" ", s).strip()
        if len(s) >= 12:
            prose_lines.append(s)
        if sum(len(x) for x in prose_lines) >= 200:
            break

    excerpt = WS_RE.sub(" ", " ".join(prose_lines)).strip()
    excerpt = strip_external_urls(excerpt).strip()
    if len(excerpt) > 190:
        excerpt = excerpt[:187].rsplit(" ", 1)[0] + "…"
    yr = extract_year_range(txt, title=title)
    return excerpt, linked[:24], yr


def extract_excerpt_and_links(
    title: str, id_to_idx: dict[str, int], root: str = ROOT
) -> tuple[str, list[int]]:
    """Extract a short clean URL-free prose excerpt and up to 24 outbound geo-note indices."""
    excerpt, linked, _ = _extract_note_details(title, id_to_idx, root=root)
    return excerpt, linked


def load_notes(
    index_path: str = GEO_INDEX, root: str = ROOT
) -> tuple[list[dict[str, Any]], dict[str, int], dict[str, Any]]:
    """Load geocoded vault notes from geo_index.geojson and enrich with excerpts & geo-links."""
    with open(index_path, encoding="utf-8") as fh:
        idx = json.load(fh)

    features = idx.get("features", [])
    id_to_idx: dict[str, int] = {f["id"]: i for i, f in enumerate(features)}

    notes: list[dict[str, Any]] = []
    plotted = 0
    with_excerpt = 0
    with_years = 0
    total_links = 0

    for i, f in enumerate(features):
        p = f.get("properties") or {}
        geom = f.get("geometry")
        lon: float | None = None
        lat: float | None = None
        if geom and geom.get("coordinates"):
            lon = round(float(geom["coordinates"][0]), 5)
            lat = round(float(geom["coordinates"][1]), 5)
            plotted += 1
        elif p.get("lat") is not None and p.get("lon") is not None:
            lat = round(float(p["lat"]), 5)
            lon = round(float(p["lon"]), 5)
            plotted += 1

        rtags = [t for t in (p.get("tags") or []) if t not in GEO_TAGS]
        excerpt, links, yr = _extract_note_details(f["id"], id_to_idx, root=root)
        if excerpt:
            with_excerpt += 1
        if yr is not None:
            with_years += 1
        total_links += len(links)

        rec: dict[str, Any] = {
            "i": i,
            "t": f["id"],
            "k": p.get("kind") or "unclassified",
            "a": p.get("admin1") or "",
            "c": p.get("country") or "",
            "in": p.get("inbound_links") or 0,
        }
        if lat is not None and lon is not None:
            rec["lat"] = lat
            rec["lon"] = lon
        if rtags:
            rec["tg"] = rtags
        if excerpt:
            rec["ex"] = excerpt
        if links:
            rec["lk"] = links
        if yr is not None:
            rec["yr"] = yr
        notes.append(rec)

    meta = {
        "generated": idx.get("meta", {}).get("generated", ""),
        "plotted": plotted,
        "with_excerpt": with_excerpt,
        "with_years": with_years,
        "total_links": total_links,
    }
    return notes, id_to_idx, meta


def build_entity_index(id_to_idx: dict[str, int], root: str = ROOT) -> dict[str, Any]:
    """Scan non-geo root and Synthesis notes for bidirectional entity <-> location links."""
    inbound: Counter[str] = Counter()
    ent_locs: dict[str, set[int]] = {}
    ent_tags: dict[str, list[str]] = {}
    ent_years: dict[str, list[int]] = {}
    all_non_geo: dict[str, str] = {}

    scan_dirs = [("", root), ("Synthesis/", os.path.join(root, "Synthesis"))]
    for prefix, directory in scan_dirs:
        if not os.path.isdir(directory):
            continue
        for entry in os.scandir(directory):
            if not entry.is_file() or not entry.name.endswith(".md"):
                continue
            title = entry.name[:-3]
            if not prefix and title in ("AGENTS", "README", "CLAUDE"):
                continue
            full = prefix + title
            is_geo = not prefix and title in id_to_idx
            if not is_geo and title not in all_non_geo:
                all_non_geo[title] = full
            try:
                with open(entry.path, encoding="utf-8", errors="ignore") as fh:
                    txt = fh.read()
            except OSError:
                continue

            seen_t: set[str] = set()
            locs: set[int] = set()
            for m in LINK_RE.finditer(txt):
                tgt = m.group(1).strip()
                if tgt == title or tgt in seen_t:
                    continue
                seen_t.add(tgt)
                inbound[tgt] += 1
                gi = id_to_idx.get(tgt)
                if gi is not None:
                    locs.add(gi)

            if is_geo:
                continue
            first_line = txt.splitlines()[0] if txt else ""
            tags = [
                t.lower()
                for t in TAG_RE.findall(first_line)
                if t.lower() not in GEO_TAGS
            ][:5]
            ent_tags[full] = tags
            yr = extract_year_range(txt, title=title)
            if yr is not None:
                ent_years[full] = yr
            if locs:
                ent_locs[full] = locs

    # Reverse pass: capture location -> non-geo entity links
    for title, gi in id_to_idx.items():
        path = os.path.join(root, title + ".md")
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8", errors="ignore") as fh:
                txt = fh.read()
        except OSError:
            continue
        for m in LINK_RE.finditer(txt):
            tgt = m.group(1).strip()
            full = all_non_geo.get(tgt)
            if full:
                ent_locs.setdefault(full, set()).add(gi)

    tag_vocab: list[str] = []
    tag_to_id: dict[str, int] = {}
    rows: list[list[Any]] = []
    for full, locs in sorted(
        ent_locs.items(),
        key=lambda kv: (-inbound[kv[0].split("/")[-1]], -len(kv[1]), kv[0]),
    ):
        tids: list[int] = []
        for t in ent_tags.get(full, ()):
            tid = tag_to_id.get(t)
            if tid is None:
                tid = len(tag_vocab)
                tag_to_id[t] = tid
                tag_vocab.append(t)
            tids.append(tid)
        row: list[Any] = [full, inbound[full.split("/")[-1]], sorted(locs), tids]
        yr = ent_years.get(full)
        if yr is not None:
            row.append(yr)
        rows.append(row)

    return {"tv": tag_vocab, "e": rows}


def load_atlas_data(
    root: str = ROOT,
    *,
    world_50m: str | None = None,
    world_110m: str | None = None,
    admin1_50m: str | None = None,
    admin1_extra: str | None = None,
    index_path: str | None = None,
) -> AtlasData:
    """Load and assemble the complete Location Atlas dataset from disk."""
    w50 = world_50m or os.path.join(root, "_Meta", "geo", "world-countries-50m.geojson")
    w110 = world_110m or os.path.join(root, "_Meta", "geo", "world-countries.geojson")
    a50 = admin1_50m or os.path.join(root, "_Meta", "geo", "world-admin1-50m.geojson")
    aex = admin1_extra or os.path.join(root, "_Meta", "geo", "world-admin1-extra.geojson")
    idx_p = index_path or os.path.join(root, "_Meta", "geo_index.geojson")

    world, is_50m = load_world(world_50m=w50, world_110m=w110)
    admin1 = load_admin1(admin1_50m=a50, admin1_extra=aex)
    notes, id_to_idx, note_meta = load_notes(index_path=idx_p, root=root)
    entities = build_entity_index(id_to_idx, root=root)
    ent_edges = sum(len(r[2]) for r in entities["e"])
    ent_years_cnt = sum(1 for r in entities["e"] if len(r) >= 5)

    stats = {
        "countries": len(world),
        "is_50m": is_50m,
        "admin1": len(admin1),
        "notes": len(notes),
        "plotted": note_meta["plotted"],
        "excerpts": note_meta["with_excerpt"],
        "notes_with_years": note_meta["with_years"],
        "geo_links": note_meta["total_links"],
        "entities": len(entities["e"]),
        "entities_with_years": ent_years_cnt,
        "entity_links": ent_edges,
    }
    return AtlasData(
        world=world,
        is_50m=is_50m,
        admin1=admin1,
        notes=notes,
        entities=entities,
        generated=note_meta["generated"],
        vault_name=os.path.basename(root),
        stats=stats,
    )
