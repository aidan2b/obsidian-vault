#!/usr/bin/env python3
"""ingest.py - resource ingestion helper for an Obsidian research vault (stdlib-only, no LLM).

Does the mechanical work of an ingest so the agent only writes prose:

  pre      SOURCES...   pre-flight: git dirty count, new-vs-reingest, text
                        extraction (any file type), title hint, and which
                        existing root notes / category pages the source mentions
  ref      SOURCE       write the References/ summary page (or stage with --stage)
  promote  [PAGES...]   promote staged _Staging/references/ pages to References/
  note     new|add      create a cited root note, or merge a cited sentence into
                        an existing one (reuses footnote numbers, add-only)
  wiki     URL|TITLE    save a Wikipedia article: fetch, link, source line, check
  check    PAGES...     validate pages (diff-aware for existing notes)
  finish   SOURCES...   archive, per-source manifest, log, index/hot, lint -> report
  lint                  broken-link classifier (whole vault, or --page FILTER)

Typical file ingest (run from the vault root; scripts live in .wiki/):

  python3 ingest.py pre _Raw/x.pdf
  python3 ingest.py ref _Raw/x.pdf --tags "#a #b" --body /tmp/body.md --url URL
  python3 ingest.py note add "Example Entity" "Sentence.{{cite}}" \\
      --source "References Title" 'Publisher, "Title" (2026-12-04)'
  python3 ingest.py finish _Raw/x.pdf --pages "Example Entity" References/Title.md

Extracted text goes to the temp cache dir (see CACHE), never into the vault.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import fcntl
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

sys.dont_write_bytecode = True  # never leave __pycache__ in .wiki

HERE = Path(__file__).resolve().parent          # .wiki
VAULT = HERE.parent                             # vault root
RAW = VAULT / "_Raw"
ARCHIVE = RAW / "_archived"
STAGING_REFS = VAULT / "_Staging" / "references"
MANIFEST = HERE / ".manifest.json"
LOG = HERE / "log.md"
CATS = ("Concepts", "References", "Skills", "Synthesis", "Projects", "Journal")
CAT_MAP = {c.lower(): c for c in CATS}
PROTECTED_DIRS = {"Journal", "Projects", "Categories", "Templates", ".wiki", ".obsidian", ".git", ".opencode"}
CACHE = Path(os.environ.get("INGEST_CACHE_DIR", "/tmp/vault-ingest"))
WIKI2MD = os.environ.get("WIKI2MD_DIR", "")

IMG_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".ppm"}
TXT_EXT = {".txt", ".md", ".text", ".rst", ".org", ".log"}
DATA_EXT = {".csv", ".tsv", ".json"}
AUDIO_VIDEO = {".mp3", ".wav", ".ogg", ".m4a", ".flac", ".mp4", ".mkv", ".webm", ".mov", ".avi"}
ATTACHMENT_RE = re.compile(
    r"\.(png|jpe?g|gif|webp|bmp|svg|pdf|mp[34]|mov|wav|ogg|m4a|canvas|base)$", re.I
)
WORD = re.compile(r"[^\W_]+", re.UNICODE)
TAG_RE = re.compile(r"(?<![\w&])#([A-Za-z][A-Za-z0-9_\-]*|[0-9]+[A-Za-z][A-Za-z0-9_\-]*)")
CORP_SUFFIXES = (
    ("inc",), ("corp",), ("llc",), ("ltd",), ("plc",), ("llp",), ("lp",), ("co",),
    ("l", "p"), ("l", "l", "c"), ("l", "l", "p"), ("pte", "ltd"),
)
TAG_CACHE_TTL = 600


# ----------------------------------------------------------------- caches
_TAGS: set[str] | None = None
_ROOT_IDX: dict[str, str] | None = None
_ATT_IDX: set[str] | None = None


def invalidate_caches() -> None:
    global _TAGS, _ROOT_IDX, _ATT_IDX
    _TAGS = None
    _ROOT_IDX = None
    _ATT_IDX = None


def configure_paths(vault: Path, wiki_dir: Path | None = None, cache_dir: Path | None = None) -> None:
    """Re-bind module paths (primarily for tests)."""
    global HERE, VAULT, RAW, ARCHIVE, STAGING_REFS, MANIFEST, LOG, CACHE
    VAULT = vault.resolve()
    HERE = (wiki_dir or (VAULT / ".wiki")).resolve()
    RAW = VAULT / "_Raw"
    ARCHIVE = RAW / "_archived"
    STAGING_REFS = VAULT / "_Staging" / "references"
    MANIFEST = HERE / ".manifest.json"
    LOG = HERE / "log.md"
    if cache_dir is not None:
        CACHE = cache_dir.resolve()
    invalidate_caches()


# ----------------------------------------------------------------- helpers
def die(msg: str, code: int = 1) -> None:
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(code)


def run(cmd, cwd=None, check=True, stdin=None):
    try:
        p = subprocess.run(
            [str(c) for c in cmd],
            cwd=cwd,
            capture_output=True,
            text=True,
            input=stdin,
            errors="replace",
        )
    except FileNotFoundError as exc:
        if check:
            die(f"required command not found: {cmd[0]} ({exc})")
        return subprocess.CompletedProcess([str(c) for c in cmd], 127, "", str(exc))
    if check and p.returncode != 0:
        detail = (p.stderr or p.stdout or "").strip()[:400]
        die(f"{' '.join(str(c) for c in cmd)} failed (exit {p.returncode}): {detail}")
    return p


@contextlib.contextmanager
def file_lock(key: str):
    """Advisory lock stored under CACHE/locks/ (never inside the vault)."""
    lock_dir = CACHE / "locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    lock_path = lock_dir / f"{digest}.lock"
    with open(lock_path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def atomic_write(path: Path, text: str) -> None:
    """Write UTF-8 text atomically via temp file + os.replace in same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode if path.exists() else None
    fd, tmp_name = tempfile.mkstemp(prefix=".ingest-", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except Exception:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def git_dirty_count() -> int:
    p = run(["git", "status", "--short"], cwd=VAULT, check=False)
    if p.returncode != 0:
        return 0
    return len([ln for ln in p.stdout.splitlines() if ln.strip()])


def git_head_text(page: Path) -> str | None:
    """Return file contents at HEAD if tracked by git, else None."""
    try:
        rel = page.resolve().relative_to(VAULT.resolve()).as_posix()
    except ValueError:
        return None
    p = run(["git", "show", f"HEAD:{rel}"], cwd=VAULT, check=False)
    return p.stdout if p.returncode == 0 else None


def manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {"sources": {}}


def first_line(path: Path) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.readline()


def line_tags(line: str) -> list[str]:
    return TAG_RE.findall(line)


def is_tag_line(line: str) -> bool:
    """True if line consists solely of inline #tags (not a markdown '# Heading')."""
    s = line.strip()
    if not s or not s.startswith("#") or s.startswith("# ") or s.startswith("##"):
        return False
    tokens = s.split()
    return bool(tokens) and all(re.fullmatch(r"#(?:[A-Za-z][A-Za-z0-9_\-]*|[0-9]+[A-Za-z][A-Za-z0-9_\-]*)", tok) for tok in tokens)


def valid_tags() -> set[str]:
    """Every tag in use: category notes plus the tag lines of existing notes.
    Cached under CACHE for TAG_CACHE_TTL seconds to avoid scanning 44k files per call."""
    global _TAGS
    if _TAGS is not None:
        return _TAGS
    cat_dir = VAULT / "Categories"
    cat_mtime = cat_dir.stat().st_mtime if cat_dir.is_dir() else 0.0
    cache_key = hashlib.sha256(str(VAULT.resolve()).encode("utf-8")).hexdigest()[:12]
    cache_file = CACHE / f"tags-{cache_key}.json"
    if cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if (
                cached.get("vault") == str(VAULT.resolve())
                and cached.get("cat_mtime") == cat_mtime
                and (time.time() - cached.get("ts", 0)) < TAG_CACHE_TTL
            ):
                _TAGS = set(cached.get("tags", []))
                return _TAGS
        except (ValueError, OSError):
            pass

    tags: set[str] = set()
    if cat_dir.is_dir():
        for p in cat_dir.glob("*.md"):
            if p.stem.endswith(" (category)"):
                t = p.stem.removesuffix(" (category)").strip()
                if t:
                    tags.add(t)
    files = list(VAULT.glob("*.md"))
    for cat in CATS:
        d = VAULT / cat
        if d.is_dir():
            files += list(d.rglob("*.md"))
    for f in files:
        try:
            tags.update(line_tags(first_line(f)))
        except OSError:
            pass
    _TAGS = tags
    with contextlib.suppress(OSError):
        CACHE.mkdir(parents=True, exist_ok=True)
        atomic_write(
            cache_file,
            json.dumps(
                {"vault": str(VAULT.resolve()), "cat_mtime": cat_mtime, "ts": time.time(), "tags": sorted(tags)},
                ensure_ascii=False,
            ),
        )
    return _TAGS


def root_stems() -> list[str]:
    return [e.name[:-3] for e in os.scandir(VAULT) if e.is_file() and e.name.endswith(".md")]


def root_index() -> dict[str, str]:
    global _ROOT_IDX
    if _ROOT_IDX is None:
        _ROOT_IDX = {s.casefold(): s for s in root_stems()}
    return _ROOT_IDX


def attachment_index() -> set[str]:
    """Lowercase filenames and relative paths for vault attachments & root non-md files."""
    global _ATT_IDX
    if _ATT_IDX is None:
        idx: set[str] = set()
        att_dir = VAULT / "Attachments"
        if att_dir.is_dir():
            for p in att_dir.rglob("*"):
                if p.is_file():
                    idx.add(p.name.casefold())
                    idx.add(p.relative_to(VAULT).as_posix().casefold())
        for e in os.scandir(VAULT):
            if e.is_file() and not e.name.endswith(".md"):
                idx.add(e.name.casefold())
        _ATT_IDX = idx
    return _ATT_IDX


def category_stems() -> list[str]:
    out = []
    for cat in CATS:
        d = VAULT / cat
        if d.is_dir():
            out += [p.stem for p in d.rglob("*.md")]
    return out


def today() -> str:
    return date.today().isoformat()


def now_stamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def strip_md_suffix(name: str) -> str:
    return name[:-3] if name.lower().endswith(".md") else name


def sanitize_title(title: str) -> str:
    """Clean a title into a safe, portable filename stem (no slashes, quotes, control chars)."""
    s = strip_md_suffix(title.strip())
    s = re.sub(r"[\r\n\t\x00-\x1f]+", " ", s)
    s = s.replace("/", "-").replace("\\", "-").replace('"', "'")
    s = re.sub(r"\s+", " ", s).strip(" .")
    if not s:
        die("title is empty after sanitization")
    return s


def assert_writable_page(page: Path) -> None:
    """Enforce owner rule: never write into protected/read-only folders or outside VAULT."""
    resolved_vault = VAULT.resolve()
    resolved_page = page.resolve() if page.exists() else (page.parent.resolve() / page.name)
    try:
        rel = resolved_page.relative_to(resolved_vault)
    except ValueError:
        die(f"refusing to write outside vault: {page}")
    if len(rel.parts) > 1 and rel.parts[0] in PROTECTED_DIRS:
        die(f"refusing to modify read-only folder '{rel.parts[0]}/': {rel.as_posix()}")


def _find_case_insensitive_in_dir(directory: Path, stem: str) -> Path | None:
    if not directory.is_dir():
        return None
    direct = directory / (stem + ".md")
    if direct.is_file():
        return direct
    target = (stem + ".md").casefold()
    for e in os.scandir(directory):
        if e.is_file() and e.name.casefold() == target:
            return Path(e.path)
    return None


def resolve_page(name: str) -> Path | None:
    """Accept 'Cami Clark', 'Cami Clark.md', '../Cami Clark.md', 'References/X.md',
    'references/x', or nested category paths; matches case-insensitively like Obsidian."""
    raw = name.strip().replace("\\", "/")
    if not raw:
        return None
    while raw.startswith("./"):
        raw = raw[2:]
    if raw.startswith("../"):
        raw = raw[3:]
    base = strip_md_suffix(raw)
    if not base:
        return None

    # Direct exact path under VAULT
    p = VAULT / (base + ".md")
    if p.is_file():
        return p

    # Root note (case-insensitive)
    if "/" not in base:
        real = root_index().get(base.casefold())
        if real:
            return VAULT / (real + ".md")
        # Bare title of a category page (exact or case-insensitive)
        for cat in CATS:
            found = _find_case_insensitive_in_dir(VAULT / cat, base)
            if found:
                return found
        return None

    # Path with slash(es): map first segment case-insensitively to real category folder
    parts = [pt for pt in base.split("/") if pt and pt != "."]
    if not parts or ".." in parts:
        return None
    real_cat = CAT_MAP.get(parts[0].lower())
    if real_cat:
        sub_dir = VAULT / real_cat
        for seg in parts[1:-1]:
            sub_dir = sub_dir / seg
        found = _find_case_insensitive_in_dir(sub_dir, parts[-1])
        if found:
            return found
    return None


def resolve_source(item: str) -> Path:
    """Resolve a source path from CWD, VAULT, HERE (.wiki), or _Raw/."""
    raw = Path(item).expanduser()
    candidates = [raw]
    if not raw.is_absolute():
        candidates.append(VAULT / item)
        candidates.append(HERE / item)
        norm = item.replace("\\", "/")
        if norm.startswith(("_Raw/", "_raw/")):
            candidates.append(RAW / norm.split("/", 1)[1])
    for c in candidates:
        if c.exists():
            return c.resolve()
    die(f"source not found: {item}")


def manifest_page_path(p: Path) -> str:
    """Tool-style path: '../<Name>.md' for root notes, 'references/<X>.md' otherwise."""
    rel = p.resolve().relative_to(VAULT.resolve())
    if len(rel.parts) == 1:
        return f"../{rel.name}"
    return f"{rel.parts[0].lower()}/{'/'.join(rel.parts[1:])}"


def _archive_stem(p: Path) -> str:
    name = p.name
    for suf in (".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tbz2", ".txz"):
        if name.lower().endswith(suf):
            return name[:-len(suf)]
    return p.stem


def expand_sources(items: list[str], unpack: bool) -> list[Path]:
    out: list[Path] = []
    for item in items:
        p = resolve_source(item)
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and "_archived" not in f.parts and not f.name.startswith("."):
                    out.append(f)
            continue
        if unpack and (zipfile.is_zipfile(p) or tarfile.is_tarfile(p)):
            stem = _archive_stem(p)
            dest = (RAW / stem) if RAW in p.parents else (p.parent / stem)
            dest.mkdir(parents=True, exist_ok=True)
            members = unpack_archive(p, dest)
            print(f"unpacked {p.name} -> {dest} ({len(members)} files)")
            out += members
            continue
        out.append(p)
    return out


def unpack_archive(p: Path, dest: Path) -> list[Path]:
    """Safe extraction (no absolute paths or '..'); avoids overwriting existing files."""
    def ok(name: str) -> bool:
        n = name.replace("\\", "/")
        return not (n.startswith("/") or ".." in n.split("/") or ":" in n[:2])

    members: list[Path] = []
    if zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            for info in z.infolist():
                if info.is_dir() or not ok(info.filename):
                    continue
                target = dest / info.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    with z.open(info) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                members.append(target)
    else:
        with tarfile.open(p) as t:
            for m in t.getmembers():
                if not m.isfile() or not ok(m.name):
                    continue
                target = dest / m.name
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    src = t.extractfile(m)
                    if src:
                        with open(target, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                members.append(target)
    return members


# ------------------------------------------------------------- extraction
class _HTMLText(HTMLParser):
    BLOCK = {
        "p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section",
        "article", "blockquote", "pre", "td", "th", "dd", "dt", "table", "ul", "ol",
        "hr", "header", "footer", "main", "aside", "title", "figcaption",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0
        self.in_title = False
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "noscript", "svg"):
            self.skip += 1
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag == "title":
            self.in_title = True
        if tag == "meta":
            key = a.get("name") or a.get("property") or ""
            val = (a.get("content") or "").strip()
            if val:
                self.meta.setdefault(key.lower(), val)
        if tag == "link" and a.get("rel") == "canonical" and a.get("href"):
            self.meta["canonical"] = a["href"]

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self.skip:
            self.skip -= 1
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.skip:
            return
        self.out.append(data)
        if self.in_title:
            self.meta.setdefault("title", data.strip())

    def text(self) -> str:
        s = "".join(self.out)
        s = re.sub(r"[ \t]+", " ", s)
        return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def html_to_text(raw: str) -> tuple[str, dict]:
    p = _HTMLText()
    try:
        p.feed(raw)
    except Exception:
        pass
    return p.text(), p.meta


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _dc(meta_el) -> dict[str, str]:
    out: dict[str, str] = {}
    for el in meta_el.iter():
        name = _local(el.tag)
        if name in ("title", "creator", "publisher", "date", "source", "description") and el.text:
            out.setdefault(name, el.text.strip())
    return out


def extract_pdf(path: Path) -> dict:
    info = run(["pdfinfo", str(path)], check=False).stdout
    m = re.search(r"^Pages:\s+(\d+)", info, re.M)
    pages = int(m.group(1)) if m else 0
    raw = run(["pdftotext", "-enc", "UTF-8", "-q", str(path), "-"], check=False).stdout
    # Split on form-feed to inspect each page individually (catches mixed text+scanned PDFs)
    raw_pages = raw.split("\f")
    if pages and len(raw_pages) > pages and not raw_pages[-1].strip():
        raw_pages = raw_pages[:pages]
    elif pages and len(raw_pages) < pages:
        raw_pages += [""] * (pages - len(raw_pages))

    ocr_pages: list[int] = []
    skipped_ocr: list[int] = []
    limit = 60
    if pages:
        parts = []
        for idx, pt in enumerate(raw_pages, 1):
            if len(pt.strip()) < 80:
                if idx <= limit:
                    o = _ocr_page(path, idx)
                    if len(o.strip()) > len(pt.strip()):
                        pt = o
                        ocr_pages.append(idx)
                else:
                    skipped_ocr.append(idx)
            parts.append(pt)
        text = "\n".join(parts)
    else:
        text = raw.replace("\f", "\n")

    if ocr_pages:
        method = f"OCR on pages {ocr_pages}"
    elif pages and len(text.strip()) < 150 * pages:
        method = "text layer (sparse)"
    else:
        method = "text layer"
    if skipped_ocr:
        method += f"; sparse pages {skipped_ocr[0]}-{skipped_ocr[-1]} were not OCR'd"

    meta = {}
    for key in ("Title", "Author", "CreationDate"):
        m = re.search(rf"^{key}:\s+(.+)$", info, re.M)
        if m and m.group(1).strip() not in ("", "Document"):
            meta[key.lower()] = m.group(1).strip()
    return {"text": text, "method": method, "pages": pages, "meta": meta}


def _ocr_page(pdf: Path, i: int) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(CACHE), prefix="ocr-") as d:
        run(
            ["pdftoppm", "-f", str(i), "-l", str(i), "-r", "300", "-png", "-q",
             str(pdf), str(Path(d) / "p")],
            check=False,
        )
        imgs = sorted(Path(d).glob("p*.png"))
        if not imgs:
            return ""
        return run(["tesseract", str(imgs[0]), "stdout", "-l", "eng"], check=False).stdout


def extract_epub(path: Path) -> dict:
    meta: dict[str, str] = {}
    texts: list[str] = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        container = z.read("META-INF/container.xml").decode("utf-8", "replace")
        m = re.search(r'full-path="([^"]+)"', container)
        if not m:
            die("epub without container manifest")
        opf_path = m.group(1)
        opf_raw = z.read(opf_path).decode("utf-8", "replace")
        base_dir = posixpath.dirname(opf_path)
        opf = ET.fromstring(opf_raw)
        for el in opf.iter():
            if _local(el.tag) == "metadata":
                meta = _dc(el)
        hrefs = {el.get("id"): el.get("href") for el in opf.iter() if _local(el.tag) == "item"}
        for el in opf.iter():
            if _local(el.tag) == "itemref" and hrefs.get(el.get("idref")):
                href = urllib.parse.unquote(hrefs[el.get("idref")])
                joined = posixpath.normpath(posixpath.join(base_dir, href)) if base_dir else posixpath.normpath(href)
                if joined in names:
                    body, _ = html_to_text(z.read(joined).decode("utf-8", "replace"))
                    if body.strip():
                        texts.append(body)
    return {"text": "\n\n".join(texts), "method": f"epub ({len(texts)} sections)", "pages": len(texts), "meta": meta}


def extract_docx(path: Path) -> dict:
    meta, paras = {}, []
    with zipfile.ZipFile(path) as z:
        if "docProps/core.xml" in z.namelist():
            meta = _dc(ET.fromstring(z.read("docProps/core.xml")))
        doc = ET.fromstring(z.read("word/document.xml"))
    for el in doc.iter():
        if _local(el.tag) != "p":
            continue
        buf = []
        for node in el.iter():
            n = _local(node.tag)
            if n == "t" and node.text:
                buf.append(node.text)
            elif n in ("tab", "br"):
                buf.append(" ")
        line = "".join(buf).strip()
        if line:
            paras.append(line)
    return {"text": "\n".join(paras), "method": f"docx ({len(paras)} paragraphs)", "pages": 0, "meta": meta}


def extract_odt(path: Path) -> dict:
    meta, paras = {}, []
    with zipfile.ZipFile(path) as z:
        if "meta.xml" in z.namelist():
            meta = _dc(ET.fromstring(z.read("meta.xml")))
        root = ET.fromstring(z.read("content.xml"))
    for el in root.iter():
        if _local(el.tag) in ("p", "h"):
            line = "".join(n.text for n in el.iter() if n.text).strip()
            if line:
                paras.append(line)
    return {"text": "\n".join(paras), "method": f"odt ({len(paras)} paragraphs)", "pages": 0, "meta": meta}


def _read_magic(path: Path, n: int = 5) -> bytes:
    try:
        with open(path, "rb") as f:
            return f.read(n)
    except OSError:
        return b""


def extract(path: Path) -> dict:
    ext = path.suffix.lower()
    if ext in AUDIO_VIDEO:
        die(
            f"{path.name}: audio/video needs speech-to-text, which is not installed. "
            "Install whisper, or pass a transcript."
        )
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
        if "META-INF/container.xml" in names:
            return extract_epub(path)
        if "word/document.xml" in names:
            return extract_docx(path)
        if "content.xml" in names:
            return extract_odt(path)
    if ext == ".pdf" or _read_magic(path, 5) == b"%PDF-":
        return extract_pdf(path)
    if ext in (".html", ".htm", ".xhtml"):
        text, m = html_to_text(read_text(path))
        return {"text": text, "method": "html", "pages": 0, "meta": m}
    if ext == ".rtf":
        s = read_text(path)
        s = re.sub(r"\\'..", "", s)
        s = re.sub(r"\\[a-z]+-?\d* ?", "", s)
        s = re.sub(r"[{}]", "", s)
        return {"text": s, "method": "rtf (rough)", "pages": 0, "meta": {}}
    if ext in IMG_EXT:
        text = run(["tesseract", str(path), "stdout", "-l", "eng"], check=False).stdout
        return {"text": text, "method": "OCR (image)", "pages": 1, "meta": {}}
    if ext in DATA_EXT:
        if ext == ".json":
            raw = read_text(path)
            try:
                text = json.dumps(json.loads(raw), indent=1, ensure_ascii=False)
                method = "json (tabular)"
            except ValueError:
                text = raw
                method = "json (raw text)"
        else:
            rows = list(csv.reader(read_text(path).splitlines(), delimiter="\t" if ext == ".tsv" else ","))
            text = "\n".join(" | ".join(r) for r in rows)
            method = ext[1:] + " (tabular)"
        return {"text": text, "method": method, "pages": 0, "meta": {}}
    kind = run(["file", "-b", str(path)], check=False).stdout.lower()
    if "text" in kind or ext in TXT_EXT:
        return {"text": read_text(path), "method": "text", "pages": 0, "meta": {}}
    return {"text": "", "method": f"unsupported ({kind.strip()})", "pages": 0, "meta": {}}


# ----------------------------------------------------------- mention scan
# Common English words that are also root-note titles ("Yes", "Vice", "Nothing").
# Single-word titles on this list are never counted as mentions; multi-word titles are unaffected.
STOPWORDS = set("""
a an the and or but if then else yes no not nothing none something anything everything
this that these those there here when where who whom whose which what why how current
former vice acting deputy senior junior executive director officer manager
partners group holding company corporation inc ltd llc plc co corp international
national american united states general secret service security council
commission committee department agency bureau office administration government
monday tuesday wednesday thursday friday saturday sunday january february march april
may june july august september october november december spring summer autumn winter
time life world news day week month year years today tomorrow yesterday now
bill mark will guy art cash sun moon star stars earth water fire air light dark
mirror post press power money bank banks oil gas gold iron steel coal
good bad new old first last next best worst great high low big small large
more most less least much many few some all any each every other another such
one two three four five six seven eight nine ten hundred thousand million billion
man men woman women child children people person human family home house work
right left back front top bottom side end start beginning part whole
case point fact thing things way ways place places name names number numbers
john james thomas michael david richard robert william henry charles george
""".split())


def build_index(stems: list[str]):
    multi: dict[tuple[str, ...], list[str]] = defaultdict(list)
    single: dict[str, list[str]] = defaultdict(list)
    single_upper: dict[str, list[str]] = defaultdict(list)
    maxlen = 1
    exact_lower = {tuple(w.lower() for w in WORD.findall(s)) for s in stems}

    for s in stems:
        ws = WORD.findall(s)
        if not ws or len(ws) > 8:
            continue
        low = tuple(w.lower() for w in ws)
        if len(ws) == 1:
            if low[0] not in STOPWORDS:
                single[ws[0]].append(s)
                if len(ws[0]) >= 3:
                    single_upper[ws[0].upper()].append(s)
        else:
            multi[low].append(s)
            maxlen = max(maxlen, len(ws))

            # Alias 1: strip corporate suffix ("Initech Inc." -> "Initech", "Umbrella L.P." -> "Umbrella")
            for suf in CORP_SUFFIXES:
                if len(low) > len(suf) and low[-len(suf):] == suf:
                    trimmed_ws = ws[:-len(suf)]
                    trimmed_low = low[:-len(suf)]
                    if trimmed_low not in exact_lower:
                        if len(trimmed_ws) == 1:
                            if trimmed_low[0] not in STOPWORDS and len(trimmed_ws[0]) >= 3:
                                single[trimmed_ws[0]].append(s)
                                single_upper[trimmed_ws[0].upper()].append(s)
                        else:
                            multi[trimmed_low].append(s)
                    break

            # Alias 2: strip single-letter middle initial ("Alex J. Mercer" -> "Alex Mercer")
            if len(ws) == 3 and len(ws[1]) == 1 and ws[0][0].isupper() and ws[2][0].isupper():
                no_mid = (low[0], low[2])
                if no_mid not in exact_lower:
                    multi[no_mid].append(s)

    return multi, single, single_upper, maxlen


def scan(text: str, stems: list[str]) -> dict[str, list]:
    """titles mentioned in text -> [count, first character offset]."""
    multi, single, single_upper, maxlen = build_index(stems)
    toks = [(m.group(), m.start()) for m in WORD.finditer(text)]
    hits: dict[str, list] = defaultdict(lambda: [0, -1])
    n = len(toks)
    for i in range(n):
        w, pos = toks[i]
        matched_single = single.get(w)
        if not matched_single and w.isupper() and len(w) >= 3:
            matched_single = single_upper.get(w)
        if matched_single:
            for s in matched_single:
                h = hits[s]
                h[0] += 1
                if h[1] < 0:
                    h[1] = pos
        key = [w.lower()]
        for size in range(2, maxlen + 1):
            if i + size > n:
                break
            key.append(toks[i + size - 1][0].lower())
            for s in multi.get(tuple(key), ()):
                h = hits[s]
                h[0] += 1
                if h[1] < 0:
                    h[1] = pos
    return dict(hits)


def snippet(text: str, pos: int, width: int = 34) -> str:
    a, b = max(0, pos - width), min(len(text), pos + width)
    return re.sub(r"\s+", " ", text[a:b]).strip()


def suggested_tags(titles: list[str], allowed: set[str], top: int = 8) -> list[tuple[str, int]]:
    counts: Counter = Counter()
    for t in titles:
        p = VAULT / (t + ".md")
        if p.is_file():
            counts.update(tag for tag in line_tags(first_line(p)) if tag in allowed)
    return counts.most_common(top)


def title_hint(meta: dict, text: str, path: Path) -> str:
    t = meta.get("title") or meta.get("og:title")
    if t and 8 <= len(t) <= 160:
        return t.strip()
    for line in text.splitlines()[:40]:
        line = line.strip()
        if (
            15 <= len(line) <= 140
            and not line.startswith(("http", "PDF", "Download"))
            and sum(c.isalpha() for c in line) > len(line) * 0.6
        ):
            return line
    return path.stem


def meta_summary(meta: dict) -> str:
    keys = (
        ("publisher", "publisher"), ("og:site_name", "publisher"), ("author", "author"),
        ("creator", "author"), ("date", "date"), ("article:published_time", "date"),
        ("dc.date", "date"), ("canonical", "url"), ("url", "url"),
    )
    out = []
    for key, label in keys:
        if meta.get(key):
            out.append(f"{label}={meta[key][:80]}")
    return ", ".join(dict.fromkeys(out)) or "-"


def preflight(path: Path, top: int, show: int = 0) -> dict:
    sha = sha256(path)
    sources = manifest().get("sources", {})
    by_hash = {v.get("content_hash"): (k, v) for k, v in sources.items() if v.get("content_hash")}
    status, previous = "NEW", None
    if sha in by_hash:
        key, entry = by_hash[sha]
        status = "REINGEST"
        previous = {
            "key": key,
            "last_ingested": entry.get("last_ingested"),
            "pages": entry.get("pages_produced", []),
        }
    else:
        for k, entry in sources.items():
            if k.split("/")[-1].casefold() == path.name.casefold():
                status = "SAME_NAME_NEW_HASH"
                previous = {
                    "key": k,
                    "last_ingested": entry.get("last_ingested"),
                    "pages": entry.get("pages_produced", []),
                }
                break
    ext = extract(path)
    text = ext["text"]
    CACHE.mkdir(parents=True, exist_ok=True)
    text_path = CACHE / (sha[:12] + ".txt")
    if text.strip():
        atomic_write(text_path, text)
    hits = scan(text, root_stems()) if text.strip() else {}
    ranked = sorted(hits.items(), key=lambda kv: (-kv[1][0], kv[0]))[:top]
    cat_hits = scan(text, category_stems()) if text.strip() else {}
    cats = sorted(cat_hits.items(), key=lambda kv: (-kv[1][0], kv[0]))[:15]
    info = {
        "name": path.name, "path": str(path), "sha256": sha, "status": status, "previous": previous,
        "size_kb": round(path.stat().st_size / 1024), "pages": ext["pages"],
        "chars": len(text), "method": ext["method"], "text_path": str(text_path) if text.strip() else None,
        "title_hint": title_hint(ext["meta"], text, path), "meta": meta_summary(ext["meta"]),
        "in_raw": RAW.resolve() in path.resolve().parents,
        "archived": ARCHIVE.resolve() in path.resolve().parents,
        "mentions": [(t, c, snippet(text, pos)) for t, (c, pos) in ranked],
        "related_pages": [(t, c) for t, (c, _) in cats],
        "tags": suggested_tags([t for t, _ in ranked], valid_tags()),
        "head": text[:show] if show else "",
    }
    return info


def print_pre(info: dict, dirty: int) -> None:
    print(f"\n== {info['name']}")
    print(f"type/source : {info['method']} | {info['pages']} pages | {info['size_kb']} KB | sha256 {info['sha256'][:12]}")
    prev_str = ""
    if info["previous"]:
        last_ing = (info["previous"].get("last_ingested") or "unknown")[:10]
        prev_pages = ", ".join(info["previous"]["pages"]) or "none listed"
        prev_str = f" (ingested {last_ing}; manifest pages: {prev_pages})"
    print(f"status       : {info['status']}{prev_str}")
    if info["text_path"]:
        print(f"text         : {info['text_path']} ({info['chars']:,} chars)")
    else:
        print("text         : NONE extracted - unsupported or empty file")
    print(f"title hint   : {info['title_hint']}")
    print(f"metadata     : {info['meta']}")
    loc = (
        "already in _Raw/_archived" if info["archived"]
        else "in _Raw (will be archived by finish)" if info["in_raw"]
        else "outside _Raw (left in place)"
    )
    print(f"location     : {loc}")
    print(f"git dirty    : {dirty} file(s) before this ingest")
    if info["mentions"]:
        print(f"existing root notes mentioned ({len(info['mentions'])} shown) - merge targets:")
        for t, c, sn in info["mentions"]:
            print(f"  {c:>3}  {t}  | {sn}")
    else:
        print("existing root notes mentioned: none")
    if info["related_pages"]:
        print("related category pages: " + ", ".join(f"{t} ({c})" for t, c in info["related_pages"]))
    print(
        "suggested tags (from the notes above): "
        + (" ".join(f"#{t} ({c})" for t, c in info["tags"]) or "none - pick from Categories/")
    )
    if info["head"]:
        print("--- head ---\n" + info["head"])


def cmd_pre(args) -> None:
    sources = expand_sources(args.sources, args.unpack)
    if len(sources) > 200:
        die(f"{len(sources)} files is too many for one batch; ingest in smaller groups")
    dirty = git_dirty_count()
    infos = [preflight(p, args.top, args.show) for p in sources]
    if args.json:
        print(json.dumps({"git_dirty": dirty, "sources": infos}, indent=1, ensure_ascii=False))
        return
    print(f"PRE-FLIGHT: {len(infos)} source(s), git dirty files: {dirty}")
    for info in infos:
        print_pre(info, dirty)


# ----------------------------------------------------------- references page
def source_line(path: Path, url: str | None, captured: str) -> str:
    resolved = path.resolve()
    name = resolved.name
    if name.lower().endswith(".pdf"):
        kind = "PDF snapshot"
    elif "." in name:
        kind = name.rsplit(".", 1)[-1].upper() + " snapshot"
    else:
        kind = "file snapshot"

    if RAW.resolve() in resolved.parents or ARCHIVE.resolve() in resolved.parents:
        target = f"[[_Raw/_archived/{name}|{kind}]]"
    elif VAULT.resolve() in resolved.parents:
        rel = resolved.relative_to(VAULT.resolve()).as_posix()
        target = f"[[{rel}|{kind}]]"
    else:
        target = f"local file `{name}` ({kind})"
    line = f"Source: {target} (captured {captured})"
    return line + (f", originally at {url}" if url else "")


def _strip_frontmatter_and_tagline(body: str) -> str:
    body = re.sub(r"\A---\n.*?\n---\n*", "", body, flags=re.S)
    lines = body.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and is_tag_line(lines[0]):
        lines.pop(0)
    return "\n".join(lines).strip()


def cmd_ref(args) -> None:
    src = resolve_source(args.source)
    if not src.is_file():
        die(f"source is not a file: {src}")
    if args.title:
        title = sanitize_title(args.title)
    else:
        ext = extract(src)
        title = sanitize_title(title_hint(ext["meta"], ext["text"], src))
        print(f"(title hint used: {title}; pass --title to override)")
    out_dir = STAGING_REFS if args.stage else (VAULT / "References")
    out_dir.mkdir(parents=True, exist_ok=True)
    page = out_dir / (title + ".md")
    if page.exists() and not args.force:
        die(f"already exists: {page} (edit it, or pass --force to overwrite)")
    raw_tags = line_tags(args.tags)
    bad = [t for t in raw_tags if t not in valid_tags()]
    if bad:
        die(f"tag(s) not in use anywhere in the vault: {', '.join(bad)}")
    body = (
        (sys.stdin.read() if args.body == "-" else Path(args.body).read_text(encoding="utf-8"))
        if args.body else ""
    )
    body = _strip_frontmatter_and_tagline(body)
    parts: list[str] = []
    if raw_tags:
        parts.append(" ".join("#" + t for t in raw_tags) + " ")
    if body:
        parts.append(body)
    parts.append(source_line(src, args.url, args.captured))
    content = "\n\n".join(parts) + "\n"
    with file_lock(str(page.resolve())):
        atomic_write(page, content)
    invalidate_caches()
    print(f"wrote {page.relative_to(VAULT)}")
    if not raw_tags:
        print("untagged: no tags provided; report this in the session summary if no existing tag fits")
    if not body:
        print("body is empty: add the summary paragraphs above the Source line")
    if not args.url:
        print("no --url given: the Source line has no 'originally at' clause (fine for scans and archival documents)")
    issues = check_page(page, pending_archives={src.name} if RAW.resolve() in src.parents else None)
    report_issues(page, issues)


def cmd_promote(args) -> None:
    """Promote staged References pages from _Staging/references/ to References/."""
    if not STAGING_REFS.is_dir():
        die("no _Staging/references/ directory found")
    if args.all or not args.pages:
        staged = sorted(STAGING_REFS.glob("*.md"))
    else:
        staged = []
        for name in args.pages:
            stem = strip_md_suffix(Path(name).name)
            p = _find_case_insensitive_in_dir(STAGING_REFS, stem)
            if not p:
                die(f"staged reference not found: {name}")
            staged.append(p)
    if not staged:
        print("no staged references to promote")
        return
    dest_dir = VAULT / "References"
    dest_dir.mkdir(parents=True, exist_ok=True)
    for src in staged:
        dest = dest_dir / src.name
        if dest.exists() and not args.force:
            die(f"destination already exists: References/{src.name} (pass --force to overwrite)")
    promoted: list[Path] = []
    for src in staged:
        dest = dest_dir / src.name
        os.replace(src, dest)
        promoted.append(dest)
        print(f"promoted -> References/{dest.name}")
    invalidate_caches()
    ok = all(report_issues(p, check_page(p)) for p in promoted)
    names = ", ".join(p.stem for p in promoted)
    note = f"promoted {len(promoted)} staged References page(s): {names}".replace('"', "'")
    log_line = f'- [{now_stamp()}] PROMOTE pages={len(promoted)} note="{note}"'
    if not args.no_log:
        with file_lock(str(LOG.resolve())):
            append_log(log_line)
        print(f"log: {log_line}")
    if not args.no_index:
        refresh_memory_views()
    if not ok:
        raise SystemExit(1)


# ------------------------------------------------------------------ check
def _check_text(page: Path, text: str, pending_archives: set[str] | None = None) -> list[tuple[str, str]]:
    """Run stateless validation rules on markdown text for `page`."""
    issues: list[tuple[str, str]] = []
    if text.startswith("---"):
        issues.append(("ERROR", "starts with YAML frontmatter; vault pages must not"))
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    if first.startswith("# ") or first.startswith("##"):
        issues.append(("ERROR", "line 1 is a markdown heading, not an inline tag line"))
    elif not is_tag_line(first):
        if first.startswith("#"):
            bad = [t for t in line_tags(first) if t not in valid_tags()]
            if bad:
                issues.append(("ERROR", f"tag(s) not in use anywhere in the vault: {', '.join(bad)}"))
            else:
                issues.append(("WARN", "line 1 starts with '#' but is not a pure inline tag line"))
        else:
            issues.append(("WARN", "no inline tag line on line 1 (if no existing tag fits, report it)"))
    else:
        bad = [t for t in line_tags(first) if t not in valid_tags()]
        if bad:
            issues.append(("ERROR", f"tag(s) not in use anywhere in the vault: {', '.join(bad)}"))

    refs = re.findall(r"\[\^([^\]\s]+)\](?!:)", text)
    defs = re.findall(r"^\[\^([^\]\s]+)\]:", text, re.M)
    for r in sorted(set(refs) - set(defs)):
        issues.append(("ERROR", f"footnote [^{r}] used but never defined"))
    for d in sorted(set(defs) - set(refs)):
        issues.append(("WARN", f"footnote [^{d}] defined but not referenced"))

    # Duplicate footnote numbers or duplicate footnote targets
    def_counts = Counter(defs)
    for num, cnt in sorted(def_counts.items()):
        if cnt > 1:
            issues.append(("ERROR", f"duplicate footnote definition [^{num}] ({cnt}x)"))

    seen_targets: dict[str, str] = {}
    all_lines = text.splitlines()
    for idx, line in enumerate(all_lines):
        m = re.match(r"^\[\^([^\]\s]+)\]:\s*\[\[([^\]|]+)", line)
        if m:
            fnum, target = m.group(1), m.group(2).strip()
            tkey = strip_md_suffix(target).casefold()
            if tkey in seen_targets:
                issues.append(
                    ("ERROR", f"duplicate footnote target [[{target}]] (both [^{seen_targets[tkey]}] and [^{fnum}])")
                )
            else:
                seen_targets[tkey] = fnum
            if not resolve_page(target):
                staged = STAGING_REFS / (strip_md_suffix(target.split("/")[-1]) + ".md")
                where = (
                    "it is staged in _Staging/references but not promoted"
                    if staged.is_file() else "no such page exists"
                )
                issues.append(("ERROR", f"footnote cites [[{target}]] but {where}"))
        if re.match(r"^\[\^[^\]\s]+\]:", line) and idx > 0:
            prev = all_lines[idx - 1]
            if prev.strip() and not re.match(r"^\[\^[^\]\s]+\]:", prev):
                issues.append(("WARN", f"missing blank line before footnote definition on line {idx + 1}"))

    non_empty = [ln for ln in all_lines if ln.strip()]
    if defs and non_empty and not (re.match(r"^\[\^", non_empty[-1]) or non_empty[-1].startswith("Source:")):
        issues.append(("WARN", "footnote definitions are not at the end of the note"))

    att_idx = attachment_index()
    for target in re.findall(r"\[\[([^\]]+)\]\]", text):
        t = target.split("|")[0].split("#")[0].strip()
        if not t or t.startswith("^"):
            continue
        if ATTACHMENT_RE.search(t):
            norm_t = t.replace("\\", "/")
            if norm_t.startswith(("_Raw/", "_raw/")):
                continue
            if (VAULT / norm_t).exists() or norm_t.casefold() in att_idx or Path(norm_t).name.casefold() in att_idx:
                continue
            issues.append(("WARN", f"attachment not found: [[{t}]]"))
            continue
        if "/" in t:
            if t.startswith(("_Raw/", "_raw/")):
                continue
            if not resolve_page(t) and not (VAULT / t).exists():
                issues.append(("ERROR", f"broken link [[{t}]]"))
        elif not resolve_page(t):
            issues.append(("ERROR", f"broken link [[{t}]]"))

    if page.parent.name == "References":
        if not re.search(r"^Source:", text, re.M):
            issues.append(("ERROR", "References page without a 'Source:' line"))
        for m in re.finditer(r"\[\[(_Raw/_archived/[^\]|]+)", text):
            rel = m.group(1)
            fname = rel.split("/")[-1]
            if pending_archives and fname in pending_archives:
                continue
            if not (VAULT / rel).exists():
                issues.append(("WARN", f"source file not archived yet: {rel}"))
    return issues


def check_page(
    page: Path,
    *,
    diff_aware: bool = True,
    pending_archives: set[str] | None = None,
) -> list[tuple[str, str]]:
    """Validate `page`. When `diff_aware` is True and `page` is tracked by git,
    pre-existing issues present at HEAD are downgraded to PREEXISTING so owner
    read-only text never blocks an ingest."""
    text = read_text(page)
    current = _check_text(page, text, pending_archives=pending_archives)
    if not diff_aware:
        return current
    head_text = git_head_text(page)
    if head_text is None:
        return current
    baseline_msgs = {msg for _, msg in _check_text(page, head_text, pending_archives=pending_archives)}
    out: list[tuple[str, str]] = []
    for level, msg in current:
        if msg in baseline_msgs:
            out.append(("PREEXIST", msg))
        else:
            out.append((level, msg))
    return out


def report_issues(page: Path, issues: list[tuple[str, str]]) -> bool:
    rel = page.relative_to(VAULT) if VAULT in page.parents else page
    if not issues:
        print(f"OK      {rel}")
        return True
    for level, msg in issues:
        print(f"{level:<8} {rel}: {msg}")
    return not any(level == "ERROR" for level, _ in issues)


def cmd_check(args) -> None:
    ok = True
    for name in args.pages:
        page = resolve_page(name)
        if not page:
            print(f"ERROR    missing page: {name}")
            ok = False
            continue
        ok = report_issues(page, check_page(page, diff_aware=not args.all)) and ok
    raise SystemExit(0 if ok else 1)


# ------------------------------------------------------------ cited notes
def resolve_sources(pairs) -> list[tuple[str, str]]:
    """--source pairs -> [(References title, credit)], verified to exist."""
    out = []
    for title, credit in pairs:
        raw = title.strip().replace("\\", "/")
        if raw.lower().startswith("references/"):
            raw = raw.split("/", 1)[1]
        stem = strip_md_suffix(raw)
        found = _find_case_insensitive_in_dir(VAULT / "References", stem)
        if not found:
            staged = _find_case_insensitive_in_dir(STAGING_REFS, stem)
            hint = " (found in _Staging/references - promote it first)" if staged else ""
            die(f"no References page for '{title}' - run `ingest.py ref` first{hint}")
        out.append((found.stem, credit))
    return out


def defs_for(sources: list[tuple[str, str]]) -> list[str]:
    return [f"[^{i}]: [[References/{t}|{credit}]]" for i, (t, credit) in enumerate(sources, 1)]


def _uncited_paragraphs(body: str) -> list[int]:
    """Return 1-based indices of prose paragraphs in `body` lacking any [^n] citation."""
    uncited = []
    for idx, para in enumerate(re.split(r"\n\s*\n+", body.strip()), 1):
        p = para.strip()
        if not p or p.startswith("#") or p.startswith("Source:") or re.match(r"^\[\^", p):
            continue
        if not re.search(r"\[\^\d+\](?!:)", p):
            uncited.append(idx)
    return uncited


def _merge_note_text(
    old: str,
    text_arg: str,
    sources: list[tuple[str, str]],
    after: str | None = None,
) -> tuple[str, str, list[int]]:
    """Pure add-only merge helper. Returns (new_text, rendered_sentence, assigned_nums)."""
    old_lines = old.split("\n")

    # Map existing footnote definitions (case-insensitive References title -> number)
    existing_defs: dict[str, int] = {}
    for m in re.finditer(r"^\[\^(\d+)\]:\s*\[\[References/([^\]|]+)", old, re.M | re.I):
        existing_defs[strip_md_suffix(m.group(2).strip()).casefold()] = int(m.group(1))

    # Avoid colliding with BOTH existing definitions AND any dangling body refs
    used_nums = {int(n) for n in re.findall(r"\[\^(\d+)\]", old)}
    next_no = max(used_nums, default=0) + 1

    assigned_nums: list[int] = []
    new_defs_to_add: list[tuple[int, str, str]] = []
    for t, credit in sources:
        tkey = t.casefold()
        if tkey in existing_defs:
            num = existing_defs[tkey]
        else:
            num = next_no
            next_no += 1
            existing_defs[tkey] = num
            new_defs_to_add.append((num, t, credit))
        if num not in assigned_nums:
            assigned_nums.append(num)

    marker = "".join(f"[^{n}]" for n in assigned_nums)
    sentence = text_arg.replace("{{cite}}", marker).strip()
    if "{{cite}}" not in text_arg:
        sentence += marker

    # Locate footer (first footnote definition or Source: line)
    def_indices = [i for i, ln in enumerate(old_lines) if re.match(r"^\[\^[^\]]+\]:", ln)]
    src_indices = [i for i, ln in enumerate(old_lines) if ln.startswith("Source:")]
    footer_candidates = ([def_indices[0]] if def_indices else []) + ([src_indices[0]] if src_indices else [])
    footer_start = min(footer_candidates) if footer_candidates else len(old_lines)

    if after:
        anchor = next(
            (i for i in range(footer_start) if after.lower() in old_lines[i].lower()),
            None,
        )
        if anchor is None:
            die(f"anchor text not found in prose: {after!r}")
        insert_at = anchor + 1
    else:
        insert_at = footer_start
        while insert_at > 0 and not old_lines[insert_at - 1].strip():
            insert_at -= 1

    new_lines = old_lines[:insert_at] + ["", sentence] + old_lines[insert_at:]

    # Insert new footnote definitions (re-scanning new_lines fresh — no brittle +2 math)
    if new_defs_to_add:
        def_strs = [f"[^{n}]: [[References/{t}|{credit}]]" for n, t, credit in new_defs_to_add]
        cur_defs = [i for i, ln in enumerate(new_lines) if re.match(r"^\[\^[^\]]+\]:", ln)]
        cur_srcs = [i for i, ln in enumerate(new_lines) if ln.startswith("Source:")]

        if cur_defs:
            last_def = max(cur_defs)
            spaced = (
                len(cur_defs) >= 2
                and cur_defs[-1] - cur_defs[-2] == 2
                and not new_lines[cur_defs[-1] - 1].strip()
            )
            block: list[str] = []
            for d in def_strs:
                if spaced:
                    block.append("")
                block.append(d)
            ins = last_def + 1
            if ins < len(new_lines) and new_lines[ins].startswith("Source:"):
                block.append("")
            new_lines[ins:ins] = block
        elif cur_srcs:
            src_at = cur_srcs[0]
            at = src_at
            while at > 0 and not new_lines[at - 1].strip():
                at -= 1
            block = ["", *def_strs]
            if at == src_at:
                block.append("")
            new_lines[at:at] = block
        else:
            last_content = max((i for i, ln in enumerate(new_lines) if ln.strip()), default=-1)
            new_lines[last_content + 1:last_content + 1] = ["", *def_strs]

    # Strict add-only invariant: every original line must appear in exact original order
    it = iter(new_lines)
    if not all(any(line == x for x in it) for line in old_lines):
        die("add-only check failed; note left untouched")

    return "\n".join(new_lines), sentence, assigned_nums


def cmd_note(args) -> None:
    if args.command2 == "new":
        raw_name = args.name.strip().replace("\\", "/")
        if "/" in raw_name:
            parts = raw_name.split("/")
            cat = CAT_MAP.get(parts[0].lower(), parts[0])
            stem = sanitize_title(parts[-1])
            page = VAULT / cat / Path(*parts[1:-1], stem + ".md")
        else:
            stem = sanitize_title(raw_name)
            page = VAULT / (stem + ".md")
        assert_writable_page(page)
        existing = resolve_page(str(page.relative_to(VAULT)))
        if page.exists() or (existing and existing.parent == page.parent):
            die(f"{(existing or page).name} already exists - use `note add` to merge into it")

        tags = line_tags(args.tags or "")
        bad = [t for t in tags if t not in valid_tags()]
        if bad:
            die(f"tag(s) not in use anywhere in the vault: {', '.join(bad)}")
        sources = resolve_sources(args.source)
        body = sys.stdin.read() if args.body == "-" else Path(args.body).read_text(encoding="utf-8")
        body = _strip_frontmatter_and_tagline(body)
        if not body:
            die("body is empty")

        used = {int(n) for n in re.findall(r"\[\^(\d+)\](?!:)", body)}
        if not used:
            die("body contains no footnote citations ([^1], etc.) - every claim must cite its source")
        missing = sorted(n for n in used if n < 1 or n > len(sources))
        if missing:
            die(f"body cites [^{missing[0]}] but only {len(sources)} --source pair(s) given")

        parts: list[str] = []
        if tags:
            parts.append(" ".join("#" + t for t in tags) + " ")
        parts.append(body)
        parts.append("\n".join(defs_for(sources)))
        content = "\n\n".join(parts) + "\n"
        with file_lock(str(page.resolve())):
            atomic_write(page, content)
        invalidate_caches()
        print(f"wrote {page.relative_to(VAULT)} ({len(used)} source marker(s), {len(sources)} source(s))")
        if not tags:
            print("untagged: no tags provided; report this in the session summary if no existing tag fits")
        uncited = _uncited_paragraphs(body)
        if uncited:
            print(f"WARN     {page.relative_to(VAULT)}: uncited prose paragraph(s) {uncited} - cite every claim")
    else:
        page = resolve_page(args.name)
        if not page:
            die(f"no note named '{args.name}' - use `note new` to create it")
        assert_writable_page(page)
        sources = resolve_sources(args.source)
        with file_lock(str(page.resolve())):
            old = read_text(page)
            new, sentence, assigned = _merge_note_text(old, args.text, sources, after=args.after)
            atomic_write(page, new)
        marker = "".join(f"[^{n}]" for n in assigned)
        print(f"merged into {page.relative_to(VAULT)} as {marker}: {sentence[:90]}")
    issues = check_page(page)
    report_issues(page, issues)


# ------------------------------------------------------------------- lint
def lint(rows_filter: list[Path] | None) -> tuple[bool, list[tuple[str, str, str]], str]:
    """Run obsidian-wiki lint and classify. Returns (ok, actionable_rows, error_msg).
    Note: obsidian-wiki lint exits 1 whenever raw findings exist (expected on a large vault
    due to missing_frontmatter and root-note links), so parse JSON before treating
    non-zero exit as a tool failure."""
    p = run(["obsidian-wiki", "lint", ".", "--json"], cwd=HERE, check=False)
    try:
        data = json.loads(p.stdout)
        broken = data.get("findings", data).get("broken_links")
        if not isinstance(broken, list):
            return False, [], "obsidian-wiki lint JSON missing broken_links list"
    except (ValueError, AttributeError) as exc:
        err = (p.stderr or p.stdout or f"exit {p.returncode}").strip()[:300]
        return False, [], f"obsidian-wiki lint failed (exit {p.returncode}): {err or exc}"

    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import classify_lint as cl
    roots, cats = cl.load_root_index(VAULT), cl.load_category_index(VAULT)
    want = None if rows_filter is None else {cl.normalize(q.stem) for q in rows_filter}
    rows = []
    for item in broken:
        page, target = item.get("page", "?"), item.get("target", "")
        stem = page.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".md")
        if want is not None and cl.normalize(stem) not in want:
            continue
        cls = cl.classify(target, roots, cats, vault=VAULT)
        if cls in ("REAL_BREAK", "AMBIGUOUS"):
            rows.append((cls, page, target))
    return True, rows, ""


