# Obsidian research vault skeleton

A shareable **structure + conventions** starter for a large personal research
vault in Obsidian — no content, no notes of any kind, just the skeleton, the
rules that keep it coherent at scale, and the stdlib-only Python tooling that
maintains it.

The core loop this skeleton supports is simple: **drop source material in
(`_Raw/`), turn it into cited `References/` pages, and weave entity notes
together with `[[wikilinks]]`** — ingestion and linking for your Markdown
documents. The design goal is that tens of thousands of small, interlinked
notes stay navigable for a human *and* safe for an AI assistant to edit
(additive-only, citation-checked, reversible).

Everything else in the repo — the geo/map layer, the atlas viewer — is an
optional add-on built on top of that core.

## Quick start

```sh
git clone <this repo>
cp -r vault/. /path/to/my-vault/          # or open vault/ directly as the vault
cp tools/*.py tools/atlas /path/to/my-vault/.wiki/
```

Open `/path/to/my-vault` in Obsidian. Nothing else is required — every script
is Python 3.10+ standard library only. See [`tools/README.md`](tools/README.md)
for optional integrations and the test suite.

## Layout

```
vault/
├── <Name>.md              # ROOT NOTES: one note per entity/topic, Title Case, flat
├── Categories/            # one note per #tag: "<tag> (category).md"
├── Concepts/              # explainer notes (what something IS)
├── Synthesis/             # cross-cutting analysis built from root notes
├── Skills/                # reusable procedures / how-tos
├── Journal/               # dated log entries (append-only, never edited)
├── Projects/              # active workstreams
├── Programs/              # long-running initiatives
├── References/            # one summary page per source document
├── Wikipedia/             # fetched Wikipedia articles
├── Attachments/
│   ├── Documents/         # PDFs and primary documents
│   └── Images/            # images and pasted screenshots
├── _Raw/                  # inbox for unprocessed sources
│   └── _archived/         # sources consumed by an ingest (kept)
├── _Staging/references/   # staged reference pages, promoted explicitly
├── _Meta/                 # vault-level meta (facts, todos, geo exports)
├── _Archives/             # retired content
└── Templates/             # Obsidian templates (daily note, etc.)
```

Underscore-prefixed dirs are pipeline/tool areas; the rest are knowledge
areas. The `.wiki/` directory (tooling, manifest, logs) is created by the
install step above.

## Conventions (the important ones)

Full rules in [`CONVENTIONS.md`](CONVENTIONS.md); the short version:

- **No YAML frontmatter.** Line 1 of every note is an inline tag line
  (`#finance #politics`), then prose.
- **Flat root notes.** `Example Person.md`, not `entities/example-person.md`.
  Prefer editing an existing note over creating a near-duplicate.
- **`[[wikilinks]]` everywhere** — the link web is the database.
- **Citations.** Factual claims cite `[^n]` footnotes resolving to
  `References/` pages, never to raw files.
- **Additive-only edits.** Existing text is never deleted, reworded, reordered,
  or retagged by automation. On contradictions, keep the existing text and
  append the new attributed claim.
- **Graded claims.** Assertions carry an explicit confidence grade and source
  class; a grade is never upgraded without new evidence.
- **Privacy floor.** Never write addresses, phone numbers, medical detail, or
  identifiers of minors into notes; quote the minimum needed and link the
  document instead.

## Optional layer: geo schema

Location-family notes can carry a machine-readable ` ```geo ` block (name,
kind, admin1, country, lat/lon) that exports to GeoJSON and powers an offline
atlas viewer. Fully optional — see [`GEO-SCHEMA.md`](GEO-SCHEMA.md).

## Tooling

`tools/` contains the stdlib-only maintenance suite: source ingestion with
citation enforcement (`ingest.py`), lint triage (`classify_lint.py`), and the
geo layer (`geo_schema.py`, `geo_coords.py`, `geo_backfill.py`,
`geo_refresh.py`, `build_geo_atlas.py` + `atlas/`). Tests included; see
[`tools/README.md`](tools/README.md).