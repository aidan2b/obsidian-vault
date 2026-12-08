# Tooling

Stdlib-only Python maintenance suite for the vault skeleton. Python 3.10+
(`tomllib` used where available, with a built-in fallback parser). No pip
packages, no network required for the core pipeline.

## Install

Copy everything in this directory into the vault's `.wiki/` directory
(`tools/*` → `<vault>/.wiki/`), preserving the `atlas/` subdirectory:

```sh
mkdir -p /path/to/my-vault/.wiki
cp tools/*.py tools/atlas /path/to/my-vault/.wiki/
```

All scripts resolve the vault root as their own parent directory, so run
them from the vault root with `-B` (no bytecode left behind):

```sh
python3 -B .wiki/ingest.py --help
python3 -B -m unittest discover -s .wiki -p "test_*.py" -v
```

## Scripts

| Script | Purpose |
|---|---|
| `ingest.py` | source ingestion: pre-flight, `References/` pages (with staging), cited root notes (add-only merges), Wikipedia fast path, finish/archive/manifest/log, validation |
| `classify_lint.py` | triages broken-link lint output into real breaks vs. known noise (root-note links) |
| `geo_schema.py` | the optional geo layer: audit / refine / export (see `../GEO-SCHEMA.md`) |
| `geo_coords.py` | fills lat/lon from Wikipedia/Wikidata (network; batched, throttled) |
| `geo_backfill.py` | safe country/admin1 backfill from cached boundary polygons (dry-run by default) |
| `geo_refresh.py` | one-click geo pipeline chain; `--check` for non-destructive verification |
| `build_geo_atlas.py` | compiles the offline Location Atlas HTML bundle |

## Configuration (environment)

| Variable | Meaning |
|---|---|
| `WIKI2MD_DIR` | path to a [wiki2md](https://github.com/aidan2b/wiki2md) checkout; required only for `ingest.py wiki` |
| `INGEST_CACHE_DIR` | temp dir for extracted text (default `/tmp/vault-ingest`); extraction never writes into the vault |

## Optional dependency: obsidian-wiki

`ingest.py` can call the third-party `obsidian-wiki` CLI (a pinned
Obsidian vault CLI; install your own) when it is on `PATH` (lint JSON, memory index/hot refresh, cache updates). Every
call site degrades gracefully with a warning when the CLI is absent — the
core ingest/finish/validate pipeline does not need it.

## Tests

```sh
python3 -B -m unittest discover -s .wiki -p "test_*.py" -v
```

Three tiers:

1. **Unit tests** — always run (parsers, link scanning, aliasing, citation
   mechanics, geo classification on synthetic notes).
2. **Natural-Earth-dependent tests** — skipped unless cached boundary files
   exist in `_Meta/geo/` (see `../GEO-SCHEMA.md`).
3. **Populated-vault integration tests** — skipped unless
   `_Meta/geo_index.geojson` exists (i.e. the geo layer has been exported
   over a real corpus). The atlas JS suites additionally want `node` on
   `PATH`.

A fresh skeleton vault therefore reports a wall of skips by design; that is
the expected state.

## Notes for editors

- `geo_schema.py` ships with a **stubbed** `OVERRIDES` / `QUEUE_OVERRIDES`
  table. The real disambiguation table is vault-specific curation — build
  your own, evidence-backed, one entry per note title.
- The ingest pipeline is deliberately opinionated (add-only merges,
  citation enforcement, no overwrite). Keep it that way; looseness is how
  large vaults rot.