def cmd_lint(args) -> None:
    pages = None
    if args.page:
        pages = []
        for n in args.page:
            resolved = resolve_page(n)
            if not resolved:
                die(f"page not found: {n}")
            pages.append(resolved)
    ok, rows, err = lint(pages)
    if not ok:
        die(err)
    if not rows:
        print("no actionable broken links")
        return
    for cls, page, target in rows:
        print(f"{cls:<12} {page} -> [[{target}]]")
    print(f"actionable: {len(rows)}")
    raise SystemExit(1)


# ---------------------------------------------------------------- finish
def archive(path: Path) -> Path:
    resolved = path.resolve()
    if RAW.resolve() in resolved.parents and ARCHIVE.resolve() not in resolved.parents:
        ARCHIVE.mkdir(exist_ok=True)
        dest = ARCHIVE / resolved.name
        if dest.exists() and sha256(dest) != sha256(resolved):
            die(
                f"archive collision: {dest.relative_to(VAULT)} already exists with different content; "
                "rename the new source file before archiving so References Source: links stay accurate"
            )
        os.replace(resolved, dest)
        # Clean up empty parent dirs created by --unpack inside _Raw/
        parent = resolved.parent
        while parent != RAW.resolve() and RAW.resolve() in parent.parents:
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
        return dest
    return resolved


