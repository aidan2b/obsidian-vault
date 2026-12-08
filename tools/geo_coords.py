#!/usr/bin/env python3
"""geo_coords.py - fill lat/lon in geo blocks from Wikipedia + Wikidata APIs.

Reads _Meta/geo_index.geojson; queries en.wikipedia.org (50 titles/request,
redirects resolved, colimit=max, coprimary=primary, Earth-globe only,
disambiguation-aware), with optional Wikidata P625 fallback (Earth Q2 only)
for non-disambiguation Wikipedia articles that omit prop=coordinates.

Writes ONLY lat:/lon: values into each note's existing ```geo``` block --
never touches country:, admin1:, kind:, tags, or prose. Byte-reversible with
tar.gz backup + SHA-256 manifest.

Usage:
    python3 .wiki/geo_coords.py --list
    python3 .wiki/geo_coords.py --country Netherlands [--wikidata] [--apply]
    python3 .wiki/geo_coords.py --all [--wikidata] [--apply]
    python3 .wiki/geo_coords.py --terrestrial [--wikidata] [--apply]
"""

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
INDEX = os.path.join(ROOT, "_Meta", "geo_index.geojson")
REV_DIR = os.path.join(ROOT, "_Meta", "geo_revision")
WIKI_API = "https://en.wikipedia.org/w/api.php"
WD_API = "https://www.wikidata.org/w/api.php"
UA = "vault-atlas/1.1 (personal research vault)"
BATCH = 50
EARTH_QID = "http://www.wikidata.org/entity/Q2"

NON_TERRESTRIAL = {
    "Moon", "Mars", "Venus", "Sun", "Mercury", "Mercury (planet)",
    "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto", "Earth",
    "Milky Way", "Solar System", "UNESCO World Heritage Site",
    "Black site", "The Trip", "Lolita Express", "ASCO", "Wanda Group",
}


def load_pending(include_unassigned=False):
    idx = json.load(open(INDEX, encoding="utf-8"))
    pending = {}  # group_key -> [titles]
    meta = {}     # title -> (country, kind)
    skipped = []
    for f in idx["features"]:
        p = f["properties"]
        title = p["title"]
        country = p.get("country") or ""
        kind = p.get("kind") or "unclassified"
        geom = f.get("geometry")
        if (geom and geom.get("coordinates")) or p.get("lat") or p.get("lon"):
            continue  # already has coords
        if kind == "historical-polity":
            skipped.append((title, "historical polity - no modern coords"))
            continue
        if title in NON_TERRESTRIAL:
            skipped.append((title, "non-terrestrial / out of scope"))
            continue
        if not country:
            if not include_unassigned:
                skipped.append((title, "no country (contested/unset)"))
                continue
            group = f"[unassigned:{kind}]"
        else:
            group = country
        pending.setdefault(group, []).append(title)
        meta[title] = (country or group, kind)
    return pending, meta, skipped


class RateLimited(Exception):
    def __init__(self, retry_after=None):
        self.retry_after = retry_after


def _retry_after(err):
    try:
        v = err.headers.get("Retry-After")
        return int(v) if v else None
    except Exception:
        return None


def _fetch_json(api_url, params):
    req = urllib.request.Request(
        api_url + "?" + urllib.parse.urlencode(params),
        headers={"User-Agent": UA},
    )
    waits = [None, 12, 35, 80]
    last_err = None
    for attempt, fixed in enumerate(waits):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            last_err = e
            delay = fixed if fixed is not None else _retry_after(e) or 10
            print(
                f"  429 rate-limited ({api_url.split('/')[2]}), backing off {delay}s "
                f"(attempt {attempt + 1}/{len(waits)})",
                flush=True,
            )
            time.sleep(delay)
    raise RateLimited() from last_err


def fetch_wiki_batch(titles):
    base_params = {
        "action": "query",
        "format": "json",
        "redirects": "1",
        "prop": "coordinates|pageprops",
        "colimit": "max",
        "coprimary": "primary",
        "ppprop": "wikibase_item|disambiguation",
        "titles": "|".join(titles),
    }
    merged = {"query": {"pages": {}, "redirects": [], "normalized": []}}
    cont = {}
    for _ in range(20):
        params = dict(base_params, **cont)
        data = _fetch_json(WIKI_API, params)
        q = data.get("query", {})
        for pid, pg in q.get("pages", {}).items():
            if pid not in merged["query"]["pages"]:
                merged["query"]["pages"][pid] = pg
            else:
                cur = merged["query"]["pages"][pid]
                if pg.get("coordinates") and not cur.get("coordinates"):
                    cur["coordinates"] = pg["coordinates"]
                if pg.get("pageprops"):
                    cur.setdefault("pageprops", {}).update(pg["pageprops"])
        for key in ("redirects", "normalized"):
            if q.get(key):
                existing = {tuple(sorted(x.items())) for x in merged["query"][key]}
                for item in q[key]:
                    sig = tuple(sorted(item.items()))
                    if sig not in existing:
                        merged["query"][key].append(item)
                        existing.add(sig)
        if "continue" not in data:
            break
        cont = data["continue"]
        time.sleep(0.5)
    return merged


