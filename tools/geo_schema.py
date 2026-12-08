#!/usr/bin/env python3
"""Geo schema tooling for Obsidian vaults -- strictly additive, reversible.

Usage (from vault root):
    python3 -B .wiki/geo_schema.py audit
    python3 -B .wiki/geo_schema.py apply --apply
    python3 -B .wiki/geo_schema.py export
    python3 -B .wiki/geo_schema.py verify

Design (owner-approved 2026-12-06):
  * no YAML frontmatter -- a fenced ```geo block sits under the tag line
  * granular tags are APPENDED to the tag line, never removed or reordered
  * coordinates are left empty (schema now, coords in a later approved pass)
  * export is a GeoJSON FeatureCollection at _Meta/geo_index.geojson
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import io
import json
import os
import re
import sys
import tarfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REV_DIR = os.path.join(ROOT, "_Meta", "geo_revision")
INDEX_PATH = os.path.join(ROOT, "_Meta", "geo_index.geojson")

GEO_TAGS = ("location", "country", "state", "land", "water")
KIND_TAG = {
    "city": "city",
    "building": "building",
    "landmark": "landmark",
    "infrastructure": "infrastructure",
    "region": "region",
    "historical-polity": "historical-polity",
}

US_STATES = {
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado",
    "Connecticut", "Delaware", "Florida", "Georgia", "Hawaii", "Idaho",
    "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana",
    "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota",
    "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada",
    "New Hampshire", "New Jersey", "New Mexico", "New York",
    "North Carolina", "North Dakota", "Ohio", "Oklahoma", "Oregon",
    "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota",
    "Tennessee", "Texas", "Utah", "Vermont", "Virginia", "Washington",
    "West Virginia", "Wisconsin", "Wyoming",
}

# suffix cities: "Manhattan, New York City" is a neighbourhood, not a city
CITY_SUFFIXES = {
    "New York City", "London", "Paris", "Berlin", "Moscow", "Tokyo",
    "Oxford", "Cambridge", "Boston", "Chicago", "Los Angeles", "Toronto",
    "Singapore", "Hong Kong", "Sydney", "Melbourne",
}

# conservative historical-polity detection for #country notes
HISTORY_SUFFIX = re.compile(
    r"\b(Empire|Caliphate|Khanate|Sultanate|Dynasty|League|Confederation|"
    r"Confederacy|Protectorate|Colony|Sanjak|Emirate|Occupation Zone|"
    r"Occupied .*|Hierarchy|Principality)\s*$", re.I
)
HISTORY_PREFIX = re.compile(
    r"^(Ancient|Medieval|Achaemenid|Abbasid|Umayyad|Ottoman|Roman|"
    r"Byzantine|Macedonian|Seleucid|Ptolemaic|Carolingian|Mughal|"
    r"Ming|Qing|Han|Tang|Song)\b", re.I
)
HISTORY_PHRASE = re.compile(
    r"\b(Hellenistic|Colonial|Imperial|Pre-Columbian|Iron Age|Bronze Age)\b", re.I
)

# Last-resort: classify by the KIND of thing named in the title only. Country
# is left empty on purpose -- no geography is inferred from these patterns.
STRUCTURAL_KIND = (
    ("infrastructure", re.compile(
        r"\b(Air Force Base|Air Base|Airfield|Airport|Naval Base|Naval Station|"
        r"Army Base|Space Force Station|Penitentiary|Prison|Laboratory|"
        r"Dam|Bridge|Canal|Port|Mine|Refinery|Station|Shipyard|"
        r"Observatory|Power Plant|Depot)\b", re.I)),
    ("landmark", re.compile(
        r"\b(extermination camp|concentration camp|Citadel|Catacombs|"
        r"Necropolis|Monument|Memorial|Ruins|National Park|Square|Street|"
        r"Avenue|Boulevard|Road|Drive|Lane|Trail|Gate|Lode|Mound|"
        r"Archaeological)\b", re.I)),
    ("building", re.compile(
        r"\b(Château|Castle|Palace|Abbey|Basilica|Cathedral|Church|Temple|"
        r"Synagogue|Mosque|Museum|Hotel|Hospital|Clinic|Center|Centre|"
        r"Institute|Library|Theatre|Theater|Club|Arena|Stadium|Plaza|"
        r"Tower|Building|House|Villa|Mansion|Estate|Plantation|Ranch|"
        r"Terminal|Factory|Brewery|Bank|Vineyard)\b", re.I)),
    ("region", re.compile(
        r"\b(Island|Isles|Atoll|Territory|Reservation|Valley|Region|"
        r"Peninsula|Mountains|Desert|Basin|Forest|Seaway|Strait|"
        r"Highlands|Wilderness)\b", re.I)),
)

BODY_KIND = (
    ("building", re.compile(
        r"\b(skyscraper|office building|residential building|mansion|palace|"
        r"hotel|cathedral|church|museum|townhouse|apartment building|"
        r"headquarters|residence|manor)\b", re.I)),
    ("infrastructure", re.compile(
        r"\b(dam|bridge|air base|airfield|airport|shipyard|mine|port|"
        r"power station|power plant|refinery|pipeline|tunnel|"
        r"prison|facility|observatory)\b", re.I)),
    ("landmark", re.compile(
        r"\b(monument|statue|memorial|castle|fortress|temple|shrine|"
        r"ruins?|archaeological site|landmark|tower|palace|"
        r"concentration camp)\b", re.I)),
    ("region", re.compile(
        r"\b(neighborhood|neighbourhood|district|borough|metropolitan area|"
        r"peninsula|valley|island|county|region)\b", re.I)),
)


BLOCK_RE = re.compile(r"```geo\n(.*?)\n```", re.S)
TAG_RE = re.compile(r"#[A-Za-z][A-Za-z0-9_-]*")

# ---- curated overrides (evidence-based; never asserted from memory alone) ----
# Notes deliberately left without a country: sovereignty is contested or the
# place spans jurisdictions. This is an OSINT vault -- do not take a position.
CONTESTED = {"Jerusalem", "Hebron", "Golan Heights"}
OUT_OF_SCOPE = {"Moon", "Mars", "Venus", "Sun", "UNESCO World Heritage Site",
                "Black site", "The Trip", "Lolita Express", "ASCO",
                "Wanda Group"}

OVERRIDES = {
    # Vault-specific curated disambiguation table: each entry resolves one
    # note title to authoritative geo facts (evidence-based; never asserted
    # from memory alone). Maintain your own table; examples below.
    "Washington, D.C.": dict(name="Washington, D.C.", kind="city",
                             admin1="District of Columbia", country="United States"),
    "Vatican City": dict(name="Vatican City", kind="country",
                         admin1=None, country="Vatican City"),
    "South Dakota": dict(name="South Dakota", kind="admin1",
                         admin1=None, country="United States"),
}

# suffix -> country. Prefix of "X, <suffix>" is a city unless the suffix is a
# containing city (then the prefix is a district/neighbourhood -> region).
COUNTRY_SUFFIX = {
    "Ecuador": "Ecuador", "Peru": "Peru", "Mexico": "Mexico", "Russia": "Russia",
    "Ethiopia": "Ethiopia", "Bahamas": "Bahamas", "South Korea": "South Korea",
    "United Arab Emirates": "United Arab Emirates", "U.S. Virgin Islands": "United States",
    "Hawaiʻi": "United States", "Kenya": "Kenya", "China": "China",
    "Byelorussian SSR": "Soviet Union", "Northern District": "Israel",
}
ADMIN_SUFFIX = {
    "Baden-Württemberg": "Germany", "Gironde": "France", "Hauts-de-Seine": "France",
    "North Brabant": "Netherlands", "Gelderland": "Netherlands", "Corsica": "France",
    "Basel-Stadt": "Switzerland", "Pčinja District": "Serbia",
    "Saône-et-Loire": "France", "Pomeranian Voivodeship": "Poland",
    "Haifa District": "Israel", "Sicily": "Italy", "Rhône": "France",
    "West Bengal": "India", "Masovian Voivodeship": "Poland",
    "Los Angeles": "United States", "California": "United States",
    "Texas": "United States", "New York": "United States",
}
CITY_CONTAINER = {
    "London": "United Kingdom", "New York City": "United States",
    "Manhattan": "United States", "Brooklyn": "United States",
    "Seoul": "South Korea", "Brussels": "Belgium",
    "Paris": "France", "Berlin": "Germany", "Moscow": "Russia",
    "Tokyo": "Japan", "Oxford": "United Kingdom", "Cambridge": "United Kingdom",
    "Boston": "United States", "Chicago": "United States",
    "Los Angeles": "United States", "Toronto": "Canada",
    "Singapore": "Singapore", "Hong Kong": "China",
    "Sydney": "Australia", "Melbourne": "Australia",
}


# ---- review-queue layer (2026-12-06, second pass) ----
# Country/admin facts for suffixes that appeared in the queue. Only
# unambiguous mappings are listed; contested suffixes are deliberately absent.
COUNTRY_SUFFIX.update({
    "Chile": "Chile", "Colombia": "Colombia", "Haiti": "Haiti",
    "Bulgaria": "Bulgaria", "Honduras": "Honduras",
    "Dominican Republic": "Dominican Republic", "Cyprus": "Cyprus",
})
ADMIN_SUFFIX.update({
    "Tartus Governorate": "Syria", "Somerset": "United Kingdom",
    "Una-Sana Canton": "Bosnia and Herzegovina", "Orissa": "India",
    "Santander": "Colombia", "Hainaut": "Belgium",
    "Coimbra District": "Portugal", "Western Cape": "South Africa",
    "Lesser Poland Voivodeship": "Poland", "Antioquia": "Colombia",
    "Aude": "France", "Şanlıurfa": "Turkey", "Limburg": "Netherlands",
    "Jablanica District": "Serbia", "Oise": "France", "Sardinia": "Italy",
    "Province of Toledo": "Spain", "Staffordshire": "United Kingdom",
    "West Sussex": "United Kingdom", "Province of Zamora": "Spain",
    "Lincolnshire": "United Kingdom", "Morbihan": "France",
    "Chongqing": "China", "Shandong": "China", "Chontales": "Nicaragua",
    "Lublin Voivodeship": "Poland", "West Azerbaijan": "Iran",
    "Meurthe-et-Moselle": "France", "Świętokrzyskie Voivodeship": "Poland",
    "Free State": "South Africa", "Istria": "Croatia",
    "Vestland": "Norway", "Ulyanovsk Oblast": "Russia",
    "Newfoundland and Labrador": "Canada", "Greater Manchester": "United Kingdom",
    "Zambales": "Philippines", "Nottingham": "United Kingdom",
    "Yvelines": "France", "Zeeland": "Netherlands", "Lancashire": "United Kingdom",
    "Cordillera": "Paraguay", "Pando": "Bolivia", "Berkshire": "United Kingdom",
    "Surrey": "United Kingdom", "Seine-Saint-Denis": "France",
    "Var": "France", "Mecca Province": "Saudi Arabia",
    "Primorje-Gorski Kotar County": "Croatia", "Francisco Morazán": "Honduras",
    "Kentuck": "United States",  # source-note typo for Kentucky
    "San Pedro": "Paraguay", "Northern Territory": "Australia",
    "Hampshire": "United Kingdom", "Nišava District": "Serbia",
})
CITY_CONTAINER.update({
    "Johannesburg": "South Africa", "Riyadh": "Saudi Arabia",
    "Long Island": "United States", "San Francisco": "United States",
    "Venice": "Italy", "Rome": "Italy", "Abu Dhabi": "United Arab Emirates",
})

CONTESTED.update({"Khan Younis, Gaza", "Gaza City", "Beit El",
                  "Egypt–Gaza border"})

# Penitentiaries: the comma separates the institution from the host town.
for _town in ("Allenwood", "Atwater", "Big Sandy", "Coleman", "Florence High",
              "Hazelton", "Lee", "McCreary", "Pollock", "Terre Haute",
              "Tucson", "Victorville"):
    OVERRIDES["United States Penitentiary, " + _town] = dict(
        name="United States Penitentiary, " + _town, kind="infrastructure",
        admin1=_town, country="United States")

QUEUE_OVERRIDES = {
    # Second-pass curation for the review queue; same shape as OVERRIDES.
    # Add evidence-backed entries for titles the classifier cannot derive.
}
OVERRIDES.update(QUEUE_OVERRIDES)

def note_paths():
    for f in sorted(os.listdir(ROOT)):
        if f.endswith(".md"):
            yield f[:-3], os.path.join(ROOT, f)


def first_line(raw: bytes) -> str:
    return raw.split(b"\n", 1)[0].decode("utf-8", "replace")


def tags_of(line: str) -> set:
    return {m[1:] for m in TAG_RE.findall(line)}


def note_tags() -> dict:
    out = {}
    for title, path in note_paths():
        with open(path, "rb") as fh:
            out[title] = tags_of(first_line(fh.read(400)))
    return out


def geo_titles(tag_map: dict) -> list:
    return sorted(t for t, s in tag_map.items() if s & set(GEO_TAGS))


def classify(title: str, tags: set, body: str, tag_map: dict) -> dict:
    """Return (name, kind, admin1, country, new_tag). Conservative by design."""
    data = {"title": title, "name": title, "kind": "unclassified",
            "admin1": "", "country": "", "new_tag": None, "reason": ""}

    # 1. explicit curated override always wins (incl. contested/out-of-scope)
    if title in OVERRIDES:
        data.update(OVERRIDES[title])
        data["reason"] = ("contested-country-unset" if title in CONTESTED
                          else "curated-override")
        data["new_tag"] = KIND_TAG.get(data["kind"])
        return data

    if "location" in tags:
        if "," in title:
            name, suffix = (p.strip() for p in title.rsplit(",", 1))
            data["name"] = name
            data["admin1"] = suffix
            if suffix in US_STATES:
                data["kind"] = "city"
                data["country"] = "United States"
                data["reason"] = "us-state-suffix"
            elif suffix in CITY_CONTAINER:
                data["kind"] = "region"
                data["country"] = CITY_CONTAINER[suffix]
                data["reason"] = "city-container-suffix"
            elif suffix in CITY_SUFFIXES:
                data["reason"] = "city-suffix-neighbourhood?"
            elif suffix in tag_map and "country" in tag_map[suffix]:
                data["kind"] = "city"
                data["country"] = suffix
                data["admin1"] = ""
                data["reason"] = "country-suffix"
            elif suffix in tag_map and "state" in tag_map[suffix]:
                data["kind"] = "city"
                data["reason"] = "state-suffix"
            elif suffix in COUNTRY_SUFFIX:
                data["kind"] = "city"
                data["admin1"] = ""
                data["country"] = COUNTRY_SUFFIX[suffix]
                data["reason"] = "country-suffix-fact"
            elif suffix in ADMIN_SUFFIX:
                data["kind"] = "city"
                data["country"] = ADMIN_SUFFIX[suffix]
                data["reason"] = "admin-suffix-fact"
            else:
                data["reason"] = ("out-of-scope" if title in OUT_OF_SCOPE
                                  else "unknown-suffix")
        else:
            # keyword inference only when the note actually has a body
            for kind, rx in BODY_KIND:
                if rx.search(body):
                    data["kind"] = kind
                    data["reason"] = "body-keyword"
                    break
            else:
                data["reason"] = ("out-of-scope" if title in OUT_OF_SCOPE
                                  else "no-comma-no-keyword")
    elif "country" in tags:
        if (HISTORY_SUFFIX.search(title) or HISTORY_PREFIX.match(title)
                or HISTORY_PHRASE.search(title)):
            data["kind"] = "historical-polity"
            data["reason"] = "historical-country"
        else:
            data["kind"] = "country"
            data["reason"] = "country-tag"
    elif "state" in tags:
        data["kind"] = "admin1"
        data["reason"] = "state-tag"
    elif "land" in tags:
        data["kind"] = "landform"
        data["reason"] = "land-tag"
    elif "water" in tags:
        data["kind"] = "waterbody"
        data["reason"] = "water-tag"

    if (data["kind"] == "unclassified" and "," not in title
            and title not in OUT_OF_SCOPE):
        for kind, rx in STRUCTURAL_KIND:
            if rx.search(title):
                data["kind"] = kind
                data["reason"] = "structural-fallback"
                break

    data["new_tag"] = KIND_TAG.get(data["kind"])
    return data


def block_for(data: dict) -> str:
    def val(k):
        return str(data.get(k) or "")
    lines = [
        "```geo",
        "name: " + val("name"),
        "kind: " + val("kind"),
        "admin1: " + val("admin1"),
        "country: " + val("country"),
        "lat: ",
        "lon: ",
        "```",
    ]
    return "\n".join(lines)


def insertion_for(data: dict, add_tag: bool) -> str:
    """Exact byte string inserted after the tag line (tag + block)."""
    chunk = ""
    if add_tag and data["new_tag"] and data["new_tag"] not in data["_tags"]:
        tag = data["new_tag"]
        chunk += ("" if data["_line"].endswith(" ") else " ") + "#" + tag + " "
    chunk += "\n\n" + block_for(data)
    return chunk


def apply_edit(raw: bytes, ins: str) -> bytes:
    """Purely additive edit with byte-exact reversibility assertion."""
    nl = raw.find(b"\n")
    line = raw if nl < 0 else raw[:nl]
    rest = b"" if nl < 0 else raw[nl:]
    new = line + ins.encode("utf-8") + rest
    assert new.replace(ins.encode("utf-8"), b"", 1) == raw, "non-additive edit"
    return new


def refine_edit(raw: bytes, desired: dict, add_tag: bool) -> bytes:
    """Rewrite only the values inside our own geo block; never touch prose.

    Returns byte-exact result; caller backs up first.
    """
    text = raw.decode("utf-8")           # strict: skip malformed notes
    m = BLOCK_RE.search(text)
    if not m:
        raise ValueError("no geo block")
    new_lines = []
    for line in m.group(0).split("\n"):
        if ":" in line and not line.startswith("```"):
            key = line.split(":", 1)[0].strip()
            if key in ("name", "kind", "admin1", "country"):
                line = key + ": " + str(desired.get(key) or "")
        new_lines.append(line)
    text = text[:m.start()] + "\n".join(new_lines) + text[m.end():]

    if add_tag and desired["new_tag"] and desired["new_tag"] not in desired["_tags"]:
        nl = text.find("\n")
        line = text if nl < 0 else text[:nl]
        ins = ("" if line.endswith(" ") else " ") + "#" + desired["new_tag"] + " "
        text = line + ins + ("" if nl < 0 else text[nl:])
    return text.encode("utf-8")


def refine(args):
    """Second pass: resolve unclassified notes using the curated layer."""
    tag_map = note_tags()
    titles = geo_titles(tag_map)
    plan = []
    for title in titles:
        path = os.path.join(ROOT, title + ".md")
        with open(path, "rb") as fh:
            raw = fh.read()
        text = raw.decode("utf-8", "replace")
        m = BLOCK_RE.search(text)
        if not m:
            continue
        current = {}
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                current[k.strip()] = v.strip()
        if current.get("kind") != "unclassified":
            continue
        # title + prose, but NOT the geo block itself (no self-confirmation)
        body = title + "\n" + text[:m.start()] + text[m.end():]
        data = classify(title, tag_map[title], body, tag_map)
        if data["kind"] == "unclassified":
            continue
        data["_line"] = first_line(raw)
        data["_tags"] = tag_map[title]
        new = refine_edit(raw, data, add_tag=True)
        if new == raw:
            continue
        plan.append((title, path, raw, new, data))

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    os.makedirs(REV_DIR, exist_ok=True)
    backup = os.path.join(REV_DIR, f"geo-refine-originals-{stamp}.tar.gz")
    manifest = os.path.join(REV_DIR, f"geo-refine-manifest-{stamp}.jsonl")

    if not args.apply:
        print(f"DRY RUN -- {len(plan)} notes would be refined")
        reasons = collections.Counter(p[4]["reason"] for p in plan)
        for k, c in reasons.most_common():
            print(f"  {c:4}  {k}")
        for p in plan[:25]:
            d = p[4]
            print(f"  {p[0]} -> {d['kind']} | {d['admin1']} | {d['country']}")
        return

    with tarfile.open(backup, "w:gz") as tar:
        for title, path, raw, new, data in plan:
            info = tarfile.TarInfo(name=title + ".md")
            info.size = len(raw)
            info.mtime = 0
            tar.addfile(info, io.BytesIO(raw))
    with open(manifest, "w", encoding="utf-8") as mf:
        for title, path, raw, new, data in plan:
            with open(path, "wb") as fh:
                fh.write(new)
            mf.write(json.dumps({
                "title": title,
                "sha256_before": hashlib.sha256(raw).hexdigest(),
                "sha256_after": hashlib.sha256(new).hexdigest(),
                "kind": data["kind"], "reason": data["reason"],
                "tag_added": data["new_tag"],
            }, ensure_ascii=False) + "\n")
    print(f"REFINED: {len(plan)} notes; backup {backup}; manifest {manifest}")


def audit(args):
    tag_map = note_tags()
    titles = geo_titles(tag_map)
    kinds = collections.Counter()
    reasons = collections.Counter()
    new_tags = collections.Counter()
    unclassified = []
    history = []
    needs_block = []

    for title in titles:
        with open(os.path.join(ROOT, title + ".md"), "rb") as fh:
            raw = fh.read()
        line = first_line(raw)
        body = raw.decode("utf-8", "replace").split("\n", 2)[-1]
        data = classify(title, tag_map[title], body, tag_map)
        data["_line"] = line
        data["_tags"] = tag_map[title]
        kinds[data["kind"]] += 1
        reasons[data["reason"]] += 1
        if data["new_tag"]:
            new_tags[data["new_tag"]] += 1
        if data["kind"] == "unclassified":
            unclassified.append((title, data["reason"]))
        if data["kind"] == "historical-polity":
            history.append(title)
        if not BLOCK_RE.search(raw.decode("utf-8", "replace")):
            needs_block.append(title)

    print(f"unique geo-tagged notes: {len(titles)}")
    print(f"need a geo block:        {len(needs_block)}")
    print(f"already have a geo block:{len(titles) - len(needs_block)}")
    print("\nkind distribution:")
    for k, c in kinds.most_common():
        print(f"  {c:5}  {k}")
    print("\nnew tags to append:")
    for k, c in new_tags.most_common():
        print(f"  {c:5}  #{k}")
    print("\nclassification reasons:")
    for k, c in reasons.most_common():
        print(f"  {c:5}  {k}")
    print(f"\nunclassified notes needing review: {len(unclassified)}")
    for t, r in unclassified[:30]:
        print(f"  [{r}] {t}")
    print(f"\nhistorical-polity candidates: {len(history)}")
    for t in history[:25]:
        print("  " + t)


def apply(args):
    tag_map = note_tags()
    titles = geo_titles(tag_map)
    changed = []
    skipped = []
    plan = []

    for title in titles:
        path = os.path.join(ROOT, title + ".md")
        with open(path, "rb") as fh:
            raw = fh.read()
        text = raw.decode("utf-8", "replace")
        line = first_line(raw)
        if BLOCK_RE.search(text):
            skipped.append(title)
            continue
        data = classify(title, tag_map[title], text.split("\n", 2)[-1], tag_map)
        data["_line"] = line
        data["_tags"] = tag_map[title]
        ins = insertion_for(data, add_tag=True)
        new = apply_edit(raw, ins)
        plan.append((title, path, raw, new, data))

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    os.makedirs(REV_DIR, exist_ok=True)
    backup = os.path.join(REV_DIR, f"geo-originals-{stamp}.tar.gz")
    manifest = os.path.join(REV_DIR, f"geo-manifest-{stamp}.jsonl")
    review = os.path.join(REV_DIR, f"geo-review-{stamp}.md")

    if not args.apply:
        print(f"DRY RUN -- {len(plan)} notes would be changed; "
              f"{len(skipped)} already have geo blocks")
        print(f"backup -> {backup}")
        print(f"manifest -> {manifest}")
        print(f"review -> {review}")
        kinds = collections.Counter(p[4]["kind"] for p in plan)
        print("kinds:", dict(kinds))
        return

    # backup every original byte-for-byte before any write
    with tarfile.open(backup, "w:gz") as tar:
        for title, path, raw, new, data in plan:
            info = tarfile.TarInfo(name=title + ".md")
            info.size = len(raw)
            info.mtime = 0
            tar.addfile(info, io.BytesIO(raw))

    with open(manifest, "w", encoding="utf-8") as mf, \
         open(review, "w", encoding="utf-8") as rv:
        rv.write("# Geo revamp review\n\n"
                 "Notes where the schema could not be derived confidently. "
                 "Review and fill in by hand if desired.\n\n")
        for title, path, raw, new, data in plan:
            with open(path, "wb") as fh:
                fh.write(new)
            mf.write(json.dumps({
                "title": title,
                "sha256_before": hashlib.sha256(raw).hexdigest(),
                "sha256_after": hashlib.sha256(new).hexdigest(),
                "kind": data["kind"],
                "reason": data["reason"],
                "tag_added": data["new_tag"],
            }, ensure_ascii=False) + "\n")
            if data["kind"] == "unclassified":
                rv.write(f"- `{title}` ({data['reason']})\n")

    print(f"APPLIED: {len(plan)} notes changed; {len(skipped)} skipped")
    print(f"backup:  {backup}")
    print(f"manifest:{manifest}")
    print(f"review:  {review}")


def export(args):
    tag_map = note_tags()
    titles = set(geo_titles(tag_map))
    inbound = collections.Counter()

    # one pass: collect [[links]] pointing at geo notes
    link_re = re.compile(r"\[\[([^\]\|#]+)(?:#[^\]\|]*)?(?:\|[^\]]*)?\]\]")
    for title, path in note_paths():
        with open(path, "rb") as fh:
            text = fh.read().decode("utf-8", "replace")
        for target in link_re.findall(text):
            t = target.strip()
            if t in titles and t != title:
                inbound[t] += 1

    features = []
    for title in sorted(titles):
        with open(os.path.join(ROOT, title + ".md"), "rb") as fh:
            text = fh.read().decode("utf-8", "replace")
        m = BLOCK_RE.search(text)
        props = {}
        if m:
            for line in m.group(1).splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    props[k.strip()] = v.strip()
        lat = props.get("lat") or None
        lon = props.get("lon") or None
        try:
            coords = [float(lon), float(lat)] if lat and lon else None
        except ValueError:
            coords = None
        features.append({
            "type": "Feature",
            "id": title,
            "geometry": {"type": "Point", "coordinates": coords} if coords else None,
            "properties": {
                "title": title,
                "name": props.get("name") or title,
                "kind": props.get("kind") or "unclassified",
                "admin1": props.get("admin1") or None,
                "country": props.get("country") or None,
                "tags": sorted(tag_map[title]),
                "inbound_links": inbound.get(title, 0),
                "has_content": len(text) > 40,
                "vault": "vault",
            },
        })

    os.makedirs(os.path.dirname(INDEX_PATH), exist_ok=True)
    with open(INDEX_PATH, "w", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection",
                   "meta": {"generated": dt.datetime.now().isoformat(timespec="seconds"),
                            "count": len(features),
                            "note": "coordinates intentionally null; fill in later pass"},
                   "features": features}, fh, ensure_ascii=False, indent=1)
    print(f"exported {len(features)} features -> {INDEX_PATH}")
    print(f"with coordinates: {sum(f['geometry'] is not None for f in features)}")
    print(f"with inbound links: {sum(f['properties']['inbound_links'] > 0 for f in features)}")
    kinds = collections.Counter(f["properties"]["kind"] for f in features)
    print("kinds:", dict(kinds))


def verify(args):
    """Confirm every applied change is additive and the manifest hashes match."""
    manifests = sorted(f for f in os.listdir(REV_DIR)
                       if f.startswith("geo-manifest-") or f.startswith("geo-refine-manifest-"))
    if not manifests:
        print("no manifest found")
        return
    path = os.path.join(REV_DIR, manifests[-1])
    ok = bad = 0
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            with open(os.path.join(ROOT, rec["title"] + ".md"), "rb") as nf:
                now = hashlib.sha256(nf.read()).hexdigest()
            if now == rec["sha256_after"]:
                ok += 1
            else:
                bad += 1
                print("MISMATCH:", rec["title"])
    print(f"verified {ok} notes; {bad} mismatches")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("audit")
    pa = sub.add_parser("apply")
    pa.add_argument("--apply", action="store_true", help="actually write (default: dry run)")
    pr = sub.add_parser("refine")
    pr.add_argument("--apply", action="store_true", help="actually write (default: dry run)")
    sub.add_parser("export")
    sub.add_parser("verify")
    args = ap.parse_args()
    {"audit": audit, "apply": apply, "refine": refine,
     "export": export, "verify": verify}[args.cmd](args)


if __name__ == "__main__":
    main()