def append_log(line: str) -> None:
    if not LOG.exists():
        atomic_write(LOG, line + "\n")
        return
    lines = LOG.read_text(encoding="utf-8").split("\n")
    last = max((i for i, ln in enumerate(lines) if ln.startswith("- [")), default=len(lines) - 1)
    lines[last + 1:last + 1] = [line]
    atomic_write(LOG, "\n".join(lines))


def refresh_memory_views() -> bool:
    """Refresh .wiki/index.md and .wiki/hot.md via obsidian-wiki."""
    ok = True
    cmds = (
        ("index", ["obsidian-wiki", "memory", "index", "."]),
        ("hot", ["obsidian-wiki", "memory", "hot", ".", "--max-words", "1500"]),
    )
    for label, cmd in cmds:
        p = run(cmd, cwd=HERE, check=False)
        if p.returncode != 0:
            err = (p.stderr or p.stdout or f"exit {p.returncode}").strip()[:200]
            print(f"warn: obsidian-wiki memory {label} failed: {err}")
            ok = False
        else:
            print(f"refreshed: memory {label}")
    return ok


def attribute_pages_to_sources(sources: list[Path], pages: list[Path]) -> dict[Path, list[Path]]:
    """Map each source to only the pages produced/cited from it (prevents manifest cross-contamination)."""
    if len(sources) == 1:
        return {sources[0]: list(pages)}

    ref_pages = [p for p in pages if p.parent.name == "References"]
    other_pages = [p for p in pages if p.parent.name != "References"]
    page_texts = {p: read_text(p) for p in pages}

    mapping: dict[Path, list[Path]] = {s: [] for s in sources}
    for s in sources:
        matched_refs = [rp for rp in ref_pages if s.name in page_texts[rp]]
        mapping[s].extend(matched_refs)
        for op in other_pages:
            txt_cf = page_texts[op].casefold()
            if any(f"[[references/{rp.stem.casefold()}" in txt_cf for rp in matched_refs):
                mapping[s].append(op)
    return mapping