def norm_title(t):
    return t.replace("_", " ").replace(" ", "_").lower()


def resolve_wiki_pages(data, titles):
    """Map requested title -> status dict:
       {'status': 'OK', 'lat': float, 'lon': float, 'source': 'wikipedia'}
       {'status': 'DISAMBIG'}
       {'status': 'NON_EARTH', 'globe': str}
       {'status': 'NO_COORDS', 'qid': str|None}
       {'status': 'MISSING'}
    """
    q = data.get("query", {})
    pages = {int(k): v for k, v in q.get("pages", {}).items()}
    redir = {r["from"]: r["to"] for r in q.get("redirects", [])}
    norm = {n["from"]: n["to"] for n in q.get("normalized", [])}
    id_by_title = {}
    for pid, pg in pages.items():
        t = pg.get("title")
        if t:
            id_by_title[norm_title(t)] = pid

    out = {}
    for t in titles:
        cur = t
        for _ in range(4):
            nxt = norm.get(cur) or redir.get(cur)
            if not nxt or norm_title(nxt) == norm_title(cur):
                break
            cur = nxt
        pg = pages.get(id_by_title.get(norm_title(cur)))
        if not pg or pg.get("missing") is not None:
            out[t] = {"status": "MISSING"}
            continue
        pprops = pg.get("pageprops") or {}
        if "disambiguation" in pprops:
            out[t] = {"status": "DISAMBIG"}
            continue
        coords = pg.get("coordinates")
        if coords:
            c0 = coords[0]
            globe = (c0.get("globe") or "earth").lower()
            if globe != "earth":
                out[t] = {"status": "NON_EARTH", "globe": globe}
            else:
                out[t] = {
                    "status": "OK",
                    "lat": float(c0["lat"]),
                    "lon": float(c0["lon"]),
                    "source": "wikipedia",
                }
        else:
            out[t] = {"status": "NO_COORDS", "qid": pprops.get("wikibase_item")}
    return out


def fetch_wikidata_p625(qids):
    """Fetch Earth (Q2) P625 coordinates from Wikidata for up to 50 QIDs per request."""
    out = {}
    unique = sorted(set(qids))
    for i in range(0, len(unique), BATCH):
        chunk = unique[i:i + BATCH]
        params = {
            "action": "wbgetentities",
            "ids": "|".join(chunk),
            "props": "claims",
            "format": "json",
        }
        data = None
        for attempt in range(2):
            try:
                data = _fetch_json(WD_API, params)
                break
            except RateLimited:
                print("  Wikidata still rate-limited; pausing 90s", flush=True)
                time.sleep(90)
            except (urllib.error.URLError, OSError) as e:
                print(f"  ERROR Wikidata batch: {e}", file=sys.stderr, flush=True)
                break
        if not data:
            continue
        for qid, ent in data.get("entities", {}).items():
            claims = (ent.get("claims") or {}).get("P625") or []
            best = None
            for rank_want in ("preferred", "normal"):
                for cl in claims:
                    if cl.get("rank") != rank_want:
                        continue
                    ms = cl.get("mainsnak") or {}
                    if ms.get("snaktype") != "value":
                        continue
                    val = (ms.get("datavalue") or {}).get("value") or {}
                    if val.get("globe") != EARTH_QID:
                        continue
                    lat, lon = val.get("latitude"), val.get("longitude")
                    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
                        best = (float(lat), float(lon))
                        break
                if best:
                    break
            if best:
                out[qid] = best
        time.sleep(1.2)
    return out


def query_wiki_with_fallback(chunk):
    """Resolve titles via Wikipedia; retry MISSING titles with ', suffix' stripped."""
    res = resolve_wiki_pages(fetch_wiki_batch(chunk), chunk)
    miss = [t for t, v in res.items() if v["status"] == "MISSING" and "," in t]
    if miss:
        fb = {t: t.split(",")[0].strip() for t in miss}
        fb = {t: base for t, base in fb.items() if base and base != t}
        if fb:
            try:
                res2 = resolve_wiki_pages(
                    fetch_wiki_batch(sorted(set(fb.values()))),
                    sorted(set(fb.values())),
                )
            except (urllib.error.URLError, OSError, RateLimited):
                res2 = {}
            for t, base in fb.items():
                v = res2.get(base)
                if v and v["status"] in ("OK", "NO_COORDS", "DISAMBIG", "NON_EARTH"):
                    res[t] = v
    return res


