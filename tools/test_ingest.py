#!/usr/bin/env python3
"""Stdlib unittest suite for .wiki/ingest.py and .wiki/classify_lint.py.

Runs entirely against isolated temporary fixture vaults under /tmp — never
touches a real vault.

Usage:
    python3 -B -m unittest discover -s .wiki -p "test_*.py" -v
  or:
    python3 .wiki/test_ingest.py -v
"""
from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
WIKI_DIR = Path(__file__).resolve().parent
if str(WIKI_DIR) not in sys.path:
    sys.path.insert(0, str(WIKI_DIR))

import classify_lint as cl
import ingest


class VaultTestCase(unittest.TestCase):
    """Base class that creates an isolated temp vault + git repo."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="vault-test-")
        self.root = Path(self._tmp.name)
        self.vault = self.root / "vault"
        self.wiki = self.vault / ".wiki"
        self.cache = self.root / "cache"
        for d in (
            self.wiki,
            self.vault / "_Raw" / "_archived",
            self.vault / "_Staging" / "references",
            self.vault / "References",
            self.vault / "Concepts",
            self.vault / "Categories",
            self.vault / "Journal",
            self.vault / "Projects" / "Operation Example",
            self.vault / "Templates",
            self.vault / "Attachments" / "Images",
            self.cache,
        ):
            d.mkdir(parents=True, exist_ok=True)

        # Standard tags in Categories/
        for tag in ("finance", "politics", "technology", "govt-official", "policy"):
            (self.vault / "Categories" / f"{tag} (category).md").write_text(f"#{tag}\n", encoding="utf-8")

        # Sample root notes
        (self.vault / "The Example Organization.md").write_text("#finance \n\nReal estate group.\n", encoding="utf-8")
        (self.vault / "Globex.md").write_text("#technology \n\nGPU maker.\n", encoding="utf-8")
        (self.vault / "Alex J. Mercer.md").write_text("#govt-official \n\nCommerce official.\n", encoding="utf-8")
        (self.vault / "Initech Inc..md").write_text("#finance \n\nAsset manager.\n", encoding="utf-8")
        (self.vault / "Umbrella L.P..md").write_text("#finance \n\nMedia company.\n", encoding="utf-8")
        (self.vault / "José Ejemplo.md").write_text("#politics \n\nForeign official.\n", encoding="utf-8")
        (self.vault / "Attachments" / "Images" / "photo_1.jpg").write_bytes(b"jpg")
        (self.vault / "Attachments" / "Pasted image 123.png").write_bytes(b"png")

        ingest.configure_paths(self.vault, self.wiki, self.cache)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def init_git(self) -> None:
        subprocess.run(["git", "init", "-q"], cwd=self.vault, check=True)
        subprocess.run(["git", "config", "user.email", "test@local"], cwd=self.vault, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=self.vault, check=True)
        subprocess.run(["git", "add", "."], cwd=self.vault, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=self.vault, check=True)

    def add_ref(self, title: str, src_name: str = "sample.pdf") -> Path:
        p = self.vault / "References" / f"{title}.md"
        p.write_text(
            f"#finance \n\nSummary of {title}.\n\nSource: [[_Raw/_archived/{src_name}|PDF snapshot]] (captured 2026-12-04)\n",
            encoding="utf-8",
        )
        ingest.invalidate_caches()
        return p


class TestScanAndResolution(VaultTestCase):
    def test_scan_multiword_at_start_and_max_length(self) -> None:
        stems = [
            "Beta Person",
            "Alpha Person",
            "Globex",
            "One Two Three Four Five Six Seven Eight",
        ]
        hits_start = ingest.scan("Beta Person met Alpha Person.", stems)
        self.assertIn("Beta Person", hits_start)
        self.assertEqual(hits_start["Beta Person"], [1, 0])
        self.assertEqual(hits_start["Alpha Person"], [1, 16])

        hits_max = ingest.scan("One Two Three Four Five Six Seven Eight appeared.", stems)
        self.assertIn("One Two Three Four Five Six Seven Eight", hits_max)
        self.assertEqual(hits_max["One Two Three Four Five Six Seven Eight"], [1, 0])

    def test_scan_aliases_corporate_middle_initial_and_allcaps(self) -> None:
        stems = ["Alex J. Mercer", "Initech Inc.", "Umbrella L.P.", "Globex", "Time"]
        text = "GLOBEX spoke with Alex Mercer, Initech, and Umbrella about time."
        hits = ingest.scan(text, stems)
        self.assertIn("Globex", hits)
        self.assertIn("Alex J. Mercer", hits)
        self.assertIn("Initech Inc.", hits)
        self.assertIn("Umbrella L.P.", hits)
        self.assertNotIn("Time", hits)  # stopword single-word note ignored

    def test_resolve_page_case_insensitive_manifest_and_nested(self) -> None:
        self.assertEqual(ingest.resolve_page("the example organization").name, "The Example Organization.md")
        self.assertEqual(ingest.resolve_page("../Globex.md").name, "Globex.md")
        nested = self.vault / "Projects" / "Operation Example" / "Example Notes.md"
        nested.write_text("#policy \n\nNotes.\n", encoding="utf-8")
        self.assertEqual(ingest.resolve_page("projects/Operation Example/Example Notes.md"), nested)

    def test_resolve_source_works_from_wiki_cwd(self) -> None:
        raw_file = self.vault / "_Raw" / "doc.txt"
        raw_file.write_text("hello world", encoding="utf-8")
        old_cwd = os.getcwd()
        try:
            os.chdir(self.wiki)
            self.assertEqual(ingest.resolve_source("_Raw/doc.txt"), raw_file.resolve())
        finally:
            os.chdir(old_cwd)

    def test_valid_tags_filters_numeric_and_is_tag_line(self) -> None:
        (self.vault / "NumericTag.md").write_text("#1 #29 #finance \n\nBody.\n", encoding="utf-8")
        ingest.invalidate_caches()
        tags = ingest.valid_tags()
        self.assertIn("finance", tags)
        self.assertNotIn("1", tags)
        self.assertNotIn("29", tags)
        self.assertFalse(ingest.is_tag_line("# Heading"))
        self.assertFalse(ingest.is_tag_line("## Subheading"))
        self.assertTrue(ingest.is_tag_line("#finance #politics "))


class TestRefAndPromote(VaultTestCase):
    def test_ref_without_title_does_not_crash_and_sanitizes(self) -> None:
        src = self.vault / "_Raw" / "report.txt"
        src.write_text('Breaking "9/11" Investigation Report\n\nBody text here.\n', encoding="utf-8")
        args = argparse.Namespace(
            source="_Raw/report.txt", title=None, tags="#politics", url=None,
            captured="2026-12-04", body=None, stage=False, force=False,
        )
        buf = io.StringIO()
        with redirect_stdout(buf):
            ingest.cmd_ref(args)
        expected = self.vault / "References" / "Breaking '9-11' Investigation Report.md"
        self.assertTrue(expected.is_file())
        content = expected.read_text(encoding="utf-8")
        self.assertIn("Source: [[_Raw/_archived/report.txt|TXT snapshot]]", content)

    def test_ref_outside_raw_and_untagged(self) -> None:
        ext_file = self.root / "external_notes.txt"
        ext_file.write_text("External content.\n", encoding="utf-8")
        args = argparse.Namespace(
            source=str(ext_file), title="External Ref", tags="", url=None,
            captured="2026-12-04", body=None, stage=False, force=False,
        )
        with redirect_stdout(io.StringIO()):
            ingest.cmd_ref(args)
        page = self.vault / "References" / "External Ref.md"
        content = page.read_text(encoding="utf-8")
        self.assertNotIn("_Raw/_archived/", content)
        self.assertIn("local file `external_notes.txt`", content)
        self.assertTrue(content.startswith("Source:"))

    def test_stage_and_promote(self) -> None:
        src = self.vault / "_Raw" / "doc.txt"
        src.write_text("Primary doc text.\n", encoding="utf-8")
        args_ref = argparse.Namespace(
            source=str(src), title="Staged Doc", tags="#policy", url=None,
            captured="2026-12-04", body=None, stage=True, force=False,
        )
        with redirect_stdout(io.StringIO()):
            ingest.cmd_ref(args_ref)
        staged = self.vault / "_Staging" / "references" / "Staged Doc.md"
        self.assertTrue(staged.is_file())

        args_prom = argparse.Namespace(pages=[], all=True, force=False, no_log=False, no_index=True)
        with redirect_stdout(io.StringIO()):
            ingest.cmd_promote(args_prom)
        self.assertFalse(staged.exists())
        self.assertTrue((self.vault / "References" / "Staged Doc.md").is_file())
        self.assertIn("PROMOTE", (self.wiki / "log.md").read_text(encoding="utf-8"))


class TestNoteNewAndAdd(VaultTestCase):
    def test_protected_folders_rejected(self) -> None:
        self.add_ref("Ref A")
        journal_note = self.vault / "Journal" / "2026-12-04.md"
        journal_note.write_text("#politics \n\nDaily note.\n", encoding="utf-8")
        body_file = self.root / "body.md"
        body_file.write_text("Claim.[^1]\n", encoding="utf-8")

        args_new = argparse.Namespace(
            command2="new", name="Projects/Secret Note", tags="#politics",
            source=[["Ref A", 'Pub, "Ref A" (2026-12-04)']], body=str(body_file),
            after=None, text=None,
        )
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            ingest.cmd_note(args_new)

        args_add = argparse.Namespace(
            command2="add", name="Journal/2026-12-04", text="Added.{{cite}}",
            source=[["Ref A", 'Pub, "Ref A" (2026-12-04)']], after=None, body=None,
        )
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            ingest.cmd_note(args_add)

    def test_note_new_case_collision_and_heading_preserved(self) -> None:
        self.add_ref("Ref A")
        body_file = self.root / "body.md"
        body_file.write_text("## Overview\n\nFact one.[^1]\n", encoding="utf-8")

        # Case-insensitive collision with existing Globex.md
        args_dup = argparse.Namespace(
            command2="new", name="globex", tags="#technology",
            source=[["References/Ref A.md", 'Pub, "Ref A" (2026-12-04)']],
            body=str(body_file), after=None, text=None,
        )
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            ingest.cmd_note(args_dup)

        # New note keeps ## Overview and accepts References/Ref A.md
        args_ok = argparse.Namespace(
            command2="new", name="New Person", tags="#politics",
            source=[["References/Ref A.md", 'Pub, "Ref A" (2026-12-04)']],
            body=str(body_file), after=None, text=None,
        )
        with redirect_stdout(io.StringIO()):
            ingest.cmd_note(args_ok)
        created = (self.vault / "New Person.md").read_text(encoding="utf-8")
        self.assertIn("## Overview", created)
        self.assertIn('[^1]: [[References/Ref A|Pub, "Ref A" (2026-12-04)]]', created)

    def test_note_add_blank_line_dedup_multisource_and_whitespace(self) -> None:
        self.add_ref("Ref One")
        self.add_ref("Ref Two")

        # 1. Plain note without trailing newline -> blank line before [^1]:
        p = self.vault / "Plain.md"
        p.write_text("#finance \n\nOriginal sentence.", encoding="utf-8")
        out1, _, nums1 = ingest._merge_note_text(
            p.read_text(encoding="utf-8"),
            "First claim.{{cite}}",
            [("Ref One", 'P1, "One" (2026)')],
        )
        self.assertEqual(nums1, [1])
        self.assertIn('First claim.[^1]\n\n[^1]: [[References/Ref One|P1, "One" (2026)]]', out1)

        # 2. Second merge from SAME source reuses [^1], no duplicate definition!
        out2, _, nums2 = ingest._merge_note_text(
            out1,
            "Second claim from same source.{{cite}}",
            [("Ref One", 'P1, "One" (2026)')],
        )
        self.assertEqual(nums2, [1])
        self.assertEqual(out2.count("[^1]:"), 1)
        self.assertNotIn("[^2]:", out2)
        self.assertIn("Second claim from same source.[^1]", out2)

        # 3. Multi-source merge reuses [^1] and allocates [^2]
        out3, _, nums3 = ingest._merge_note_text(
            out2,
            "Joint claim.{{cite}}",
            [("Ref One", 'P1, "One" (2026)'), ("Ref Two", 'P2, "Two" (2026)')],
        )
        self.assertEqual(nums3, [1, 2])
        self.assertIn("Joint claim.[^1][^2]", out3)
        self.assertEqual(out3.count("[^1]:"), 1)
        self.assertEqual(out3.count("[^2]:"), 1)

        # 4. Trailing blank lines and stray whitespace line (" \t")
        tricky = "#politics \n\nOld text.\n\n\n \t"
        out4, _, _ = ingest._merge_note_text(
            tricky,
            "New text.{{cite}}",
            [("Ref One", 'P1, "One" (2026)')],
        )
        self.assertIn('New text.[^1]\n\n[^1]: [[References/Ref One|P1, "One" (2026)]]', out4)

        # 5. Wikipedia-style note with trailing Source: line
        wiki_note = '#technology \n\nBio text.\n\nSource: Wikipedia, "Bio" (accessed 2026-12-04), https://en.wikipedia.org/wiki/Bio\n'
        out5, _, _ = ingest._merge_note_text(
            wiki_note,
            "Added bio claim.{{cite}}",
            [("Ref One", 'P1, "One" (2026)')],
        )
        self.assertIn(
            'Added bio claim.[^1]\n\n[^1]: [[References/Ref One|P1, "One" (2026)]]\n\nSource: Wikipedia',
            out5,
        )

        # 6. Dangling body ref [^1] without def -> next_no is 2 (no collision)
        dangling = "#finance \n\nOld claim.[^1]\n"
        out6, _, nums6 = ingest._merge_note_text(
            dangling,
            "Fresh claim.{{cite}}",
            [("Ref Two", 'P2, "Two" (2026)')],
        )
        self.assertEqual(nums6, [2])
        self.assertIn("Fresh claim.[^2]", out6)


class TestCheckPageAndDiffAware(VaultTestCase):
    def test_diff_aware_ignores_preexisting_owner_red_links(self) -> None:
        note = self.vault / "Owner Note.md"
        note.write_text(
            "#finance \n\nLinks [[the example organization]], ![[Pasted image 123.png]], and [[Missing Owner Link]].\n",
            encoding="utf-8",
        )
        self.init_git()
        self.add_ref("Ref A")

        # Add valid cited merge
        merged, _, _ = ingest._merge_note_text(
            note.read_text(encoding="utf-8"),
            "New claim about [[Globex]].{{cite}}",
            [("Ref A", 'Pub, "Ref A" (2026)')],
        )
        note.write_text(merged, encoding="utf-8")

        issues = ingest.check_page(note, diff_aware=True)
        levels = {lvl for lvl, _ in issues}
        self.assertNotIn("ERROR", levels)
        self.assertIn(("PREEXIST", "broken link [[Missing Owner Link]]"), issues)

        # Now introduce a NEW broken link -> MUST be ERROR
        note.write_text(note.read_text(encoding="utf-8").replace("[[Globex]]", "[[Nonexistent New Entity]]"), encoding="utf-8")
        issues2 = ingest.check_page(note, diff_aware=True)
        self.assertIn(("ERROR", "broken link [[Nonexistent New Entity]]"), issues2)

    def test_duplicate_footnote_targets_flagged(self) -> None:
        self.add_ref("Ref A")
        note = self.vault / "DupFoot.md"
        note.write_text(
            '#finance \n\nA.[^1] B.[^2]\n\n[^1]: [[References/Ref A|Pub, "A"]]\n[^2]: [[References/Ref A|Pub, "A"]]\n',
            encoding="utf-8",
        )
        issues = ingest.check_page(note, diff_aware=False)
        self.assertTrue(any(lvl == "ERROR" and "duplicate footnote target" in msg for lvl, msg in issues))


class TestFinishAndLint(VaultTestCase):
    def test_multisource_attribution_prevents_cross_contamination(self) -> None:
        src1 = self.vault / "_Raw" / "alpha.pdf"
        src2 = self.vault / "_Raw" / "beta.pdf"
        src1.write_bytes(b"%PDF-1.4 alpha")
        src2.write_bytes(b"%PDF-1.4 beta")
        ref1 = self.add_ref("Alpha Ref", "alpha.pdf")
        ref2 = self.add_ref("Beta Ref", "beta.pdf")

        n1 = self.vault / "Alpha Entity.md"
        n1.write_text('#finance \n\nFact.[^1]\n\n[^1]: [[References/Alpha Ref|Pub, "Alpha"]]\n', encoding="utf-8")
        n2 = self.vault / "Beta Entity.md"
        n2.write_text('#finance \n\nFact.[^1]\n\n[^1]: [[References/Beta Ref|Pub, "Beta"]]\n', encoding="utf-8")

        mapping = ingest.attribute_pages_to_sources([src1, src2], [ref1, ref2, n1, n2])
        self.assertEqual(set(mapping[src1]), {ref1, n1})
        self.assertEqual(set(mapping[src2]), {ref2, n2})

    def test_finish_external_source_passes_real_path_and_escapes_note(self) -> None:
        ext = self.root / "ext.txt"
        ext.write_text("External doc", encoding="utf-8")
        ref = self.vault / "References" / "Ext Ref.md"
        ref.write_text("#finance \n\nSummary.\n\nSource: local file `ext.txt` (TXT snapshot) (captured 2026-12-04)\n", encoding="utf-8")

        recorded_cmds: list[list[str]] = []

        def fake_run(cmd, cwd=None, check=True, stdin=None):
            recorded_cmds.append([str(c) for c in cmd])
            if cmd[0] == "obsidian-wiki" and cmd[1] == "lint":
                return subprocess.CompletedProcess(cmd, 0, '{"findings":{"broken_links":[]}}', "")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        args = argparse.Namespace(
            sources=[str(ext)], pages=["References/Ext Ref.md"], created=1, updated=0,
            mode="raw", note='quoted "note" here', shared_pages=False,
            no_log=False, no_index=True, force=False,
        )
        with mock.patch.object(ingest, "run", side_effect=fake_run), redirect_stdout(io.StringIO()):
            ingest.cmd_finish(args)

        cache_cmds = [c for c in recorded_cmds if c[:2] == ["obsidian-wiki", "cache-update"]]
        self.assertEqual(len(cache_cmds), 1)
        self.assertEqual(cache_cmds[0][3], str(ext.resolve()))
        self.assertEqual(cache_cmds[0][5], "agent:ext.txt")
        log_txt = (self.wiki / "log.md").read_text(encoding="utf-8")
        self.assertNotIn("_raw/_archived/ext.txt", log_txt)
        self.assertIn("note=\"quoted 'note' here\"", log_txt)

    def test_lint_fails_closed_on_error_and_parses_nonzero_valid_json(self) -> None:
        with mock.patch.object(
            ingest, "run",
            return_value=subprocess.CompletedProcess(["obsidian-wiki"], 1, "", "ModuleNotFoundError"),
        ):
            ok, rows, err = ingest.lint(None)
        self.assertFalse(ok)
        self.assertEqual(rows, [])
        self.assertIn("failed", err)

        # obsidian-wiki lint exits 1 when raw findings exist; valid JSON must still be classified
        payload = json.dumps({
            "status": "fail",
            "findings": {
                "broken_links": [
                    {"page": "references/Sample.md", "target": "Globex"},
                    {"page": "references/Sample.md", "target": "Truly Missing"},
                ]
            },
        })
        with mock.patch.object(
            ingest, "run",
            return_value=subprocess.CompletedProcess(["obsidian-wiki"], 1, payload, ""),
        ):
            ok2, rows2, err2 = ingest.lint(None)
        self.assertTrue(ok2)
        self.assertEqual(err2, "")
        self.assertEqual(rows2, [("REAL_BREAK", "references/Sample.md", "Truly Missing")])

    def test_classify_lint_vault_override_folder_check_and_unicode(self) -> None:
        self.add_ref("Unique Ref")
        roots = cl.load_root_index(self.vault)
        cats = cl.load_category_index(self.vault)
        self.assertEqual(cl.classify("José Ejemplo", roots, cats, vault=self.vault), "ROOT_NOTE_OK")
        self.assertEqual(cl.classify("References/Unique Ref", roots, cats, vault=self.vault), "CATEGORY_PATH_OK")
        self.assertEqual(cl.classify("WrongFolder/Unique Ref", roots, cats, vault=self.vault), "REAL_BREAK")
        self.assertEqual(cl.classify("Concepts/Unique Ref", roots, cats, vault=self.vault), "REAL_BREAK")

    def test_extract_rejects_audio_video_without_reading_and_handles_bad_json(self) -> None:
        vid = self.root / "clip.mp4"
        vid.write_bytes(b"not-a-real-video")
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            ingest.extract(vid)

        bad_json = self.root / "broken.json"
        bad_json.write_text("{not valid json", encoding="utf-8")
        res = ingest.extract(bad_json)
        self.assertEqual(res["method"], "json (raw text)")
        self.assertEqual(res["text"], "{not valid json")


if __name__ == "__main__":
    unittest.main()