def cmd_finish(args) -> None:
    # 1. Pre-validate ALL sources and ALL pages before mutating anything
    resolved_sources: list[Path] = []
    for item in args.sources:
        p = resolve_source(item)
        if not p.is_file():
            die(f"source is not a file: {p}")
        if p not in resolved_sources:
            resolved_sources.append(p)

    pages: list[Path] = []
    seen_pages: set[Path] = set()
    for name in args.pages:
        page = resolve_page(name)
        if not page:
            die(f"page not found: {name}")
        rp = page.resolve()
        if rp not in seen_pages:
            seen_pages.add(rp)
            pages.append(page)

    pending_names = {s.name for s in resolved_sources if RAW.resolve() in s.parents}
    ok = all(report_issues(p, check_page(p, pending_archives=pending_names)) for p in pages)
    if not ok and not args.force:
        die("fix the errors above, or pass --force to finish anyway")

    # 2. Attribute pages per source BEFORE archiving (multi-source contamination guard)
    if len(resolved_sources) > 1 and pages and not args.shared_pages:
        per_source = attribute_pages_to_sources(resolved_sources, pages)
        unmatched = [s.name for s, ps in per_source.items() if not ps]
        if unmatched:
            die(
                f"multi-source finish could not attribute pages to: {', '.join(unmatched)}. "
                "Run `finish` once per source (recommended), or pass --shared-pages for a multi-file bundle."
            )
    else:
        per_source = {s: list(pages) for s in resolved_sources}

    # 3. Archive sources and update manifest
    moved: list[tuple[Path, Path]] = []
    with file_lock(str(MANIFEST.resolve())):
        for src in resolved_sources:
            dest = archive(src)
            moved.append((src, dest))
            if RAW.resolve() in dest.parents:
                key = f"_raw/_archived/{dest.name}"
                file_arg = key
            else:
                key = f"agent:{dest.name}"
                file_arg = str(dest)
            cmd = ["obsidian-wiki", "cache-update", ".", file_arg, "--key", key]
            src_pages = per_source[src]
            if src_pages:
                cmd += ["--pages"] + [manifest_page_path(p) for p in src_pages]
            run(cmd, cwd=HERE)
            print(f"manifest: {key} ({len(src_pages)} page(s))")

    # 4. Compute created/updated counts and append log
    created = args.created
    if created is None:
        p = run(["git", "status", "--short", "--"] + [str(q) for q in pages], cwd=VAULT, check=False)
        created = sum(1 for ln in p.stdout.splitlines() if ln[:2] in ("??", "A "))
    updated = args.updated if args.updated is not None else max(0, len(pages) - created)

    source_labels = [
        f"_raw/_archived/{d.name}" if RAW.resolve() in d.parents else str(d)
        for _, d in moved
    ]
    source_str = " + ".join(source_labels).replace('"', "'")
    safe_note = args.note.replace('"', "'")
    log_line = (
        f'- [{now_stamp()}] INGEST source="{source_str}" pages_created={created} '
        f'pages_updated={updated} mode={args.mode}' + (f' note="{safe_note}"' if safe_note else "")
    )
    if not args.no_log:
        with file_lock(str(LOG.resolve())):
            append_log(log_line)
        print(f"log: {log_line}")

    archived_labels = [
        str(d.relative_to(VAULT)) if VAULT.resolve() in d.parents else str(d)
        for _, d in moved
    ]
    print(f"archived: {', '.join(archived_labels)}")

    # 5. Refresh index.md / hot.md and run broken-link classifier
    if not args.no_index:
        refresh_memory_views()

    lint_ok, rows, lint_err = lint(pages)
    if not lint_ok:
        print(f"warn: {lint_err}")
    else:
        print(f"lint: {len(rows)} actionable broken link(s) on category pages in this ingest")
        for cls, page, target in rows:
            print(f"  {cls:<12} {page} -> [[{target}]]")

    budget = len(pages)
    print(
        f"REPORT: {len(pages)} page(s) touched ({created} created, {updated} updated)"
        + (" - over the 15-page budget; recorded via --note" if budget > 15 and args.note else "")
        + f"; git dirty files now: {git_dirty_count()}"
    )
    if budget > 15 and not args.note:
        print("warn: over the 15-page budget without a --note; add the overrun to the log line")


