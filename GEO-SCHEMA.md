# Geo schema (optional layer)

A map-portability layer for location-family notes. Entirely optional: notes
without a `geo` block work normally; the tooling simply ignores them.

## The block

Notes tagged with a location-family tag (`#location`, `#country`, `#state`,
`#land`, `#water`, or a granular kind tag) may carry a machine-readable
fenced block immediately after the tag line:

```geo
name: Example Place
kind: city
admin1: Example Region
country: Example Country
lat:
lon:
```

- `kind` is one of: `city`, `building`, `landmark`, `infrastructure`,
  `region`, `country`, `admin1`, `landform`, `waterbody`, `historical-polity`,
  `unclassified`.
- Granular tags (`#city`, `#building`, …) are **appended** to the existing
  tag line; original tags are never removed or reordered.
- `lat`/`lon` may be left empty. Do not hand-fill coordinates from memory —
  `geo_coords.py` sources them from Wikipedia/Wikidata, and empty is an
  honest state.
- **Contested places keep `country:` empty on purpose.** The schema is a
  map layer, not a sovereignty statement; never fill a contested value from
  memory or heuristics.

## Tooling

| Command | What it does |
|---|---|
| `python3 -B .wiki/geo_schema.py audit` | report which geo notes are missing/need refinement |
| `python3 -B .wiki/geo_schema.py refine` | resolve unclassified notes from suffix facts + the curated `OVERRIDES` table (maintain your own; see the stub in `geo_schema.py`) |
| `python3 -B .wiki/geo_coords.py --apply` | fill `lat`/`lon` from the Wikipedia MediaWiki API (batched, network; `--country X` to scope) |
| `python3 -B .wiki/geo_backfill.py` | fill blank `country:`/`admin1:` only where a note unambiguously falls inside a single cached boundary polygon (dry-run by default) |
| `python3 -B .wiki/geo_schema.py export` | write `_Meta/geo_index.geojson` (one point feature per geo note, with tags + inbound-link counts) |
| `python3 -B .wiki/geo_refresh.py --check` | one-click chain of the above, non-destructive verification mode |

## Reversibility pattern

Every schema-mutating pass writes, before touching notes:

- a tarball of every original note, byte-for-byte
  (`_Meta/geo_revision/geo-<pass>-originals-<stamp>.tar.gz`)
- a SHA-256 before/after manifest (`geo-<pass>-manifest-<stamp>.jsonl`)
- a review queue for anything it could not classify confidently
  (`geo-review-current.md`)

Keep this pattern for any bulk edit: original bytes + manifest + review
queue = every pass is auditable and reversible.

## Offline atlas viewer

`build_geo_atlas.py` compiles the geo index into a single self-contained
HTML file (`_Meta/geo/vault-atlas.html`): an offline 3D globe + flat map with
zero external URLs, zero CDN, zero runtime network. It needs cached Natural
Earth boundary files (public domain) in `_Meta/geo/`:

- `world-countries-50m.geojson` (or the 110m `world-countries.geojson`
  fallback) — country polygons
- `world-admin1-50m.geojson` — first-order administrative boundaries

Download from [Natural Earth](https://www.naturalearthdata.com/) and place
them there; then `geo_schema.py export` followed by `build_geo_atlas.py`.