# Conventions

Rules that keep a large Obsidian research vault coherent. Written for both
human editors and AI assistants working in the vault.

## Page style

- **No YAML frontmatter.** The first line of every note is an inline tag line
  (`#finance #politics `) or, if no tag fits, plain prose. A markdown heading
  on line 1 is an error.
- **Titles:** Title Case filenames with spaces (`Example Person.md`), never
  slugs or kebab-case.
- **One note per entity/topic.** Before creating a note, check whether one
  already exists (including case- and accent-insensitively). Prefer editing
  the existing note over creating a near-duplicate.
- **Links:** root notes link as `[[Name]]`; category pages link as
  `[[References/…]]`, `[[Concepts/…]]`; archived raw files as
  `[[_Raw/_archived/<file>]]`.
- **Attribution in prose:** express uncertainty with wording
  (`reportedly`, `according to …`), never with bracketed annotations.

## Tags

- Tags are defined by notes in `Categories/` named `<tag> (category).md`.
- Use existing tags only; never invent a tag mid-edit. If nothing fits,
  leave the note untagged and batch the question for later.
- Appending tags to an existing tag line is allowed; removing or reordering
  existing tags is not.

## Citations

- Every factual claim in root notes, `Concepts/`, `Synthesis/`, and `Skills/`
  carries a `[^n]` footnote immediately after the punctuation.
- Footnote definitions live at the end of the note and resolve to a
  `References/` page:
  `[^1]: [[References/Example Source|Publisher, "Example Source" (2026-01-01)]]`
- Cite `References/` pages, never raw files. Reuse footnote numbers per
  source; stack `[^1][^2]` for multi-source claims. Never renumber or edit
  existing footnotes.
- `References/` pages need no footnotes; each ends with a source line:
  `Source: [[_Raw/_archived/<file>|PDF snapshot]] (captured YYYY-MM-DD)`
  plus the original URL when known.

## Evidence discipline

- **Verify quotes against the primary source** (the document text layer or
  page image), never against OCR/index text — garbled tokens are OCR
  artifacts, not evidence.
- **Corroborate, and record absence.** State what a source *does and does
  not* show. Prefer `consistent with` / `shows … but not …` over `proves`.
  Record negative searches ("X not found in corpus") alongside positives.
- **Graded claims.** Each assertion carries a grade (e.g. A/B/C/U/P) tied to
  an explicit source class. A grade is never upgraded without new
  source-class evidence.
- **Privacy floor.** Never write addresses, phone numbers, medical detail,
  or identifiers of minors into notes. Quote the minimum needed and link the
  document instead.

## Additive-only editing (the guest rule)

- **Add, never take away.** Automation (and guests) never delete, reword,
  reorder, reformat, or retag existing text.
- On contradictions: keep the existing text and append the new claim with
  attribution (`Example Publisher reported …`), then flag the conflict in
  the change report.
- Undo an edit by removing only the text that edit added, one piece at a
  time — never with a wholesale revert.

## Git discipline

- The working tree may routinely carry significant uncommitted work. Never
  run `git checkout --`, `git restore`, `git reset`, `git stash`, `git
  clean`, or `git push` without first confirming the pre-edit state and
  getting explicit approval.
- Commit only when asked; otherwise recommend a commit in the change report.

## Change reports

Any batch of edits ends with a report:

- **Created:** new pages
- **Merged:** each updated note + one line on what was added
- **Flagged:** contradictions, examined-but-skipped negative results,
  untagged pages
- **Git:** dirty-file count before → after + commit recommendation