# ------------------------------------------------------------- wikipedia
def alias_suggestions(text: str, limit: int = 25) -> list[tuple[str, int, list[str]]]:
    """Short mentions ('Yale', 'Globex') outside existing [[...]] links that match
    the first/last word of an unlinked multi-word root-note title."""
    by_word: dict[str, set[str]] = defaultdict(set)
    all_titles = set(root_stems())
    for t in all_titles:
        ws = WORD.findall(t)
        if len(ws) >= 2:
            by_word[ws[0]].add(t)
            by_word[ws[-1]].add(t)
    plain = re.sub(r"\[\[[^\]]+\]\]", " ", text)
    plain = re.sub(r"https?://\S+", " ", plain)
    counts: Counter = Counter()
    for m in WORD.finditer(plain):
        w = m.group()
        if w[:1].isupper() and w in by_word and w not in all_titles:
            counts[w] += 1
    out = []
    for w, c in counts.most_common():
        cands = sorted(t for t in by_word[w] if f"[[{t}]]" not in text and f"[[{t}|" not in text)
        if 1 <= len(cands) <= 3:
            out.append((w, c, cands))
        if len(out) >= limit:
            break
    return out


def cmd_wiki(args) -> None:
    wiki2md_script = Path(WIKI2MD) / "wiki2md.py"
    linker_script = Path(WIKI2MD) / "wiki2md_link.py"
    if not wiki2md_script.is_file():
        die(f"wiki2md not available at {wiki2md_script} (check out wiki2md and set WIKI2MD_DIR)")

    raw = args.article.strip()
    if raw.lower().startswith("http"):
        m = re.match(r"https?://en\.wikipedia\.org/wiki/([^?#]+)", raw)
        if not m:
            die("not an en.wikipedia.org URL: save the page into _Raw/ and run `ingest.py pre _Raw/<file>`")
        title = urllib.parse.unquote(m.group(1)).replace("_", " ")
    else:
        title = raw.replace("_", " ")

    print(f"git dirty files before this ingest: {git_dirty_count()}")
    # Never allow overwriting an existing root note
    existing = resolve_page(title)
    if existing and existing.parent == VAULT.resolve():
        die(
            f"'{existing.stem}' already exists and will not be overwritten: ask the owner whether "
            "to merge into it (add-only) or pick another article",
            2,
        )

    def _run_wiki(out_dir: Path) -> None:
        cmd = [sys.executable, str(wiki2md_script), title, "--output-dir", str(out_dir)]
        if args.summary:
            cmd.append("-s")
        p = run(cmd, check=False)
        print(p.stdout.strip())
        if p.returncode == 2:
            die(
                f"'{title}' already exists and was not overwritten: ask the owner whether to merge "
                "into it (add-only) or pick another article",
                2,
            )
        if p.returncode != 0:
            die(f"fetch failed: {p.stderr.strip()}", p.returncode)
        m = re.search(r"^Saved: (.+)$", p.stdout, re.M)
        if not m:
            die("wiki2md did not report a 'Saved: <path>' line")
        page = Path(m.group(1).strip())
        url_m = re.search(r"^URL: (.+)$", p.stdout, re.M)
        url = url_m.group(1).strip() if url_m else "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")
        print(f"verify: saved title is '{page.stem}' - confirm it is the article the owner meant")
        if linker_script.is_file():
            link = run(
                [sys.executable, str(linker_script), str(page), str(VAULT)]
                + (["--dry-run"] if args.dry_run else []),
                check=False,
            )
            if link.returncode != 0:
                print(f"warn: linker failed (exit {link.returncode}): {link.stderr.strip()[:200]}")
            else:
                print("linker:", link.stdout.strip().replace("\n", " | "))
        text = read_text(page)
        if not args.dry_run:
            if not re.search(r"^Source: Wikipedia", text, re.M):
                text = text.rstrip("\n") + f'\n\nSource: Wikipedia, "{page.stem}" (accessed {today()}), {url}\n'
                atomic_write(page, text)
                print(f"source line added -> {url}")
            invalidate_caches()
        for w, c, cands in alias_suggestions(text):
            print(f"  link by hand: {w} ({c}x) -> " + " / ".join(f"[[{t}|{w}]]" for t in cands))
        ranked = sorted(scan(text, root_stems()).items(), key=lambda kv: -kv[1][0])[:40]
        tags = suggested_tags([t for t, _ in ranked], valid_tags())
        print("suggested tags: " + (" ".join("#" + t for t, _ in tags) or "none - pick from Categories/"))
        if not args.dry_run:
            if not is_tag_line(first_line(page)):
                print(f"TODO: add a tag line as line 1 of {page.name}")
            report_issues(page, check_page(page))
        else:
            print("(dry-run: nothing was written to the vault)")

    if args.dry_run:
        CACHE.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(CACHE), prefix="wiki-dry-") as tmp:
            _run_wiki(Path(tmp))
    else:
        _run_wiki(VAULT)