BLOCK_RE = re.compile(r"```geo\n(.*?)\n```", re.S)


def patch_note(raw: bytes, lat: float, lon: float):
    """Set lat:/lon: values inside the geo block. Returns new bytes."""
    text = raw.decode("utf-8")
    m = BLOCK_RE.search(text)
    if not m:
        raise ValueError("no geo block")
    block = m.group(1)

    def repl(base, key, val):
        return re.sub(rf"^{key}:.*$", f"{key}: {val}", base, flags=re.M)

    lat_val, lon_val = repr(round(lat, 6)), repr(round(lon, 6))
    new_block = repl(block, "lat", lat_val)
    new_block = repl(new_block, "lon", lon_val)
    assert re.search(rf"^lat: {re.escape(lat_val)}$", new_block, flags=re.M), "lat not patched"
    assert re.search(rf"^lon: {re.escape(lon_val)}$", new_block, flags=re.M), "lon not patched"
    new_text = text[:m.start()] + "```geo\n" + new_block + "\n```" + text[m.end():]
    old_lat = re.search(r"^lat:.*$", block, flags=re.M).group(0)
    old_lon = re.search(r"^lon:.*$", block, flags=re.M).group(0)
    new_lat = re.search(r"^lat:.*$", new_block, flags=re.M).group(0)
    new_lon = re.search(r"^lon:.*$", new_block, flags=re.M).group(0)
    restored = new_text.replace(new_lat, old_lat, 1).replace(new_lon, old_lon, 1)
    assert restored == text, "patch is not byte-reversible"
    return new_text.encode("utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--list", action="store_true", help="pending counts per group")
    ap.add_argument("--country", help="process one country")
    ap.add_argument("--all", action="store_true", help="all country-assigned notes")
    ap.add_argument("--terrestrial", action="store_true",
                    help="all unplaced terrestrial notes (packed 50/batch, incl. unassigned country)")
    ap.add_argument("--wikidata", action="store_true",
                    help="fallback to Wikidata P625 (Earth Q2) for non-disambig articles without Wikipedia coords")
    ap.add_argument("--limit", type=int, default=0, help="cap titles for this run")
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    ap.add_argument("--report", help="optional path to write full JSON summary/miss report")
    args = ap.parse_args()

    include_unassigned = bool(args.terrestrial)
    pending, meta, skipped = load_pending(include_unassigned=include_unassigned)
    total = sum(len(v) for v in pending.values())
    if args.list:
        print(f"pending: {total} notes across {len(pending)} groups (skipped: {len(skipped)})")
        for c, ts in sorted(pending.items(), key=lambda kv: -len(kv[1])):
            print(f"{len(ts):5}  {c}")
        return

    if not args.country and not args.all and not args.terrestrial:
        ap.error("need --list, --country X, --all, or --terrestrial")

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")

    # Build list of (label, chunk) batches
    batches = []
    if args.terrestrial:
        all_titles = []
        for g in sorted(pending):
            all_titles.extend(pending[g])
        if args.limit:
            all_titles = all_titles[:args.limit]
        for i in range(0, len(all_titles), BATCH):
            batches.append((f"batch {i // BATCH + 1}/{(len(all_titles) + BATCH - 1) // BATCH}", all_titles[i:i + BATCH]))
    else:
        countries = [args.country] if args.country else sorted(pending)
        for c in countries:
            ts = pending.get(c, [])
            if args.limit:
                ts = ts[:args.limit]
            for i in range(0, len(ts), BATCH):
                batches.append((c, ts[i:i + BATCH]))

    found = {}          # title -> (lat, lon, source)
    no_coords = []      # (group, title, qid)
    disambig = []       # (group, title)
    non_earth = []      # (group, title, globe)
    missing = []        # (group, title)
    failed = []         # title
    done = 0

    for idx_b, (label, chunk) in enumerate(batches, 1):
        res = None
        for attempt in range(2):
            try:
                res = query_wiki_with_fallback(chunk)
                break
            except RateLimited:
                print("  batch still rate-limited; pausing 120s for final retry", flush=True)
                time.sleep(120)
            except (urllib.error.URLError, OSError) as e:
                print(f"  ERROR batch ({label}): {e}", file=sys.stderr, flush=True)
                break
        if res is None:
            failed.extend(chunk)
            continue
        for t, v in res.items():
            done += 1
            grp = meta.get(t, (label, ""))[0]
            st = v["status"]
            if st == "OK":
                found[t] = (v["lat"], v["lon"], v["source"])
            elif st == "DISAMBIG":
                disambig.append((grp, t))
            elif st == "NON_EARTH":
                non_earth.append((grp, t, v.get("globe", "")))
            elif st == "NO_COORDS":
                no_coords.append((grp, t, v.get("qid")))
            else:
                missing.append((grp, t))
        print(
            f"[{idx_b}/{len(batches)}] {label} ({len(chunk)}): "
            f"found={len(found)} no-coords={len(no_coords)} disambig={len(disambig)} "
            f"non-earth={len(non_earth)} missing={len(missing)} failed={len(failed)}",
            flush=True,
        )
        time.sleep(1.5)

    # Optional Wikidata P625 fallback for non-disambiguation NO_COORDS with QID
    wd_hits = 0
    if args.wikidata and no_coords:
        qid_items = [(grp, t, qid) for grp, t, qid in no_coords if qid]
        if qid_items:
            print(f"\n== Wikidata P625 fallback for {len(qid_items)} QIDs ==", flush=True)
            wd_map = fetch_wikidata_p625([q for _, _, q in qid_items])
            still_no_coords = []
            for grp, t, qid in no_coords:
                if qid and qid in wd_map:
                    lat, lon = wd_map[qid]
                    found[t] = (lat, lon, "wikidata-p625")
                    wd_hits += 1
                else:
                    still_no_coords.append((grp, t, qid))
            no_coords = still_no_coords
            print(f"  Wikidata P625 resolved: {wd_hits} (remaining no-coords: {len(no_coords)})", flush=True)

    wiki_hits = sum(1 for _, _, src in found.values() if src == "wikipedia")
    print(
        f"\nSUMMARY: queried={done} found={len(found)} (wikipedia={wiki_hits}, wikidata={wd_hits}) "
        f"no-coords={len(no_coords)} disambig={len(disambig)} non-earth={len(non_earth)} "
        f"no-article={len(missing)} request-failures={len(failed)}",
        flush=True,
    )
    for g, t in missing[:15]:
        print(f"  MISSING [{g}] {t}")
    for g, t in disambig[:15]:
        print(f"  DISAMBIG [{g}] {t}")
    for g, t, gl in non_earth[:10]:
        print(f"  NON-EARTH [{g}] {t} ({gl})")
    for g, t, _ in no_coords[:15]:
        print(f"  NO-COORDS [{g}] {t}")

    if args.report:
        os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as rf:
            json.dump({
                "stamp": stamp,
                "queried": done,
                "found_count": len(found),
                "found_wikipedia": wiki_hits,
                "found_wikidata": wd_hits,
                "no_coords": [[g, t, q] for g, t, q in no_coords],
                "disambig": [[g, t] for g, t in disambig],
                "non_earth": [[g, t, gl] for g, t, gl in non_earth],
                "missing_article": [[g, t] for g, t in missing],
                "failed": failed,
            }, rf, indent=2)
        print(f"report:   {args.report}", flush=True)

    if not args.apply:
        print("\nDRY RUN - nothing written. Re-run with --apply.")
        return

    os.makedirs(REV_DIR, exist_ok=True)
    backup = os.path.join(REV_DIR, f"geo-coords-originals-{stamp}.tar.gz")
    manifest = os.path.join(REV_DIR, f"geo-coords-manifest-{stamp}.jsonl")
    applied, errs = [], []
    with tarfile.open(backup, "w:gz") as tar, open(manifest, "w", encoding="utf-8") as mf:
        for title, (lat, lon, src) in sorted(found.items()):
            path = os.path.join(ROOT, title + ".md")
            try:
                raw = open(path, "rb").read()
                new = patch_note(raw, lat, lon)
                info = tarfile.TarInfo(name=title + ".md")
                info.size = len(raw)
                info.mtime = 0
                tar.addfile(info, io.BytesIO(raw))
                open(path, "wb").write(new)
                mf.write(json.dumps({
                    "title": title,
                    "lat": lat,
                    "lon": lon,
                    "source": src,
                    "sha256_before": hashlib.sha256(raw).hexdigest(),
                    "sha256_after": hashlib.sha256(new).hexdigest(),
                }) + "\n")
                applied.append(title)
            except Exception as e:
                errs.append((title, str(e)))
    print(f"\nAPPLIED {len(applied)} notes ({len(errs)} errors)", flush=True)
    for t, e in errs[:10]:
        print(f"  ERR {t}: {e}")
    print(f"backup:   {backup}\nmanifest: {manifest}", flush=True)


if __name__ == "__main__":
    main()