# ------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(
        prog="ingest.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("pre", help="pre-flight for sources: status, text, merge targets, tags")
    p.add_argument("sources", nargs="+", help="files, or directories (searched recursively)")
    p.add_argument("--top", type=int, default=40, help="merge targets to show (default 40)")
    p.add_argument("--show", type=int, default=0, help="print the first N characters of the text")
    p.add_argument("--json", action="store_true")
    p.add_argument("--unpack", action="store_true", help="extract zip/tar archives into _Raw/<name>/ first")
    p.set_defaults(func=cmd_pre)

    p = sub.add_parser("ref", help="write the References/ summary page for a source")
    p.add_argument("source")
    p.add_argument("--title", help="page title (default: guessed from the file)")
    p.add_argument("--tags", default="", help='inline tags, e.g. "#finance #policy" (omit if none fit)')
    p.add_argument("--url", help="original public URL, if any")
    p.add_argument("--captured", default=today())
    p.add_argument("--body", help="file with the summary prose ('-' for stdin); omit to fill in later")
    p.add_argument("--stage", action="store_true", help="write to _Staging/references/ instead of References/")
    p.add_argument("--force", action="store_true", help="overwrite an existing References page")
    p.set_defaults(func=cmd_ref)

    p = sub.add_parser("promote", help="promote staged _Staging/references/ pages into References/")
    p.add_argument("pages", nargs="*", help="staged page names (omit or pass --all for all)")
    p.add_argument("--all", action="store_true", help="promote every staged reference")
    p.add_argument("--force", action="store_true", help="overwrite existing References page")
    p.add_argument("--no-log", action="store_true")
    p.add_argument("--no-index", action="store_true")
    p.set_defaults(func=cmd_promote)

    p = sub.add_parser("note", help="create or merge a cited root note")
    n = p.add_subparsers(dest="command2", required=True)
    q = n.add_parser("new", help="new root note: tag line + body + footnote definitions")
    q.add_argument("name", help="note name, e.g. 'Cami Clark'")
    q.add_argument("--tags", default="", help='inline tags, e.g. "#govt-official" (omit if none fit)')
    q.add_argument(
        "--source", action="append", nargs=2, metavar=("REF_TITLE", "CREDIT"), required=True,
        help='References page title and its credit, e.g. "X" \'Reuters, "X" (2026-12-04)\'',
    )
    q.add_argument(
        "--body", required=True,
        help="file with the prose ('-' for stdin); cite with [^1], [^2] in --source order",
    )
    q.set_defaults(func=cmd_note, after=None, text=None)
    q = n.add_parser("add", help="merge one cited sentence into an existing note (add-only)")
    q.add_argument("name", help="existing note name")
    q.add_argument("text", help="sentence to add; {{cite}} marks where the footnote goes")
    q.add_argument("--source", action="append", nargs=2, metavar=("REF_TITLE", "CREDIT"), required=True)
    q.add_argument("--after", help="insert after the paragraph containing this text")
    q.set_defaults(func=cmd_note, body=None)

    p = sub.add_parser("wiki", help="save a Wikipedia article: fetch, link, source line")
    p.add_argument("article", help="en.wikipedia.org URL or article title")
    p.add_argument("-s", "--summary", action="store_true", help="intro only")
    p.add_argument("--dry-run", action="store_true", help="preview links in temp dir; write nothing to vault")
    p.set_defaults(func=cmd_wiki)

    p = sub.add_parser("check", help="validate pages (diff-aware for tracked notes)")
    p.add_argument("pages", nargs="+")
    p.add_argument("--all", action="store_true", help="report pre-existing owner issues as errors too")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("finish", help="archive, manifest, log, index/hot, lint, report")
    p.add_argument("sources", nargs="+")
    p.add_argument("--pages", nargs="*", default=[], help="every page created or updated")
    p.add_argument("--created", type=int, help="default: counted from git (untracked/staged = created)")
    p.add_argument("--updated", type=int)
    p.add_argument("--mode", default="raw", choices=["raw", "append", "reingest"])
    p.add_argument("--note", default="")
    p.add_argument("--shared-pages", action="store_true", help="attach all --pages to every source (for multi-file bundles)")
    p.add_argument("--no-log", action="store_true")
    p.add_argument("--no-index", action="store_true", help="skip obsidian-wiki memory index/hot refresh")
    p.add_argument("--force", action="store_true", help="finish even if page checks report errors")
    p.set_defaults(func=cmd_finish)

    p = sub.add_parser("lint", help="broken-link classifier")
    p.add_argument("--page", nargs="*", default=[], help="only these pages")
    p.set_defaults(func=cmd_lint)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
