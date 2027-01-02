"""
Marginalia — app.py  v1.8.59.0102-0443
Flask backend for the Marginalia research instrument.

Run via bootstrap.command or: python app.py
All API keys loaded from setup.env — edit that file, never touch this one.

Architecture: canonical markdown files with YAML frontmatter as the single
source of truth for every reference.  No database — the researcher owns their
files and can read, edit, grep, or git-diff them with any tool.  Flask serves
the API; the JS frontend is a single-page app in index.html + app.js.

Key subsystems:
  - Reference CRUD: write_canonical_reference(), read_all_references()
  - Import pipeline: parse_csv_import(), parse_bibtex_import(), parse_ris_import()
  - Export pipeline: export_bibtex(), export_csl_json() — three-phase with per-record errors
  - Audit engine: _audit_ref() with severity levels and persistent flags
  - Session management: session lifecycle, model calls, cost tracking
  - Research Onion: method-layer tagging per reference

The version history is kept privately, not in this file.
"""

import os
import io
import re
import csv
import json
import uuid
import unicodedata
import threading
import time
import webbrowser
from pathlib import Path
from datetime import datetime, timezone

from flask import Flask, request, jsonify, render_template, send_from_directory, Response, stream_with_context, g as _flask_g
from dotenv import load_dotenv

# ─── Paths ────────────────────────────────────────────────────────────────────
from utils.paths import (
    APP_ROOT, CANONICAL_DIR, REFERENCES_DIR, SESSIONS_DIR,
    CAPTURES_DIR, EXPORTS_DIR, PROJECTS_DIR, WRITING_DIR, SETTINGS_PATH, BROADCAST_URL
)

# ─── Bootstrap — load setup.env (visible), fall back to .env (legacy) ────────
setup_env = APP_ROOT / "setup.env"
dot_env   = APP_ROOT / ".env"
if setup_env.exists():
    load_dotenv(setup_env)
elif dot_env.exists():
    load_dotenv(dot_env)

KEYS = {
    "gemini":     os.getenv("GOOGLE_API_KEY"),
    "anthropic":  os.getenv("ANTHROPIC_API_KEY"),
    "openai":     os.getenv("OPENAI_API_KEY"),
}

OLLAMA_BASE = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434")

# Research PDF folder — configurable in setup.env, defaults to ~/Documents/Research/PDFs/
_research_pdf_path = os.getenv("RESEARCH_PDF_PATH", "")
RESEARCH_PDF_DIR = Path(_research_pdf_path).expanduser() if _research_pdf_path else Path.home() / "Documents" / "Research" / "PDFs"

# Backup folder — configurable in setup.env as MARGINALIA_BACKUP_PATH.
# Defaults to ~/Documents/Marginalia Backups/ if not set.
# Primary safety net -- always local, always succeeds, no auth, no network.
# Git is developer-only, opt-in, secondary. Set MARGINALIA_GIT_ENABLED=true in setup.env.
_backup_path = os.getenv("MARGINALIA_BACKUP_PATH", "")
BACKUP_DIR = Path(_backup_path).expanduser() if _backup_path else Path.home() / "Documents" / "Marginalia Backups"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)
GIT_ENABLED = os.getenv("MARGINALIA_GIT_ENABLED", "").lower() == "true"

# If OLLAMA_MODELS_PATH is set in setup.env, inject it into the environment
# so Ollama finds models on external drives (e.g. Vault SSD on Mac Mini)
_ollama_models_path = os.getenv("OLLAMA_MODELS_PATH", "")
if _ollama_models_path:
    os.environ["OLLAMA_MODELS"] = _ollama_models_path

for d in [REFERENCES_DIR, SESSIONS_DIR, CAPTURES_DIR, EXPORTS_DIR, PROJECTS_DIR, WRITING_DIR, APP_ROOT / "db", APP_ROOT / "canonical" / "notes"]:
    d.mkdir(parents=True, exist_ok=True)

NOTES_DIR = APP_ROOT / "canonical" / "notes"

# Edit-history sidecar (v1.8.21). Prior values of long reference sections
# (annotation, notes, connections, argument connection, abstract) are written
# here, one file per edit, so the record of how a reading changed survives
# without bloating the reference files. Append-only: nothing in the app
# deletes from this folder. Outside REFERENCES_DIR on purpose, so the
# references/*.md glob never mistakes a history file for a reference.
HISTORY_DIR = CANONICAL_DIR / "history"
HISTORY_DIR.mkdir(parents=True, exist_ok=True)

# Trash (v1.8.22). Deleting a reference or a note moves it here instead of
# unlinking it; restore moves it back; only an explicit "empty" removes it
# for good. Outside REFERENCES_DIR / NOTES_DIR, so nothing in the trash is
# read as live data. Name: <UTC timestamp>__<original filename>.
# Attachments (v1.8.23): originals of scanned/multimodal ingests (notebook
# PDFs, photos). Kept so every transcript can be checked against its page.
# Never in git (canonical/ and *.pdf are gitignored); backed up by the
# snapshot/delta zips and the live mirror.
ATTACH_DIR = CANONICAL_DIR / "attachments"
ATTACH_DIR.mkdir(parents=True, exist_ok=True)

# PhDuffins (v1.8.40): the researcher's own terms, one file each. Private like
# everything in canonical/. seeds: phduffins
PHDUFFINS_DIR = CANONICAL_DIR / "phduffins"
PHDUFFINS_DIR.mkdir(parents=True, exist_ok=True)
# v1.8.40: the general researcher context. It was kept in settings.json, which
# travels with the public repo; it belongs with the private data.
PROFILE_DIR = CANONICAL_DIR / "profile"
PROFILE_DIR.mkdir(parents=True, exist_ok=True)

TRASH_DIR = CANONICAL_DIR / "trash"
_TRASH_KINDS = {"references": None, "notes": None}   # filled after NOTES_DIR is known
for _k in _TRASH_KINDS:
    (TRASH_DIR / _k).mkdir(parents=True, exist_ok=True)

# ─── Version ──────────────────────────────────────────────────────────────────
APP_VERSION = "1.8.59.0102-0443"

def _unquote_fm(v: str) -> str:
    """Strip surrounding double-quotes from a YAML frontmatter value if present.
    Older BibTeX/RIS importers stored values as: journal: "Teaching in Higher Education"
    """
    s = v.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s[1:-1]
    return s


def _strip_latex(s: str) -> str:
    """Convert common BibTeX/LaTeX accent escapes to their base letter.

    BibTeX encodes accented characters as e.g. {\\\"o} or \\\"{o} for o-umlaut,
    {\\^o} for o-circumflex, {\\'e} for e-acute, {\\c{c}} for c-cedilla, etc.
    This function strips the escape markup and keeps the base letter so that
    'C{\\^o}t{\\'e}' becomes 'Cote' — suitable for cite keys and filenames.
    Must run BEFORE _ascii_slug() so the base letter survives NFKD folding.
    """
    import re
    # First pass: {\cmd{X}} or {\cmd X} -> X  (e.g. {\"{o}} -> o, {\^o} -> o)
    s = re.sub(r'\{\\[a-zA-Z`\'^"~=.]{1,2}\{([^}])\}\}', r'\1', s)
    s = re.sub(r'\{\\[a-zA-Z`\'^"~=.]{1,2}\s*([a-zA-Z])\}', r'\1', s)
    # Second pass: \cmd{X} without outer braces (e.g. \"{o} -> o)
    s = re.sub(r'\\[a-zA-Z`\'^"~=.]{1,2}\{([^}])\}', r'\1', s)
    s = re.sub(r'\\[a-zA-Z`\'^"~=.]{1,2}\s+([a-zA-Z])', r'\1', s)
    # Drop any remaining stray braces
    s = s.replace('{', '').replace('}', '')
    return s


def _ascii_slug(s: str) -> str:
    """Fold Unicode to closest ASCII equivalent for cite keys and filenames.

    Zettlr and most BibTeX toolchains choke on non-ASCII in cite keys.
    NFKD decomposes accented chars (e.g. o-circumflex -> o + combining accent),
    then .encode('ascii', 'ignore') drops the combining marks.
    Author display names keep full Unicode -- this only touches slugs.

    For strings that may contain BibTeX/LaTeX escapes, call _strip_latex()
    first -- NFKD cannot decompose a backslash-brace sequence.
    """
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode()


# ─── App ──────────────────────────────────────────────────────────────────────
app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

# ─── Token tracking ───────────────────────────────────────────────────────────
anthropic_tokens = {"input": 0, "output": 0}
_tokens_lock = threading.Lock()

def estimate_anthropic_cost(input_tokens: int, output_tokens: int) -> float:
    return (input_tokens / 1_000_000 * 0.80) + (output_tokens / 1_000_000 * 4.00)

# ─── Settings ─────────────────────────────────────────────────────────────────
def load_settings():
    if SETTINGS_PATH.exists():
        return json.loads(SETTINGS_PATH.read_text())
    return {}

def _write_whole(path, data: bytes):
    """Replace a file in one step: readers see the old or the new, never half.
    Also works when iCloud has removed the local copy of the old file, which
    a background process can't open (v1.8.39)."""
    path = Path(path)
    tmp = path.parent / f".{uuid.uuid4().hex[:10]}.tmp"
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


_SETTINGS_LOCK = threading.RLock()


def save_settings(data):
    with _SETTINGS_LOCK:
        _write_whole(SETTINGS_PATH, json.dumps(data, indent=2).encode("utf-8"))


def update_settings(changes: dict) -> dict:
    """Change only these keys (v1.8.39). Every prompt used to read the whole
    file and write it all back, so two writes close together could undo each
    other; the researcher context was one of the things that went."""
    with _SETTINGS_LOCK:
        st = load_settings() or {}
        st.update(changes)
        save_settings(st)
        return st


def _general_context() -> str:
    """The general researcher context (private file since v1.8.40)."""
    fp = PROFILE_DIR / "researcher_context.md"
    try:
        if fp.is_file():
            return fp.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return str((load_settings() or {}).get("researcher_context") or "").strip()


def _set_general_context(text: str):
    """Write the private file first, then drop any copy in settings.json."""
    _write_whole(PROFILE_DIR / "researcher_context.md", (str(text or "").strip() + "\n").encode("utf-8"))
    with _SETTINGS_LOCK:
        st = load_settings() or {}
        if "researcher_context" in st:
            st.pop("researcher_context")
            save_settings(st)


def _move_context_out_of_settings():
    """Once, at start: v1.8.39 and earlier kept it in the public settings file."""
    try:
        old = (load_settings() or {}).get("researcher_context")
        if old is None:
            return
        fp = PROFILE_DIR / "researcher_context.md"
        _set_general_context(_general_context() if fp.is_file() else str(old))
    except Exception as e:
        print(f"researcher context stays in settings.json: {e}")


def _export_includes_secondary() -> bool:
    """v1.8.23: secondary citations stay out of BibTeX/CSL exports unless
    the researcher turns this on (APA: cite only what you read)."""
    try:
        return bool(load_settings().get("export_secondary", False))
    except Exception:
        return False


def _is_secondary(ref: dict) -> bool:
    return str(ref.get("secondary_citation") or "").strip().lower() == "true"

# ─── Canonical file helpers ───────────────────────────────────────────────────
# ─── Imported notes (v1.8.36) ─────────────────────────────────────────────────
# Note text that arrives in an import file (BibTeX note, RIS N1, a CSV notes
# column) is not the researcher's words and not model text. It gets its own
# section, stamped with the file and date, instead of landing in Your Notes
# (hidden behind a comment until 1.8.36), Annotation (CSV) or Argument
# Connection (RIS). 
_IMPORT_BOILERPLATE = re.compile(
    r"^\s*(export date|cited by|correspondence address|language of original document|"
    r"funding (details|text)|references?:|source:\s*(scopus|web of science)|document type|"
    r"publication stage|art\. no\.|chemicals/cas|tradenames|manufacturers|coden|pubmed id|"
    r"abbreviated source title|accession number)\b[^\n]*$", re.I | re.M)


def _clean_imported_note(text: str) -> str:
    """Imported note text without HTML or database boilerplate; "" if nothing is left."""
    t = str(text or "")
    t = re.sub(r"(?i)<\s*(br|/p|/div|/li)\s*/?>", "\n", t)
    t = re.sub(r"<[^>]{0,300}>", "", t)
    t = _decode_entities(t)
    t = re.sub(r"^<!--.*?-->\s*", "", t.strip(), flags=re.S)
    # Scopus packs several boilerplate items on one line, split by "; Label:"
    t = re.sub(r"(?<=[;.])\s*(?=(?:Export Date|Cited By|Correspondence Address|Language of Original Document|Document Type|Publication Stage|Source)\s*:)", "\n", t, flags=re.I)
    lines = [ln.rstrip().rstrip(";").rstrip() for ln in t.splitlines()]
    keep = [ln for ln in lines if not _IMPORT_BOILERPLATE.match(ln)]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip(" ;\n")
    # v1.8.36 audit: a line starting "## " would end the section and could
    # forge another one (a Connections line from an import file)
    out = re.sub(r"(?m)^(\s*)#", r"\1\\#", out)
    return out[:20000]


def _imported_block(text: str, source: str) -> str:
    """One stamped block for the Imported notes section."""
    src = re.sub(r"[\r\n\[\]]+", " ", str(source or "import")).strip()[:120] or "import"
    body = re.sub(r"(?m)^(\s*)#", r"\1\\#", text.strip())
    return f"[from {src}, {datetime.now(timezone.utc).strftime('%Y-%m-%d')}]\n{body}"


def write_canonical_reference(data: dict) -> Path:
    """
    Write a reference as a plain markdown file with YAML frontmatter.

    Why markdown, not a database:
    - Human-readable and editable with any text editor
    - Researcher owns the files — not locked to Marginalia
    - Works with Obsidian, VS Code, git diff, grep
    - Survives software rot: markdown will be readable in 20 years
    - The instrument is a guest in the researcher's files, not the landlord

    File naming: LastName_Year_slug.md
    The slug is derived from the first 3 words of the title.
    This makes files sortable, scannable, and meaningful at a glance.
    """
    data = _edited_book(data)
    for _f in ("isbn", "url_doi"):   # v1.8.57: an OCLC number in the wrong box
        if _oclc_typed(data.get(_f)):
            data = dict(data, **{_f: "", "oclc": _oclc_typed(data[_f])})
    ref_id = data.get("id") or str(uuid.uuid4())
    data["id"] = ref_id
    # v1.8.22: clean incoming text and fill year from a biblatex date BEFORE
    # the file name and cite key are built from them.
    for _f in ("title", "journal", "publisher", "authors"):
        if data.get(_f):
            data[_f] = _decode_entities(str(data[_f]))
    if not str(data.get("year") or "").strip() and str(data.get("date") or "").strip()[:4].isdigit():
        data["year"] = str(data["date"]).strip()[:4]
    _first_tok = (_split_authors(data.get("authors", "") or "") or ["Unknown"])[0]
    if _is_institution_token(_first_tok):
        # Institution as author: use the whole name (braces dropped), no comma split.
        first_author = _institution_name(_first_tok)
    else:
        first_author = _first_tok.split(",")[0].strip()
    first_author = first_author.replace(" ", "")   # compress name particles: "van Manen" -> "vanManen"
    first_author = first_author.replace("{", "").replace("}", "")
    # ASCII-safe slug for filenames and cite keys -- display names keep full Unicode.
    # Strip LaTeX escapes first so {\"o} -> o before NFKD folding.
    first_author_ascii = _ascii_slug(_strip_latex(first_author))
    year = str(data.get("year") or "0000")
    title_slug = "-".join(data.get("title", "untitled").lower().split()[:3])
    title_slug = "".join(c for c in title_slug if c.isalnum() or c == "-")
    filename = f"{first_author_ascii}_{year}_{title_slug}.md"

    abstract     = data.get("abstract") or "<!-- Machine-fetched abstract — use Enrich from Index to populate -->"
    annotation   = data.get("annotation") or "<!-- AI annotation — run Generate to populate -->"
    user_notes   = data.get("user_notes") or "<!-- Your own critical reading of this source -->"
    argument     = data.get("argument_connection") or "<!-- How does this source support, complicate, or challenge your research argument? -->"
    # v1.8.36: import note text goes to its own section, stamped
    _imp = _clean_imported_note(data.get("imported_notes") or "")
    imported_section = ("\n## Imported notes\n" + _imported_block(_imp, data.get("_import_source") or "import") + "\n") if _imp else ""

    # Single keywords field — replaces separate tags + themes.
    # Plain comma-separated: motivation, group work, assessment
    # Merges from any legacy tags or themes fields on import
    keywords = data.get("keywords", "") or data.get("tags", "") or data.get("themes", "")
    # v1.8.21: normalise on create so every import path matches the
    # lowercase-hyphen convention (BibTeX import and edit-save already did).
    keywords = normalise_keywords(str(keywords)) if keywords else ""
    keywords_source = (data.get("keywords_source") or "").strip() if keywords else ""

    # v1.8.21: AI-generated keywords never land in `keywords` (provenance
    # tiers, Dec 2). They wait in keywords_proposed until the researcher
    # accepts them.
    keywords_proposed = normalise_keywords(str(data.get("keywords_proposed") or ""))
    keywords_proposed_source = (data.get("keywords_proposed_source") or "").strip() if keywords_proposed else ""

    connections_raw = data.get("connections", "")
    if connections_raw:
        conn_lines = connections_raw
    else:
        conn_lines = "<!-- Connections to writing/projects: slug | note -->"

    # v1.8.21: a DOI is stored bare (10.xxxx/...); any other value must be a
    # clean http(s) URL. A value that cleans to nothing is kept as typed only
    # if it already looked like a URL, so the audit can show it, never dropped
    # silently when it carried a URL.
    _raw_url = (data.get("url_doi") or "").strip()
    _eric = _eric_id(data.get("eric_id")) or _eric_id(_raw_url)   # v1.8.47
    if _eric and _ERIC_NUM_RE.match(_raw_url):
        _raw_url = _eric_page(_eric)
    _hk, _hv = _norm_handle(_raw_url)
    if _hk:
        _raw_url = _hv   # v1.8.26: Handle (or DOI written as a Handle)
    _doi_form = _norm_doi(_raw_url)
    if _doi_form:
        _url_doi = _doi_form
    elif _raw_url.startswith("http://") or _raw_url.startswith("https://"):
        _url_doi = _clean_url(_raw_url) or _raw_url
    else:
        _url_doi = _clean_url(_raw_url)

    # v1.8.21: OpenAlex fallback. A ref with a DOI and no keywords from its
    # source (CrossRef subject, file) gets OpenAlex keywords, written
    # directly and tagged.
    if not keywords and _doi_form and not data.get("_skip_openalex"):
        _oa = _fetch_openalex_keywords(_doi_form)
        if _oa:
            keywords = normalise_keywords(_oa)
            keywords_source = "openalex" if keywords else ""

    # biblatex "date" fallback when year is missing (v1.8.22, block A).
    if not str(data.get("year") or "").strip() and str(data.get("date") or "").strip()[:4].isdigit():
        data["year"] = str(data["date"]).strip()[:4]

    # v1.8.22 (block E): new data arrives clean — entities decoded, "others" dropped.
    # v1.8.24: machine text (annotation, abstract) loses JATS tags too.
    for _f in ("annotation", "abstract"):
        if isinstance(data.get(_f), str) and ("<jats:" in data[_f] or "&" in data[_f]):
            data[_f] = _decode_entities(strip_jats(data[_f]) if "<jats:" in data[_f] else data[_f])
    for _f in ("title", "journal", "publisher", "authors"):
        if data.get(_f):
            data[_f] = _decode_entities(str(data[_f]))
    # Institutional authors: collapse {{Name}} to {Name}.
    data["authors"] = _drop_non_authors(_normalise_author_tokens(data.get("authors", "") or ""))
    data["url_doi"] = _url_doi
    data["keywords"] = keywords

    # Optional fields added in v1.8.21. Written only when set, so existing
    # files and imports without them are unchanged.
    _extra_fm = ""
    for _k, _v in (("keywords_source", keywords_source),
                   ("keywords_proposed", keywords_proposed),
                   ("keywords_proposed_source", keywords_proposed_source),
                   ("genre", str(data.get("genre") or "").strip()),
                   ("secondary_citation", "true" if str(data.get("secondary_citation") or "").strip().lower() in ("true", "1", "yes") else ""),
                   ("cited_via", str(data.get("cited_via") or "").strip()),
                   ("accessed", _norm_date(str(data.get("accessed") or data.get("urldate") or ""))),
                   ("isbn", _norm_isbn(data.get("isbn") or "")),
                   ("author_orcids", re.sub(r"[\r\n]+", " ", str(data.get("author_orcids") or ""))[:400]),
                   ("s2_id", re.sub(r"[^\w]", "", str(data.get("s2_id") or ""))[:40]),
                   ("openalex_id", re.sub(r"[^\w]", "", str(data.get("openalex_id") or ""))[:40]),
                   ("eric_id", _eric),
                   ("abstract_source", re.sub(r"[\r\n]+", " ", str(data.get("abstract_source") or "")).strip()[:60]
                    if str(data.get("abstract") or "").strip() else ""),
                   # v1.8.31: APA 7 elements (CrossRef supplies some of them)
                   ("editors", _normalise_author_tokens(re.sub(r"[\r\n]+", " ", str(data.get("editors") or "")))),
                   ("authors_are_editors", "true" if str(data.get("authors_are_editors") or "").strip().lower() == "true" else ""),
                   ("event_title", re.sub(r"[\r\n]+", " ", str(data.get("event_title") or "")).strip()[:200]),
                   ("event_place", re.sub(r"[\r\n]+", " ", str(data.get("event_place") or "")).strip()[:120]),
                   ("event_date", _norm_event_date(str(data.get("event_date") or ""))),
                   ("article_number", re.sub(r"[\r\n]+", " ", str(data.get("article_number") or "")).strip()[:40]),
                   # v1.8.52
                   ("translator", _normalise_author_tokens(re.sub(r"[\r\n]+", " ", str(data.get("translator") or "")))), ("oclc", _norm_oclc(data.get("oclc"))),
                   ("edition", _norm_edition(data.get("edition"))), ("chapter_number", _norm_chapter(data.get("chapter_number"))),
                   ("publisher_place", re.sub(r"[\r\n]+", " ", str(data.get("publisher_place") or "")).strip()[:120]),
                   ("original_year", str(data.get("original_year") or "").strip() if re.fullmatch(r"\d{3,4}", str(data.get("original_year") or "").strip()) else "")):
        if _v:
            _extra_fm += f"{_k}: {_v}\n"

    # Persistent audit flags — computed at write time so queries/filters need no re-scan
    _audit_issues   = _audit_ref(_tidy(data))
    _sev_rank       = {"critical": 3, "warning": 2, "noise": 1}
    _worst_sev      = max((_sev_rank.get(i["severity"], 0) for i in _audit_issues), default=0)
    _audit_worst    = {3: "critical", 2: "warning", 1: "noise", 0: "clean"}[_worst_sev]
    _audit_issues_json = json.dumps(_audit_issues)

    # Cite key: use provided or auto-generate from author+year.
    # Always ASCII-normalise (strip LaTeX escapes then NFKD fold) so cite keys
    # are safe for BibTeX, Zettlr, Pandoc and filesystem paths.
    # v1.8.22: every NEW key is Pandoc-legal and unique in the library.
    # An imported key (BibTeX entry ID) is kept but made legal; a collision
    # gets an a/b/c suffix instead of silently sharing a key.
    _existing_keys = _existing_cite_keys()
    _cite_key = (data.get("cite_key") or "").strip()
    if _cite_key:
        _cite_key = _unique_key(_legal_cite_key(_cite_key) or "unknown", _existing_keys)
    else:
        _cite_key = _generate_cite_key(data.get("authors", ""), data.get("year", ""), data.get("title", ""), _existing_keys)

    # CrossRef-enriched bibliographic fields (may be blank for new refs)
    _journal   = str(data.get("journal")   or "").strip()
    _volume    = str(data.get("volume")    or "").strip()
    _issue     = str(data.get("issue")     or "").strip()
    _pages     = str(data.get("pages")     or "").strip()
    _publisher = str(data.get("publisher") or "").strip()

    canonical = f"""---
id: {ref_id}
cite_key: {_cite_key}
title: {data.get("title", "")}
authors: {data.get("authors", "")}
year: {data.get("year", "")}
source_type: {(_one_type(data.get("source_type")) or "other")}
url_doi: {_url_doi}
journal: {_journal}
volume: {_volume}
issue: {_issue}
pages: {_pages}
publisher: {_publisher}
verification_status: {data.get("verification_status", "surfaced")}
reading_status: {data.get("reading_status", "unread")}
physical_holding: {_one_holding(data)}
holding_location: {data.get("holding_location", "")}
keywords: {keywords}
{_extra_fm}needs_review: {str(data.get("needs_review", True)).lower()}
audit_worst: {_audit_worst}
audit_issues: {_audit_issues_json}
created_at: {datetime.now(timezone.utc).isoformat()}
updated_at: {datetime.now(timezone.utc).isoformat()}
---

## Connections
{conn_lines}

## Abstract
{abstract}

## Annotation
{annotation}

## Argument Connection
{argument}

## Your Notes
{user_notes}
{imported_section}"""
    filepath = REFERENCES_DIR / filename

    # De-dupe check: warn if a file with this name already exists
    # (same first author + year + title slug = likely duplicate)
    if filepath.exists():
        # Append a short uuid fragment to avoid silent overwrite
        dedup_suffix = str(uuid.uuid4())[:6]
        filename     = f"{first_author_ascii}_{year}_{title_slug}_{dedup_suffix}.md"
        filepath     = REFERENCES_DIR / filename
        import logging
        logging.warning(f"Duplicate reference detected — saving as {filename}")

    filepath.write_text(canonical, encoding="utf-8")
    return filepath


def normalise_slug_project(raw: str) -> str:
    """Lowercase, replace spaces and hyphens with underscores. For project slugs."""
    import re
    s = raw.strip().lower()
    s = re.sub(r'[\s\-]+', '_', s)
    s = re.sub(r'[^a-z0-9_]', '', s)
    return s

def normalise_slug_writing(raw: str) -> str:
    """Lowercase, replace spaces and underscores with hyphens. For writing slugs."""
    import re
    s = raw.strip().lower()
    s = re.sub(r'[\s_]+', '-', s)
    s = re.sub(r'[^a-z0-9\-]', '', s)
    return s

def normalise_keywords(raw: str) -> str:
    """Lowercase, trim each keyword, replace spaces within keyword with hyphens."""
    import re
    parts = [k.strip() for k in raw.split(',') if k.strip()]
    cleaned = []
    for p in parts:
        p = p.lower()
        p = re.sub(r'\s+', '-', p)
        p = re.sub(r'[^a-z0-9\-]', '', p)
        if p:
            cleaned.append(p)
    return ', '.join(cleaned)


# ─── Identifier and author helpers (v1.8.21) ─────────────────────────────────

def _norm_doi(raw: str) -> str:
    """Return a bare lowercase DOI ("10.xxxx/...") or "" if raw is not a DOI.

    Strips whitespace, URL scheme, doi.org / dx.doi.org host, "doi:" prefix
    and trailing punctuation. Used for comparison and for export so that
    "https://doi.org/10.1/x", "http://dx.doi.org/10.1/x" and "10.1/X" are
    the same identifier.
    """
    import re
    s = (raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^doi:\s*", "", s, flags=re.IGNORECASE)
    s = s.strip().rstrip(".,;:)]}>…").strip()
    if not s.startswith("10.") or " " in s:
        return ""
    return s.lower()


def _clean_url(raw: str) -> str:
    """Return the first clean http(s) URL found in raw, or "".

    Takes the first URL when the value holds a pasted citation fragment
    around it, strips trailing punctuation and ellipses, and rejects
    anything with internal whitespace. Never used to rewrite stored data
    silently: create/save of a NEW value, export output, and the audit's
    before/after suggestion are the only callers.
    """
    import re
    s = (raw or "").strip()
    if not s:
        return ""
    m = re.search(r"https?://\S+", s)
    if not m:
        return ""
    url = m.group(0)
    # Trailing punctuation / ellipsis, repeated ("…", "...", ",", ")")
    url = re.sub(r"(\.\.\.|…|[,.;:)\]}>'\"])+$", "", url)
    if not re.match(r"^https?://[^/\s]+\.[^/\s]+", url):
        return ""
    return url


_HDL_RE = re.compile(r"^(?:https?://)?(?:hdl\.handle\.net/|hdl:\s*)(\d[\w.]*/\S+?)[.,;)]*$", re.IGNORECASE)


def _norm_handle(raw: str):
    """("doi", "10.x/y") | ("hdl", "https://hdl.handle.net/1807/32574") | ("", "") (v1.8.26).

    Handles are the persistent IDs of DSpace and other repositories. A
    Handle with a 10. prefix is a DOI written as a Handle: stored as the DOI.
    """
    m = _HDL_RE.match((raw or "").strip())
    if not m:
        return "", ""
    h = m.group(1)
    if h.startswith("10."):
        return "doi", _norm_doi(h) or h
    return "hdl", "https://hdl.handle.net/" + h


# ─── ERIC numbers (v1.8.47) ───────────────────────────────────────────────────
# EJ: a journal article ERIC indexes. ED: a document ERIC holds. seeds: eric
_ERIC_URL_RE = re.compile(r"^https?://(?:www\.|files\.)?eric\.ed\.gov/\S*?\b(E[DJ]\d{5,7})(?!\d)", re.I)
_ERIC_NUM_RE = re.compile(r"^(?:ERIC\s*(?:no\.?|number|#)?\s*:?\s*)?(E[DJ])[\s-]?(\d{3})[\s-]?(\d{2,4})$", re.I)


def _eric_id(raw) -> str:
    """"EJ1234567" or "ED123456" from a number as typed or an ERIC link, or ""."""
    t = str(raw or "").strip()
    m = _ERIC_URL_RE.match(t)
    if m:
        return m.group(1).upper()
    m = _ERIC_NUM_RE.match(t)
    return (m.group(1) + m.group(2) + m.group(3)).upper() if m else ""


def _ref_eric(ref: dict) -> str:
    """The stored number, or the one in an ERIC link."""
    return _eric_id(ref.get("eric_id")) or _eric_id(ref.get("url_doi"))


def _eric_page(eid: str) -> str:
    return "https://eric.ed.gov/?id=" + eid if eid else ""


def _eric_only(ref: dict) -> str:
    """The ED number, when the researcher has said the work is only in ERIC.
    APA 7 prints the number and "ERIC" for those and for nothing else."""
    eid = _ref_eric(ref)
    return eid if eid.startswith("ED") and str(ref.get("eric_only") or "").lower() == "true" and not _norm_doi(ref.get("url_doi") or "") else ""


_ORDINALS = {w: str(i) for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth".split(), 1)}


def _norm_edition(v) -> str:
    """"2nd ed.", "Second edition" and "2" are all "2"; "Revised" stays (v1.8.52)."""
    t = re.sub(r"\s+", " ", str(v or "")).strip(" .")
    t = re.sub(r"\s*\b(?:edition|edn|ed)\b\.?$", "", t, flags=re.I).strip(" .,")
    m = re.fullmatch(r"(\d{1,3})(?:st|nd|rd|th)?", t, re.I)
    return m.group(1) if m else _ORDINALS.get(t.lower(), t[:60])


def _norm_oclc(v) -> str:
    """A WorldCat number, from the number itself or a worldcat.org link."""
    t = str(v or "").strip()
    m = re.match(r"^https?://(?:www\.|search\.)?worldcat\.org(?:/\S*?)?/(?:oclc|title)/(\d{4,12})(?!\d)", t, re.I) or re.match(r"^(?:\(?OCoLC\)?|ocm|ocn|on|oclc)?[\s:#]*(\d{1,12})$", t, re.I)
    return m.group(1).lstrip("0") if m else ""


def _oclc_typed(v) -> str:
    """v1.8.57: an OCLC number typed where an ISBN or a DOI goes ("904062610",
    "ocn904062610"), or "". Ten digits and up are left alone: a mistyped ISBN."""
    t = str(v or "").strip()
    return _norm_oclc(t) if re.match(r"^(?:\(?OCoLC\)?|ocm|ocn|on|oclc)[\s:#]*\d{4,12}$|^\d{6,9}$", t, re.I) and not _norm_isbn(t) else ""


def _norm_chapter(v) -> str:
    return re.sub(r"^(?:chapter|chap|ch)\b\.?\s*", "", re.sub(r"\s+", " ", str(v or "")).strip(), flags=re.I)[:40]


def _doi_in_link(url) -> str:
    """The DOI inside a publisher's own article link (…/doi/pdf/10.1234/x), or ""."""
    m = re.match(r"^https?://[^\s?#]+?/doi/(?:(?:abs|full|pdf|epdf|pdfplus|epub|book)/)?(10\.\d{4,9}/[^\s?#]+)", str(url or "").strip(), re.I)
    return _norm_doi(m.group(1)) if m and "/doi.org/" not in str(url).lower() else ""


def _core_id(ref: dict) -> dict:
    """v1.8.49: the one identifier this work is best known by, whatever kind it
    is: {kind, value, url}, or {}. Worked out on read, never stored. A plain
    link counts only for a thesis or report, where APA prints the link.
    seeds: core-identifier"""
    raw = str(ref.get("url_doi") or "").strip()
    doi = _norm_doi(raw)
    if doi:
        return {"kind": "DOI", "value": doi, "url": "https://doi.org/" + doi}
    hk, hv = _norm_handle(raw)
    if hk == "hdl":
        return {"kind": "Handle", "value": re.sub(r"^https?://hdl\.handle\.net/", "", hv), "url": hv}
    isbn = _norm_isbn(ref.get("isbn") or "")
    if isbn:
        return {"kind": "ISBN", "value": isbn, "url": "https://openlibrary.org/isbn/" + isbn}
    oclc = _norm_oclc(ref.get("oclc")) or (_norm_oclc(raw) if "worldcat.org" in raw.lower() else "")
    if oclc:
        return {"kind": "OCLC", "value": oclc, "url": "https://search.worldcat.org/title/" + oclc}
    eid = _ref_eric(ref)
    if eid:
        return {"kind": "ERIC", "value": eid, "url": _eric_page(eid)}
    for kind, rx in (("arXiv", r"^https?://(?:www\.)?arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7})"),
                     ("PubMed Central", r"^https?://(?:www\.ncbi\.nlm\.nih\.gov/pmc|pmc\.ncbi\.nlm\.nih\.gov)/articles/(PMC\d+)"),
                     ("PubMed", r"^https?://(?:pubmed\.ncbi\.nlm\.nih\.gov|www\.ncbi\.nlm\.nih\.gov/pubmed)/(\d+)"),
                     ("JSTOR", r"^https?://(?:www\.)?jstor\.org/stable/(?:pdf/)?([\w.]+?)(?:\.pdf)?(?:[?#/]|$)")):
        m = re.match(rx, raw, re.I)
        if m:
            return {"kind": kind, "value": m.group(1), "url": raw}
    if _one_type(ref.get("source_type")).lower() in ("thesis", "report") and re.match(r"^https?://[^/\s]+/[^\s]+$", raw):
        return {"kind": "link", "value": raw, "url": raw}
    return {}


def _one_type(t) -> str:
    """v1.8.46: "journal" and "journal article" were two menu entries for one
    kind (they always exported the same). Read as "journal"; a file is only
    rewritten when it is next saved."""
    t = str(t or "").strip()
    return "journal" if t.lower() in ("journal article", "journal-article", "article-journal") else t


def _aliases(ref: dict) -> list:
    """Cite key aliases of a ref (keys of refs merged into it, v1.8.26)."""
    out = []
    for k in re.split(r"[,;\s]+", str(ref.get("cite_key_aliases") or "")):
        k = re.sub(r"[^A-Za-z0-9]+$", "", _legal_cite_key(k.strip()))   # Pandoc: no trailing punctuation
        if len(k) >= 3 and k not in out:
            out.append(k)
    return out


def _split_authors(raw: str) -> list:
    """Split a semicolon author string into tokens, ignoring ';' inside braces."""
    tokens, depth, cur = [], 0, []
    for ch in (raw or ""):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        if ch == ";" and depth == 0:
            tokens.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    tokens.append("".join(cur).strip())
    return [t for t in tokens if t]


def _is_institution_token(tok: str) -> bool:
    """True when an author token is wrapped whole in braces: {University of X}."""
    t = (tok or "").strip()
    return len(t) > 2 and t.startswith("{") and t.endswith("}")


def _institution_name(tok: str) -> str:
    """Strip all outer brace layers from an institutional author token."""
    t = (tok or "").strip()
    while t.startswith("{") and t.endswith("}"):
        t = t[1:-1].strip()
    return t


def _normalise_author_tokens(raw: str) -> str:
    """Collapse {{Name}} / {Name} institution tokens to a single brace pair.

    BibTeX double-braced authors arrive as "{Name}" from bibtexparser v1 and
    from the fallback parser; either way the stored form is "{Name}".
    """
    toks = []
    for t in _split_authors(raw):
        toks.append("{" + _institution_name(t) + "}" if _is_institution_token(t) else t)
    return "; ".join(toks)


def _split_bib_and(raw: str) -> list:
    """Split a BibTeX author field on " and ", never inside braces.

    v1.8.21.1: "{Truth and Reconciliation Commission of Canada} and Doe, J"
    must stay one institution plus one person. A plain split(" and ") broke
    institution names that contain "and".
    """
    out, depth, cur, i, s = [], 0, [], 0, raw or ""
    while i < len(s):
        ch = s[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        if depth == 0 and s[i:i+5].lower() == " and ":
            out.append("".join(cur).strip()); cur = []; i += 5; continue
        cur.append(ch); i += 1
    out.append("".join(cur).strip())
    return [a for a in out if a]


# "Henning G", "Zhang JY": surname then initials, no comma (PubMed style)
_SURNAME_INITIALS_RE = re.compile(r"^([A-Za-zÀ-ÿ'\-]+(?: [A-Za-zÀ-ÿ'\-]+)?) ([A-Z]{1,3})\.?$")

_URL_PLACEHOLDERS = {"other", "none", "n/a", "na", "null", "-", "–", "unknown"}


_EDITED_TYPES = ("book", "edited book", "report")


def _edited_book(d: dict) -> dict:
    """v1.8.57: a book with editors and no author is cited by its editors. They
    are kept as the names it goes by, marked authors_are_editors, whoever wrote
    the record: the form, an import, CrossRef or Open Library."""
    if str(d.get("source_type") or "").strip().lower() not in _EDITED_TYPES:
        return d
    a, e = (str(d.get(k) or "").strip() for k in ("authors", "editors"))
    a = "" if a.startswith("<!--") or a.lower() in ("unknown", "n/a", "none") else a
    if e and (not a or (str(d.get("authors_are_editors") or "").lower() == "true" and re.sub(r"\W+", "", a).lower() == re.sub(r"\W+", "", e).lower())):
        return dict(d, authors=e, editors="", authors_are_editors="true")
    return d


def _record_for(ref: dict, rec: dict) -> dict:
    """A looked-up record, read for this reference. A chapter keeps the editors as its book's."""
    return rec if rec.get("_error") or str(ref.get("source_type") or "").lower() in ("chapter", "conference", "conference paper") else _edited_book(rec)


def _only_editors(ref: dict, rec: dict) -> bool:
    """Filed as authors, but the record says the same people edited it."""
    names = lambda v: {_first_surname(t) for t in _split_authors(str(v or ""))}
    return (str(rec.get("authors_are_editors") or "") == "true" and str(ref.get("authors_are_editors") or "").lower() != "true"
            and str(ref.get("source_type") or "").lower() in _EDITED_TYPES and bool(ref.get("authors")) and names(ref["authors"]) == names(rec.get("authors")))


def _first_surname(authors: str) -> str:
    """Lowercase ASCII surname of the first author, whatever order it is written in.

    "Beghetto, Ronald A." / "R. A. Beghetto" / "Beghetto RA" → "beghetto";
    "{University of X}" → "university of x". Used by dupe detection
    (v1.8.21.1; 1.8.20 took text before the first comma, so
    "Silvia Federici" never matched "Federici, S.").
    """
    toks = _split_authors(authors or "")
    if not toks:
        return ""
    t = toks[0].strip()
    if _is_institution_token(t):
        name = _institution_name(t)
    elif "," in t:
        name = t.split(",")[0]
    elif _SURNAME_INITIALS_RE.match(t):
        name = _SURNAME_INITIALS_RE.match(t).group(1)
    else:
        name = t.split()[-1] if t.split() else t
    name = _ascii_slug(_strip_latex(name)).lower()
    return re.sub(r"[^a-z0-9 \-]", "", name).strip()


_INITIALS_FIRST_RE = re.compile(r"^(?:[A-Z]\.\s*){1,3}[A-Za-zÀ-ÿ'\-]{2,}$")   # "R. Kelty", "B. A. Bunten"
_ONLY_INITIALS_RE  = re.compile(r"^(?:[A-Z]\.?\s*){1,3}$")                     # "T." left over from a bad split
_HTML_ENTITY_RE    = re.compile(r"&(?:amp|lt|gt|quot|apos|nbsp|#\d+|#x[0-9a-fA-F]+);")


def _keywords_junk(kw: str) -> str:
    """Return a reason if a keywords value is junk rather than keywords, else "".

    v1.8.22: Python-list text (['a''b']), [] , "none", a pasted sentence, or
    ";"-separated lists. Junk counts as no keywords for the audit and the
    "no keywords" chip; nothing is rewritten.
    """
    k = (kw or "").strip()
    if not k:
        return ""
    if k.lower() in {"none", "[]", "n/a", "null", "-"}:
        return f"placeholder \"{k}\" instead of keywords"
    if "[" in k or "]" in k or "''" in k:
        return "keywords stored as list text (brackets/quotes), export prints them literally"
    if ";" in k and "," not in k:
        return "keywords separated by ; — export reads them as one keyword; use commas"
    if any(len(part.strip()) > 60 for part in k.split(",")):
        return "a keyword longer than 60 characters (pasted sentence?)"
    return ""


_NAME_SUFFIX_RE = re.compile(r"^(jr|sr|ii|iii|iv|v)\.?$", re.IGNORECASE)


def _split_suffix(tok: str):
    """("Allen, J. L.", "Jr.") for "Allen, J. L., Jr."; (tok, "") otherwise (v1.8.24).

    A generational suffix is the one legitimate second comma in a name.
    """
    parts = [x.strip() for x in tok.split(",")]
    if len(parts) == 3 and parts[0] and parts[1] and _NAME_SUFFIX_RE.match(parts[2]):
        return parts[0] + ", " + parts[1], parts[2]
    # v1.8.47: "Eagan, Jr., M. K." (BibTeX order) and "Eagan Jr., M. K."
    if len(parts) == 3 and parts[0] and parts[2] and _NAME_SUFFIX_RE.match(parts[1]):
        return parts[0] + ", " + parts[2], parts[1]
    m = re.match(r"^(.+\S)\s+((?:jr|sr)\.?|ii|iii|iv)$", parts[0], re.I) if len(parts) == 2 and parts[1] else None
    if m:
        return m.group(1) + ", " + parts[1], m.group(2)
    return tok, ""


def _author_list_problem(tok: str) -> str:
    """Reason if one author token holds several names (or a fragment), else "".

    v1.8.22 (block D, pulled forward after the Dec 4 live audit): Henning G
    and Zhang J (PubMed comma lists), Murray et al., R. Kelty / S. Clark
    (given-first pairs), Hart; T. (split the wrong way).
    """
    t = tok.strip()
    if not t or _is_institution_token(t):
        return ""
    t = _split_suffix(t)[0]   # "Allen, J. L., Jr." is one person (Ford 2025, Dec 4)
    if t.count(",") >= 2:
        parts = [x.strip() for x in t.split(",") if x.strip()]
        if all(_SURNAME_INITIALS_RE.match(x) for x in parts[:3]):
            sugg = "; ".join(f"{m.group(1)}, {'. '.join(m.group(2))}." for m in
                             (_SURNAME_INITIALS_RE.match(x) for x in parts[:3]))
            return f"several authors in one entry (comma list) — write as \"{sugg}; …\""
        return "several authors in one entry (comma list) — separate authors with ;"
    if re.search(r"\s+and\s+", t, re.IGNORECASE):
        return "\"and\" inside one author entry — separate authors with ;"
    if t.count(",") == 1:
        left, right = (x.strip() for x in t.split(","))
        if _INITIALS_FIRST_RE.match(left) and _INITIALS_FIRST_RE.match(right):
            return "two given-name-first authors in one entry — write as \"Surname, I.; Surname, I.\""
    if _ONLY_INITIALS_RE.match(t):
        return f"\"{t}\" is only initials — probably split from the previous name"
    return ""


_PM_NAME_RE = re.compile(r"^((?:[^\W\d_][\w'\u2019-]*\s+){1,4})([A-Z]{1,6})\.?$")
_INITIALS_RE = re.compile(r"^(?:[A-Z]\.?[\s-]*){1,4}$")
_TITLE_PUB_RE = re.compile(r"^(?P<t>.{4,}?)\.\s+(?P<p>[A-Z][\w&' ]{0,40}\b(?:Press|Publishing|Publishers|Books|Verlag|Routledge|Sage|SAGE|Wiley|Springer|Methuen|Autonomedia))\.?$")


def _split_name_list(tok: str) -> list:
    """Several people typed as one author: "Henning G, de Oliveira RR and Neto
    FL" or "Murray, H., Gillese, E." as "Surname, I." names; [] when the
    pattern isn't one of these two. Used by Fix only (v1.8.44)."""
    parts = [p.strip() for p in re.split(r",|\s+(?:and|&)\s+", tok or "") if p.strip()]
    if len(parts) < 2:
        return []
    pm = [_PM_NAME_RE.match(p) for p in parts]
    if all(pm):
        return [f"{m.group(1).strip()}, {'. '.join(m.group(2))}." for m in pm]
    if len(parts) >= 4 and len(parts) % 2 == 0 and all(_INITIALS_RE.match(p) for p in parts[1::2]) and not any(_INITIALS_RE.match(p) for p in parts[::2]):
        return [f"{a}, {b}" for a, b in zip(parts[::2], parts[1::2])]
    return []


def _export_author_tokens(authors: str) -> list:
    """Author tokens for export (output only; canonical untouched).

    Expands a PubMed comma list stored as one entry ("Henning G, de Oliveira
    RR, ...") into separate "Surname, I." tokens, and turns a lone
    "Surname Initials" token into "Surname, I." so both exporters read it
    as a person with that surname.
    """
    out = []
    for t in _split_authors(authors or ""):
        if _is_institution_token(t):
            out.append(t)
            continue
        parts = [x.strip() for x in t.split(",") if x.strip()]
        if len(parts) >= 2 and all(_SURNAME_INITIALS_RE.match(x) for x in parts):
            for x in parts:
                m = _SURNAME_INITIALS_RE.match(x)
                out.append(f"{m.group(1)}, {'. '.join(m.group(2))}.")
            continue
        if "," not in t and _SURNAME_INITIALS_RE.match(t):
            m = _SURNAME_INITIALS_RE.match(t)
            out.append(f"{m.group(1)}, {'. '.join(m.group(2))}.")
            continue
        out.append(t)
    return out


_INSTITUTION_WORDS = re.compile(
    r"\b(university|universit[eéà]|institute|institut|association|society|council|"
    r"ministry|government|department|commission|centre|center|foundation|board|"
    r"college|agency|organi[sz]ation|committee|office|bureau|network|consortium)\b|\bof the\b",
    re.IGNORECASE,
)


_src_err = threading.local()


def _src_failed(name: str, e: Exception) -> None:
    """v1.8.54: remember why a source gave nothing. "Has none" and "didn't
    answer" looked the same, and the page said everything was filled in."""
    code = getattr(e, "code", None)
    if code == 404:
        return   # asked and answered: no such record
    said = (f"refused (HTTP {code})" if code in (401, 403) else "is limiting requests; try again in a minute" if code == 429 else "didn't answer")
    if name == "OpenAlex" and code in (401, 403, 429) and not os.getenv("OPENALEX_API_KEY", "").strip():
        said += "; a free key, OPENALEX_API_KEY in setup.env, raises its limit"
    if not isinstance(getattr(_src_err, "said", None), dict):
        _src_err.said = {}
    _src_err.said[name] = said


def _fetch_openalex_keywords(doi: str) -> str:
    """Return OpenAlex keywords for a DOI as a comma string, or "" on any failure.

    Reads works/doi:<doi>?select=keywords; each item has display_name and
    score (OpenAlex docs, checked Dec 4 2026). OpenAlex now documents an
    api_key parameter; set OPENALEX_API_KEY in setup.env if anonymous calls
    are refused. Failure is silent: the ref is saved without keywords and
    the audit's "no keywords" rule lists it.
    """
    import urllib.request as _ur, urllib.parse as _up
    d = _norm_doi(doi)
    if not d:
        return ""
    params = {"select": "keywords", "mailto": "research@marginalia.local"}
    key = os.getenv("OPENALEX_API_KEY", "").strip()
    if key:
        params["api_key"] = key
    url = f"https://api.openalex.org/works/doi:{_up.quote(d, safe='/')}?{_up.urlencode(params)}"
    try:
        req = _ur.Request(url, headers={"User-Agent": f"Marginalia/{APP_VERSION}"})
        with _ur.urlopen(req, timeout=8) as r:
            data = json.loads(r.read())
        names = [k.get("display_name", "").strip() for k in (data.get("keywords") or []) if isinstance(k, dict)]
        return ", ".join(n for n in names if n)
    except Exception as e:
        _src_failed("OpenAlex", e)
        return ""


def _section_span(body: str, heading: str):
    """(start of the heading line, start of its text, end) or None.
    v1.8.38: headings count only as a line of their own. The old search
    matched the words anywhere, so "## Abstract" inside a sentence, or in a
    copied passage, could cut a section short or drop the text after it."""
    m = re.search(r"(?m)^## " + re.escape(heading) + r"[ \t]*$", body or "")
    if not m:
        return None
    n = re.search(r"(?m)^## ", body[m.end():])
    return m.start(), m.end(), (m.end() + n.start() if n else len(body))


def _set_section(body: str, heading: str, text: str) -> str:
    """Replace (or add) the text of '## heading' in a ref body."""
    sp = _section_span(body, heading)
    if not sp:
        return body.rstrip() + "\n\n## " + heading + "\n" + text.strip() + "\n"
    after = body[sp[2]:]
    return body[:sp[0]] + "## " + heading + "\n" + text.strip() + "\n" + ("\n" + after if after else "")


# Log lines belong in their own sections. They used to be added at the end of
# the file, so whatever section came last (Imported notes, Status History)
# collected them, and "last edit" could read an old line.
_EDIT_LINE = re.compile(r"^- \[\d{4}-\d\d-\d\d \d\d:\d\d(?: UTC)?\] edited: ")
_STATUS_LINE = re.compile(r"^- \w* → \*\*\w+\*\* \[\d{4}-\d\d-\d\d \d\d:\d\d\]\s*$")


def _tidy_logs(body: str) -> str:
    """Move stray edit and status lines back to Edit History / Status History."""
    if "] edited: " not in body and " → **" not in body:
        return body
    moved = {"Edit History": [], "Status History": []}
    out, cur = [], ""
    for ln in body.split("\n"):
        if ln.startswith("## "):
            cur = ln[3:].strip()
        home = "Edit History" if _EDIT_LINE.match(ln) else "Status History" if _STATUS_LINE.match(ln) else ""
        if home and cur != home:
            moved[home].append(ln)
        else:
            out.append(ln)
    if not any(moved.values()):
        return body
    body = "\n".join(out)
    for home, lines in moved.items():
        if lines:
            have = [l for l in _extract_section_text(body, home).splitlines() if l.strip()]
            stamp = lambda l: (re.search(r"\[(\d{4}-\d\d-\d\d \d\d:\d\d)", l) or [0, ""])[1]
            body = _set_section(body, home, "\n".join(sorted(have + lines, key=stamp)))
    return body


def _log_line(body: str, heading: str, line: str) -> str:
    """Add one line at the end of a log section."""
    body = _tidy_logs(body)
    have = _extract_section_text(body, heading)
    return _set_section(body, heading, (have + "\n" if have else "") + line)


def _fetch_openalex_abstract(doi: str) -> str:
    """v1.8.30: OpenAlex abstract for a DOI, rebuilt from abstract_inverted_index
    (word → positions). "" on any failure."""
    import urllib.request as _ur, urllib.parse as _up
    d = _norm_doi(doi)
    if not d:
        return ""
    params = {"select": "abstract_inverted_index", "mailto": "research@marginalia.local"}
    key = os.getenv("OPENALEX_API_KEY", "").strip()
    if key:
        params["api_key"] = key
    url = f"https://api.openalex.org/works/doi:{_up.quote(d, safe='/')}?{_up.urlencode(params)}"
    try:
        req = _ur.Request(url, headers={"User-Agent": f"Marginalia/{APP_VERSION}"})
        with _ur.urlopen(req, timeout=8) as r:
            data = json.loads(r.read())
        return _rebuild_inverted_index(data.get("abstract_inverted_index"))
    except Exception as e:
        _src_failed("OpenAlex", e)
        return ""


def _fetch_s2_abstract(doi: str) -> str:
    """v1.8.54: the publisher's abstract at Semantic Scholar, for the works
    OpenAlex lists without one. "" on any failure. Not the TLDR."""
    import urllib.request as _ur, urllib.parse as _up
    d = _norm_doi(doi)
    if not d:
        return ""
    hdr = {"User-Agent": f"Marginalia/{APP_VERSION}"}
    if os.getenv("S2_API_KEY", "").strip():
        hdr["x-api-key"] = os.getenv("S2_API_KEY").strip()
    url = f"https://api.semanticscholar.org/graph/v1/paper/DOI:{_up.quote(d, safe='/')}?fields=abstract"
    try:
        with _ur.urlopen(_ur.Request(url, headers=hdr), timeout=8) as r:
            ab = str(json.loads(r.read(2_000_000)).get("abstract") or "")
        return _decode_entities(strip_jats(ab) if "<" in ab else ab).strip()
    except Exception as e:
        _src_failed("Semantic Scholar", e)
        return ""


_FETCHED_RE = re.compile(r"crossref|openalex|doi\.org|datacite|eric$|arxiv|pubmed|semantic scholar|open ?library", re.I)


def _abstract_and_keywords(ref: dict, rec: dict, doi: str, kind: str = "doi", replace=()) -> dict:
    """v1.8.54: one way to fill these two, for every Enrich (seeds: one-enrich).
    Blank ones are filled. One named in `replace` is replaced only when it came
    from a source; anything that may be the researcher's own comes back in
    `offers` instead. `notes` says where nothing was found, and why."""
    _src_err.said = {}
    out, asked = {"save": [], "done": [], "notes": [], "offers": []}, {"abstract": [], "keywords": []}
    books, chapter = kind in ("isbn", "oclc"), str(ref.get("source_type") or "").lower() == "chapter"
    me = str(rec.get("_source") or "CrossRef")
    has = {f: "" if str(ref.get(f) or "").strip().startswith("<!--") else str(ref.get(f) or "").strip() for f in ("abstract", "keywords")}
    eric = str(ref.get("eric_id") or "").strip() if kind != "eric" else ""
    _er = {}

    def eric_rec():
        if eric and not _er:
            r = lookup_eric(eric)
            _er.update(r or {"_error": "nothing"})
            if r.get("_error") and "no record" not in r["_error"].lower():
                _src_err.said["ERIC"] = "didn't answer"
        return {} if _er.get("_error") else _er

    def find(f):
        if f == "abstract":
            ways = [] if books and chapter else [(me, lambda: rec.get("abstract"), rec.get("abstract_source") or me)]
            if doi:
                ways += [("OpenAlex", lambda: _fetch_openalex_abstract(doi), "OpenAlex"), ("Semantic Scholar", lambda: _fetch_s2_abstract(doi), "Semantic Scholar")]
            if eric:
                ways.append(("ERIC", lambda: eric_rec().get("abstract"), "ERIC"))
        else:
            own = (lambda: _id_keywords(rec, kind)) if books or kind == "eric" else (lambda: normalise_keywords(rec.get("keywords") or ""))
            ways = [(me, own, me.lower())]
            if doi:
                ways.append(("OpenAlex", lambda: normalise_keywords(_fetch_openalex_keywords(doi) or ""), "openalex"))
            if eric:
                ways.append(("ERIC", lambda: _eric_keywords(eric_rec()) if eric_rec() else "", "eric"))
        for name, get, tag in ways:
            if name not in asked[f]:
                asked[f].append(name)
            try:
                v = str(get() or "").strip()
            except Exception as e:
                _src_failed(name, e)
                v = ""
            if v:
                return v[:20000], name, str(tag)
        return "", "", ""

    for f in ("abstract", "keywords"):
        if has[f] and f not in replace:
            continue
        v, name, tag = find(f)
        if not v:
            if not has[f] and asked[f]:
                bad = [f"{n} {_src_err.said[n]}" for n in asked[f] if n in _src_err.said]
                none = [n for n in asked[f] if n not in _src_err.said]
                why = ((" and ".join([", ".join(none[:-1]), none[-1]] if len(none) > 1 else none) + (" have none" if len(none) > 1 else " has none")) if none else "")
                extra = ("; Fix lists the subjects of its other editions to pick from" if f == "keywords" and books and rec.get("keywords") and rec.get("_kw_level") == "work" else "")
                out["notes"].append(("No abstract" if f == "abstract" else "No keywords") + ": " + "; ".join(x for x in [why + extra] + bad if x) + ".")
            continue
        flat = lambda t: re.sub(r"\W+", " ", t).strip().casefold()
        if flat(v) == flat(has[f]):
            continue
        if has[f] and not _FETCHED_RE.match(str(ref.get(f + "_source") or "").strip()):
            out["offers"].append({"field": f, "yours": has[f], "theirs": v, "source": tag, "from": name})
            continue
        out["save"].append({"abstract": _esc_heads(v), "abstract_source": tag, "_source": name} if f == "abstract" else {"keywords": v, "_keywords_source": tag, "_source": name})
        out["done"].append(f)
    return out


def _save_words(ref_filename: str, words: dict):
    """Through the normal save, so the edit history keeps what was there. The
    response of a save that failed, or None."""
    for payload in words["save"]:
        with app.test_request_context(json=payload):
            resp = update_reference(ref_filename)
        if isinstance(resp, tuple) and resp[1] != 200:
            return resp
    return None


def _rebuild_inverted_index(inv) -> str:
    if not isinstance(inv, dict) or not inv:
        return ""
    pos = {}
    for word, places in inv.items():
        for i in places if isinstance(places, list) else []:
            if isinstance(i, int) and 0 <= i < 20000:
                pos[i] = word
    text = " ".join(pos[i] for i in sorted(pos))
    return _decode_entities(strip_jats(text) if "<" in text else text).strip()


def _fetch_s2_tldr(doi: str) -> str:
    """v1.8.30: Semantic Scholar TLDR (a model-written one-line summary). "" on failure."""
    import urllib.request as _ur, urllib.parse as _up
    d = _norm_doi(doi)
    if not d:
        return ""
    hdr = {"User-Agent": f"Marginalia/{APP_VERSION}"}
    if os.getenv("S2_API_KEY", "").strip():
        hdr["x-api-key"] = os.getenv("S2_API_KEY").strip()
    url = f"https://api.semanticscholar.org/graph/v1/paper/DOI:{_up.quote(d, safe='/')}?fields=tldr"
    try:
        with _ur.urlopen(_ur.Request(url, headers=hdr), timeout=8) as r:
            data = json.loads(r.read())
        return str(((data.get("tldr") or {}).get("text")) or "").strip()
    except Exception:
        return ""


def _text_similarity(a: str, b: str) -> float:
    import difflib
    na = re.sub(r"\W+", " ", (a or "").lower()).strip()[:1500]
    nb = re.sub(r"\W+", " ", (b or "").lower()).strip()[:1500]
    if not na or not nb:
        return 0.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _extract_section_text(body: str, heading: str) -> str:
    """Return the text of '## heading' in body (placeholder comments count as empty)."""
    sp = _section_span(body, heading)
    raw = body[sp[1]:sp[2]].strip() if sp else ""
    return raw if raw and not raw.startswith("<!--") else ""


def _fm_value(v) -> str:
    """Render a value for one-line inclusion in an edit-history entry."""
    s = "" if v is None else str(v)
    s = s.replace("\r", " ").replace("\n", " ⏎ ").strip()
    return '"' + s.replace('"', '\\"') + '"'


def _append_edit_history(body: str, entries: list) -> str:
    """Append one timestamped Edit History line built from entries.

    entries: list of strings, each "field: "old" → "new"" or a sidecar note.
    Since v1.8.21 history records prior values, not just field names.
    """
    if not entries:
        return body
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    edit_line = f"- [{timestamp}] edited: " + "; ".join(entries)
    return _log_line(body, "Edit History", edit_line)


def _save_history_sidecar(ref_filename: str, field: str, old_text: str, new_text: str) -> str:
    """Write the prior (and new) text of a long section to HISTORY_DIR.

    Returns the path relative to CANONICAL_DIR, for the Edit History line.
    One file per field per edit; never overwritten (a uuid fragment breaks ties).
    """
    stem = ref_filename[:-3] if ref_filename.endswith(".md") else ref_filename
    folder = HISTORY_DIR / "references" / stem
    folder.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = folder / f"{ts}_{field}.md"
    if path.exists():
        path = folder / f"{ts}_{field}_{str(uuid.uuid4())[:6]}.md"
    path.write_text(
        f"---\nref: {ref_filename}\nfield: {field}\nsaved_at: {datetime.now(timezone.utc).isoformat()}\n---\n\n"
        f"## Before\n{old_text}\n\n## After\n{new_text}\n",
        encoding="utf-8",
    )
    return str(path.relative_to(CANONICAL_DIR))


# ─── Cite keys (v1.8.22) ──────────────────────────────────────────────────────
# Pandoc/Zettlr key charset: first char [A-Za-z0-9_], rest [A-Za-z0-9_:.#$%&+?<>~/-].
# An apostrophe ends the key in Pandoc (Dall'Alba_2009_... breaks), so it is
# not allowed. EXISTING keys are never rewritten by the app (external
# dependency rule: Zettlr documents may cite them); the audit suggests a
# legal form and the researcher changes it in the edit panel.
_KEY_BAD_CHARS = re.compile(r"[^A-Za-z0-9_:.#$%&+?<>~/\-]")
_KEY_PLACEHOLDERS = re.compile(r"(None|Unknown|unknown|AuthorTBC|TBC|0000)")


def _norm_isbn(raw: str) -> str:
    """First valid ISBN-13 or ISBN-10 in raw, digits only (X kept), or "" (v1.8.24).

    BibTeX isbn fields often hold several ("0415908078; 0415908086 (pbk)");
    the first one with a valid checksum wins. ISSNs (8 digits) never pass.
    """
    for chunk in re.findall(r"[0-9Xx](?:-?[0-9Xx]){9,12}", str(raw or "")):
        d = chunk.replace("-", "").upper()
        if len(d) == 13 and d.isdigit():
            if sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(d)) % 10 == 0:
                return d
        elif len(d) == 10 and d[:9].isdigit() and (d[9].isdigit() or d[9] == "X"):
            if sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(d)) % 11 == 0:
                return d
    return ""


def _isbn13(raw: str) -> str:
    """v1.8.33: the ISBN-13 form of any valid ISBN ("" if none). An ISBN-10
    and its 978 ISBN-13 are the same edition; this is the form used for
    duplicate checks and exports. Stored values are never changed here."""
    d = _norm_isbn(raw)
    if len(d) == 13:
        return d
    if len(d) == 10:
        core = "978" + d[:9]
        chk = (10 - sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(core)) % 10) % 10
        return core + str(chk)
    return ""


def _isbn10(raw: str) -> str:
    """v1.8.33: the ISBN-10 form, or "" (979 ISBNs have none)."""
    d = _norm_isbn(raw)
    if len(d) == 10:
        return d
    if len(d) == 13 and d.startswith("978"):
        core = d[3:12]
        r = (11 - sum((10 - i) * int(c) for i, c in enumerate(core)) % 11) % 11
        return core + ("X" if r == 10 else str(r))
    return ""


def _norm_date(raw: str) -> str:
    """Return YYYY-MM-DD (or YYYY-MM / YYYY) from common date strings, else ""."""
    t = (raw or "").strip()
    m = re.match(r"^(\d{4})(?:[-/.](\d{1,2})(?:[-/.](\d{1,2}))?)?", t)
    if not m:
        return ""
    y, mo, d = m.group(1), m.group(2), m.group(3)
    out = y
    if mo:
        out += f"-{int(mo):02d}"
        if d:
            out += f"-{int(d):02d}"
    return out


def _norm_event_date(raw: str) -> str:
    """v1.8.31: a conference date or range, "YYYY-MM-DD" or
    "YYYY-MM-DD/YYYY-MM-DD" (also accepts "to", "–" and "--" between)."""
    t = (raw or "").strip()
    if not t:
        return ""
    parts = [p.strip() for p in re.split(r"\s*(?:/|--|–|—|\bto\b)\s*", t) if p.strip()]
    d0 = _norm_date(parts[0])
    if not d0:
        return ""
    d1 = ""
    if len(parts) > 1:
        if re.fullmatch(r"\d{1,2}", parts[1]) and len(d0) == 10:
            d1 = d0[:8] + f"{int(parts[1]):02d}"
        else:
            d1 = _norm_date(parts[1])
    return f"{d0}/{d1}" if d1 and d1 != d0 else d0


def _decode_entities(v):
    """Decode HTML entities (&amp; → &) in a string; other types pass through.

    v1.8.24 patch: repeated until stable, because some records arrive
    double-encoded (&amp;amp;), and one pass left "&amp;" behind.
    """
    import html as _html
    if not isinstance(v, str):
        return v
    for _ in range(4):
        if "&" not in v:
            break
        nv = _html.unescape(v)
        if nv == v:
            break
        v = nv
    return v


def _drop_non_authors(authors: str) -> str:
    """Remove literal "others" / "et al" tokens that BibTeX "and others" leaves behind."""
    toks = [t for t in _split_authors(authors or "")
            if re.sub(r"[^a-z ]", "", t.lower()).strip() not in {"others", "et al", "etal"}]
    return "; ".join(toks)


def _legal_cite_key(raw: str) -> str:
    """Fold to ASCII and drop every character Pandoc does not allow in a key."""
    k = _ascii_slug(_strip_latex(raw or "")).replace(" ", "")
    k = _KEY_BAD_CHARS.sub("", k)
    k = re.sub(r"^[^A-Za-z0-9_]+", "", k)
    return k


def _export_cite_key(ref: dict) -> tuple:
    """(key, source) exactly as both exporters write it.

    source: "stored" (cite_key field) or "filename" (no cite_key: the file
    name is the fallback). The normalisation is the one exports have used
    since 1.8.17, unchanged, so no exported key changes in this build.
    """
    stored = (ref.get("cite_key") or "").strip()
    slug = stored or ref.get("slug") or (ref.get("_filename", "") or "").replace(".md", "")
    slug = _ascii_slug(_strip_latex(slug)).replace(" ", "")
    slug = re.sub(r'_[0-9a-f]{6}$', '', slug)
    return slug, ("stored" if stored else "filename")


def _existing_cite_keys() -> set:
    """Exported keys (and v1.8.26 aliases) of every ref, for collision checks."""
    out = set()
    for r in _read_refs_light():
        out.add(_export_cite_key(r)[0])
        out.update(_aliases(r))
    return out


def _read_refs_light() -> list:
    """Frontmatter-only read (no body sections, no audit) of every ref.

    v1.8.25: returns all frontmatter keys. It used to return only cite_key,
    so the library-vocabulary check (v1.8.24 Fix) and the author list for
    capture cleanup silently came up empty.
    """
    out = []
    for fp in REFERENCES_DIR.glob("*.md"):
        try:
            head = fp.read_text(encoding="utf-8").split("---", 2)
            meta = {"cite_key": ""}
            if len(head) >= 3:
                for line in head[1].splitlines():
                    if ": " in line:
                        k, v = line.split(": ", 1)
                        meta[k.strip()] = _unquote_fm(v.strip()) if "_unquote_fm" in globals() else v.strip()
            meta["_filename"] = fp.name
            if meta.get("source_type"):
                meta["source_type"] = _one_type(meta["source_type"])
            out.append(meta)
        except Exception:
            pass
    return out


HOLDINGS = ("none", "physical", "library-access", "open-access", "audiobook")
_OPEN_HOST_RE = re.compile(r"arxiv\.org|files\.eric\.ed\.gov|ncbi\.nlm\.nih\.gov/(?:pmc/)?articles/PMC|zenodo\.org|osf\.io|doaj\.org|escholarship\.org|^10\.48550/", re.I)


def _one_holding(ref: dict) -> str:
    """v1.8.56: one of HOLDINGS (seeds: one-holding). PDF and Ebook said what
    the file was, not how to get to it: open access when the link is to an
    open archive, library access otherwise. The old Location line decides
    when it names a shelf or an audiobook."""
    hold = re.sub(r"[\s_]+", "-", str(ref.get("physical_holding") or "").strip().lower())
    loc = str(ref.get("holding_location") or "").strip().lower()
    if re.search(r"audio\s?-?book|\baudible\b", loc + " " + hold):
        return "audiobook"
    if hold == "physical" or (hold not in HOLDINGS[2:] and re.search(r"\b(?:office|home|shelf|bookshelf|bookcase|desk|hard ?copy|own copy|print copy)\b", loc)):
        return "physical"
    if hold in HOLDINGS and hold != "none":
        return hold
    if hold in ("pdf", "ebook", "e-book", "library", "online") or re.search(r"icloud|zotero|download|dropbox|drive|\bpdf\b|kindle|e-?book|library|university|campus|proxy|permalink|catalog|^https?://", loc):
        return "open-access" if _OPEN_HOST_RE.search(str(ref.get("url_doi") or "")) or re.search(r"open.?access|\bweb\b", loc) else "library-access"
    return "open-access" if re.search(r"open.?access|\bweb\b", loc) else "none"


@app.route("/api/holdings", methods=["GET", "POST"])
def holdings_simplify():
    """GET: references whose Holding or Location is from the old lists, and what
    each would become. POST {items: {file: holding}}: save those, through the
    normal save, so the old words stay in the edit history."""
    todo = {}
    for r in read_all_references():
        loc, hold = str(r.get("holding_location") or "").strip(), str(r.get("physical_holding") or "none").strip() or "none"
        if loc or hold not in HOLDINGS:
            new = _one_holding(r)
            link = _clean_url(loc) if re.match(r"https?://", loc) and not str(r.get("url_doi") or "").strip() else ""
            todo[r["_filename"]] = {"file": r["_filename"], "label": _ref_label(r), "was": hold, "location": loc, "new": new, "link": link or "", "unsure": new == "none" and bool(loc)}
    if request.method == "GET":
        return jsonify({"items": list(todo.values()), "choices": list(HOLDINGS)})
    d = request.get_json(silent=True)
    want = d.get("items") if isinstance(d, dict) else None
    if not isinstance(want, dict) or not want:
        return jsonify({"error": "Nothing to change"}), 400
    saved, failed = 0, []
    for f, v in want.items():
        if f not in todo or v not in HOLDINGS:
            failed.append(str(f)[:200])
            continue
        payload = {"physical_holding": v, "holding_location": "", "_source": "holding simplified", **({"url_doi": todo[f]["link"]} if todo[f]["link"] else {})}
        with app.test_request_context(json=payload):
            resp = update_reference(f)
        if isinstance(resp, tuple) and resp[1] != 200:
            failed.append(f)
        else:
            saved += 1
    return jsonify({"saved": saved, "failed": failed})


def _unique_key(key: str, existing: set) -> str:
    """Append a, b, c … until key is not in existing."""
    if key not in existing:
        return key
    for suffix in "abcdefghijklmnopqrstuvwxyz":
        if key + suffix not in existing:
            return key + suffix
    return key + "_" + str(uuid.uuid4())[:4]


def _generate_cite_key(authors: str, year: str, title: str, existing: set) -> str:
    """Generate a new legal, unique key: Author(12) + year + 3+3 title letters.

    Same shape as before v1.8.22; a missing year becomes "nd" (never "0000"
    or an empty segment), and collisions get a/b/c suffixes.
    """
    tok = (_split_authors(authors or "") or ["unknown"])[0]
    name = _institution_name(tok) if _is_institution_token(tok) else tok.split(",")[0]
    author = _legal_cite_key(name.replace(" ", ""))[:12] or "unknown"
    yr = str(year or "").strip()
    yr = yr[:4] if re.match(r"^\d{4}", yr) else "nd"
    words = [w for w in _strip_latex(title or "").lower().split()[:2] if w.isalpha()]
    return _unique_key(_legal_cite_key(f"{author}{yr}{''.join(w[:3] for w in words)}"), existing)


def _rekey(ref: dict, changes: dict) -> str:
    """v1.8.46: the key this reference should have after `changes`, or "" to
    keep the one it has. Only when the key names a year or a first author that
    has changed; a key of the researcher's own making stays."""
    key = _export_cite_key(ref)[0]
    new = {f: str(changes.get(f) if changes.get(f) else ref.get(f) or "") for f in ("authors", "year", "title")}
    def first(v):
        tok = (_split_authors(str(v or "")) or [""])[0]
        return _legal_cite_key((_institution_name(tok) if _is_institution_token(tok) else tok.split(",")[0]).replace(" ", "")).lower()[:12]
    low, yo, yn, no, nn = key.lower(), str(ref.get("year") or "")[:4], new["year"][:4], first(ref.get("authors")), first(new["authors"])
    years = re.findall(r"(?<!\d)(1[5-9]\d{2}|20\d{2})(?!\d)", key)
    if not ((yn and years and yn not in years and yn != yo) or (yn and years and yn not in years and yn == yo)
            or (len(no) > 2 and nn and no != nn and no in low and nn not in low)):
        return ""
    if _aliases({"cite_key_aliases": key}) != [key]:
        return ""   # the old key couldn't go on working as it is, so it stays
    return _generate_cite_key(new["authors"], new["year"], new["title"], _existing_cite_keys() - {key} - set(_aliases(ref)))


def strip_jats(text: str) -> str:
    """Strip JATS XML tags from abstract text returned by academic APIs.
    Publishers wrap abstracts in <jats:p>, <jats:italic> etc. which come
    through raw from Semantic Scholar and OpenAlex."""
    import re
    # v1.8.24: a heading that only says "Abstract" is dropped with its tags.
    text = re.sub(r'<jats:title>\s*abstract\s*</jats:title>', ' ', text, flags=re.IGNORECASE)
    # Remove all <jats:*> and </jats:*> tags
    text = re.sub(r'</?jats:[^>]+>', ' ', text)
    # Remove any other XML/HTML tags that slip through
    text = re.sub(r'<[^>]+>', '', text)
    # Collapse multiple spaces/newlines
    text = re.sub(r'\s+', ' ', text).strip()
    return text


_LENGTHS = (-1, 75, 300, 750)


def write_canonical_session(prompt: str, responses: dict, synthesis: str = "", project: str = "", notes: str = "", writing: str = "", parent_session: str = "", why: str = "", library_keys: list = None, library_ran: bool = False, synth_flags: list = None, attr_flags: list = None, disposition: str = "", library_who: dict = None, library_declined: list = None, library_pages: dict = None, link_flags: list = None, outside: list = None, extra: dict = None) -> Path:
    """
    Write a session as a plain markdown file.

    Sessions are the researcher's thinking record — not a log, not telemetry.
    They are meant to be read, annotated, and connected to other canonical files.
    The markdown format means a researcher can open any session file and read it
    as a document, not decode it as a database record.

    The `project` and `notes` fields in frontmatter enable the Intelligence tab
    to filter sessions by project scope and surface connections to deep read notes.
    The `title` field is auto-generated from prompt keywords + synthesis concepts
    so sessions are navigable without opening the full file.
    """

    SESSION_STOP = {
        "the","a","an","and","or","but","in","on","at","to","for","of","with",
        "is","are","was","were","be","been","being","have","has","had","do","does",
        "did","will","would","could","should","may","might","shall","can","this",
        "that","these","those","it","its","they","their","there","what","how",
        "why","when","where","which","who","if","as","by","from","into","through",
        "about","after","before","between","during","without","within","across",
        "please","provide","explain","describe","discuss","analyse","analyze",
        "using","use","used","also","just","more","some","any","all","both",
        "each","much","many","such","than","then","them","him","her","his","she",
        "he","we","you","i","my","your","our","not","no","so","up","out","own",
        "here","okay","others","whether","furthermore","provided","offered",
        "regarding","points","medium","high","while","within","across","important",
        "valuable","significant","relevant","interesting","useful","summarize",
        "summary","following","prompts","responses","critical","critically",
        "word","words","given","finally","briefly","comment","distill",
    }
    CONCEPT_STOP = {
        "consensus","divergence","unique","contributions","absent","voices",
        "survived","destabilized","unresolved","unasked","examiner","survey",
        "pressure","synthesis","model","research","study","response","question",
        "argument","approach","framework","perspective","analysis","evidence",
        "context","section","overall","similarly","however","therefore",
        "specifically","generally","simply","directly","currently","none",
        "analytical","adds","gaps","notes","neither","explicitly","another",
        "source","argues","elaborates","several","most","provides","bond",
        "alignment","gauge","mortar","brick","masonry","course","standard",
        "suggests","states","claims","shows","finds","okay","others","whether",
        "furthermore","provided","offered","regarding","medium","high","here",
        # Model names
        "gemini","deepseek","qwen","mistral","cohere","gemma","llama","claude",
        "openai","anthropic","chatgpt",
    }

    # Build title from prompt keywords and synthesis concepts
    # Wrapped in try/except — extraction failure must never prevent session save
    title = ""
    try:
        import re as _re
        blocks = prompt.split("+++")
        final_block = blocks[-1].strip() if blocks else prompt
        kw_tokens = _re.findall(r'\b[a-zA-Z]{4,}\b', final_block.lower())
        seen, keywords = set(), []
        for w in kw_tokens:
            if w not in SESSION_STOP and w not in seen:
                seen.add(w); keywords.append(w)
            if len(keywords) >= 5:
                break
        concepts = []
        if synthesis:
            c_tokens = _re.findall(r'\b[A-Z][a-z]{3,}\b', synthesis)
            freq = {}
            for t in c_tokens:
                tl = t.lower()
                if tl not in SESSION_STOP and tl not in CONCEPT_STOP:
                    freq[tl] = freq.get(tl, 0) + 1
            concepts = [t for t, _ in sorted(freq.items(), key=lambda x: -x[1])[:3]]
        ts_short = datetime.now(timezone.utc).strftime("%Y%m%d")
        kw_part  = " ".join(keywords[:4]) if keywords else "session"
        title    = kw_part
        if concepts:
            title += " \u2014 " + ", ".join(concepts)
        title += f" ({ts_short})"
    except Exception:
        title = datetime.now(timezone.utc).strftime("session-%Y%m%d-%H%M")

    session_id    = str(uuid.uuid4())
    timestamp     = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M")
    filename      = f"session_{timestamp}.md"
    prompt_label  = prompt.strip().replace("\n", " ")[:80]
    response_blocks = "\n\n".join(
        f"### {model.capitalize()}\n{text}" for model, text in responses.items() if text
    )
    synth_block = synthesis if synthesis else "<!-- Add synthesis notes here -->"
    # v1.8.21: a session launched with "Launch follow-up" records the session
    # it followed from. Behavioural trace of "what the researcher did next".
    parent_line = f"parent_session: {parent_session}\n" if parent_session else ""
    # v1.8.35: the Build / Balance / Challenge setting this prompt was fired
    # with (declared intent, for the spark graph). seeds: spark-graph
    disp_line = f"disposition: {disposition}\n" if disposition in ("build", "balance", "challenge") else ""
    # v1.8.39: sounding, and the line as fields a map can read. seeds: the-compass
    x, _fm = extra or {}, _clean_fm_value
    if x.get("sounding"):
        disp_line += "sounding: true\n"
    ln = x.get("line") or {}
    if ln:
        disp_line += f"line: {ln['form']}\nline_from: {_fm(ln['a'])}\n"
        if ln["form"] == "connect":
            disp_line += f"line_to: {_fm(ln['b'])}\nline_verb: {ln['verb']}\nline_sure: {ln['sure']}\n"
    # v1.8.40: which of his terms went, in which wording. seeds: phduffins
    _pv = lambda d: f"{d['id']}@" + (f"v{d['version']}" if d["definition"] else "undefined")
    if x.get("phduffins"):
        disp_line += "phduffins: " + "; ".join(_pv(d) for d in x["phduffins"]) + "\n"
    if x.get("phduffins_declined"):
        disp_line += "phduffins_declined: " + "; ".join(d["id"] for d in x["phduffins_declined"]) + "\n"
    if x.get("length") in _LENGTHS:   # v1.8.43
        disp_line += f"length: {x['length']}\n"
    if x.get("horse"):
        disp_line += f"horse_check: {_fm(x['horse'])}\n"
    if x.get("context_from"):
        disp_line += f"researcher_context: {_fm(x['context_from'])}\n"
    # v1.8.28: the researcher's reason for running the session, asked
    # when the prompt is fired (replaces the after-the-fact "What I did next").
    why_block = f"\n## Why I ran this\n{why.strip()}\n" if (why or "").strip() else ""
    # v1.8.29: what the council was given from the library, and the claim check
    # v1.8.35: who ticked each source (spark graph: who made the move).
    # Lines stay "- @key" first so older readers still find the key.
    # seeds: spark-graph
    _who = library_who or {}
    def _who_tag(k):
        w = _who.get(k, "")
        # v1.8.38: which pages were supplied, never the text
        pg = (library_pages or {}).get(k, "")
        return (f" (ticked by {w})" if w else "") + (f" · {pg}" if pg else "")
    if x.get("context"):   # what the models were told about the researcher
        why_block += f"\n## Researcher context sent\n{_esc_heads(x['context'])}\n"
    if x.get("phduffins") or x.get("phduffins_declined"):
        why_block += "\n## PhDuffins\n" + "".join(
            f"- {d['name']}: " + (f"sent with definition v{d['version']} ({d['defined_at'][:10]})" if d["definition"] else "sent as not yet defined") + "\n"
            for d in x.get("phduffins") or []) + "".join(f"- {d['name']}: in the prompt, left unticked; the council was not told it is yours\n" for d in x.get("phduffins_declined") or [])
    if library_keys:
        why_block += "\n## Library context supplied\n" + "\n".join(f"- @{k}{_who_tag(k)}" for k in library_keys) + "\n"
        if library_declined:
            why_block += ("\n## Library context declined\n" + "\n".join(
                f"- @{k} (ticked by the library check, unticked by you)" for k in library_declined) + "\n")
    elif library_declined:
        why_block += ("\n## Library context supplied\n- none: you unticked every match\n"
                      "\n## Library context declined\n" + "\n".join(
                f"- @{k} (ticked by the library check, unticked by you)" for k in library_declined) + "\n")
    elif library_ran:
        why_block += "\n## Library context supplied\n- none: the library check found no matching source (the models were told)\n"
    check_block = ("\n## Synthesis check\n" + "\n".join(
        (f"- ⚠ \"{f.get('term','')}\": {f.get('note','')}" if isinstance(f, dict)
         else f"- ⚠ the synthesis mentions \"{f}\"; no model response contains it") for f in synth_flags) + "\n") if synth_flags else ""
    if attr_flags:
        check_block += "\n## Attribution check\n" + "\n".join(
            f"- {a.get('model', '').capitalize()}: {a.get('cite', '')} — {a.get('note', '')}" for a in attr_flags) + "\n"
    if link_flags:
        check_block += "\n## Link check\n" + "\n".join(
            f"- {f['model'].capitalize()}, {f['pair']} ({f['kind']}): {f['note']}. \"{f['sentence']}\"" for f in link_flags) + "\n"
    if outside:
        check_block += "\n## Just outside the light\n" + "\n".join(
            f"- {o['model'].capitalize()}: {o['item']}" for o in outside) + "\n"
    canonical = f"""---
id: {session_id}
title: {title}
created_at: {datetime.now(timezone.utc).isoformat()}
models: {list(responses.keys())}
project: {project}
writing: {writing}
notes: {notes}
tags:
prompt_label: {prompt_label}
{disp_line}{parent_line}---

## Prompt
{prompt}
{why_block}
## Responses
{response_blocks}

## Synthesis
{synth_block}
{check_block}"""
    # v1.8.39: file names go by the minute, so a second prompt within the same
    # minute used to replace the first one's session. Quick soundings make that
    # likely. Only a session's own early file may be written over.
    own, filepath, i = x.get("early_path"), SESSIONS_DIR / filename, 2
    while filepath.exists() and filepath != own:
        filepath = SESSIONS_DIR / f"session_{timestamp}-{i}.md"
        i += 1
    try:
        filepath.write_text(canonical, encoding="utf-8")
    except Exception as e:
        import sys
        print(f"SESSION WRITE FAILED: {e}", file=sys.stderr, flush=True)
        raise
    return filepath


def _pages_note(m: dict) -> str:
    """"copied text: p. 112, p. 118 (and PDF p. 5-6 around it)" for a session file."""
    ps = m.get("passages") or []
    ar = sorted({n for p in ps for n in p.get("around") or []})
    return ("copied text: " + ", ".join(p["where"] or "no page" for p in ps)
            + (" (with surrounding text, PDF p. " + ", ".join(map(str, ar)) + ")" if ar else ""))


def _passage_choice(data: dict, files: list) -> tuple:
    """({file: [passage ids]}, {passage id: text around it}) from a request."""
    raw = data.get("library_passages")
    chosen = {f: [str(i) for i in v][:_PASSAGES_MAX] for f, v in raw.items() if f in files and isinstance(v, list)} \
        if isinstance(raw, dict) else {}
    want = data.get("library_around")
    want = {str(i) for i in want[:20]} if isinstance(want, list) else set()
    around = {}
    if want:
        for r in read_all_references():
            if r["_filename"] in files and r.get("pdf_file"):
                for p in r.get("source_passages") or []:
                    if p["id"] in want and p["id"] in chosen.get(r["_filename"], [p["id"]]):
                        a = _around(r["pdf_file"], p["text"])
                        if not a.get("error"):
                            around[p["id"]] = a
    return chosen, around


def _append_late_response(path, model: str, text: str):
    """v1.8.30: a cloud answer that arrived after synthesis goes into the
    saved session under Responses, marked "(arrived after synthesis)"."""
    try:
        path = Path(path)
        if not path.exists() or not text:
            return
        doc = path.read_text(encoding="utf-8")
        block = f"### {model.capitalize()} (arrived after synthesis)\n{text.strip()}\n\n"
        marker = "\n## Synthesis\n"
        if marker in doc:
            i = doc.index(marker)
            doc = doc[:i].rstrip("\n") + "\n\n" + block.rstrip("\n") + "\n" + doc[i:]
        else:
            doc = doc.rstrip("\n") + "\n\n" + block
        m = re.search(r"^models: (\[.*?\])$", doc, re.MULTILINE)
        if m:
            try:
                import ast as _ast
                lst = list(_ast.literal_eval(m.group(1)))
            except Exception:
                lst = None
            if lst is not None and model not in lst:
                lst.append(model)
                doc = doc[:m.start(1)] + repr(lst) + doc[m.end(1):]
        path.write_text(doc, encoding="utf-8")
    except Exception as e:
        import sys
        print(f"LATE RESPONSE APPEND FAILED: {e}", file=sys.stderr, flush=True)


def read_all_references() -> list:
    """Return every canonical reference as a list of dicts.

    Scans REFERENCES_DIR for .md files, parses YAML frontmatter into dict
    keys and extracts body sections (Abstract, Annotation, Argument
    Connection, Your Notes) into dedicated keys.  Skips unparseable files
    silently.  Results are sorted alphabetically by filename.

    Each dict includes '_filename' (the on-disk name) plus all frontmatter
    fields and the four body-section fields.
    """
    refs = []
    for filepath in sorted(REFERENCES_DIR.glob("*.md")):
        try:
            text = filepath.read_text(encoding="utf-8")
            if text.startswith("---"):
                parts = text.split("---", 2)
                if len(parts) >= 3:
                    meta = {}
                    for line in parts[1].strip().splitlines():
                        if ": " in line:
                            k, v = line.split(": ", 1)
                            meta[k.strip()] = _unquote_fm(v)
                    meta["_filename"] = filepath.name
                    if meta.get("source_type"):
                        meta["source_type"] = _one_type(meta["source_type"])
                    if _ref_eric(meta):
                        meta["eric_id"] = _ref_eric(meta)   # an ERIC link counts; the file is not touched
                    body = _tidy_logs(parts[2])   # v1.8.38: in memory; the file is put right on its next save
                    extract_section = _extract_section_text
                    meta["abstract"]             = extract_section(body, "Abstract")
                    meta["annotation"]          = extract_section(body, "Annotation")
                    meta["argument_connection"] = extract_section(body, "Argument Connection")
                    meta["user_notes"]           = extract_section(body, "Your Notes")
                    meta["connections"]          = extract_section(body, "Connections")
                    meta["imported_notes"]       = extract_section(body, "Imported notes")   # v1.8.36
                    meta["source_text"]          = extract_section(body, "Copied from source")   # v1.8.38
                    meta["source_passages"]      = _parse_passages(meta["source_text"])
                    # v1.8.36: import text that earlier versions hid behind a
                    # comment (BibTeX note in Your Notes, annote in Annotation).
                    # Fix offers to move it to Imported notes.
                    for _h, _mark, _k in (("Your Notes", "<!-- [import]", "_hidden_note"),
                                          ("Annotation", "<!-- [imported] -->", "_hidden_annote")):
                        _sp = _section_span(body, _h)
                        if _sp:
                            _raw = body[_sp[1]:_sp[2]].strip()
                            if _raw.startswith(_mark) and "-->" in _raw:
                                _rest = _raw.split("-->", 1)[1].strip()
                                if _rest:
                                    meta[_k] = _rest

                    # Sanitise url_doi: frontmatter may contain the literal string
                    # "None" from older Python writes (str(None)).  Normalise to "".
                    _raw_doi = (meta.get("url_doi") or "").strip()
                    if _raw_doi.lower() in ("none", "n/a", "-"):
                        meta["url_doi"] = ""

                    # Collapse legacy tags/themes into single keywords field
                    # Priority: keywords > tags > themes (body section)
                    if not meta.get("keywords"):
                        legacy_tags   = meta.get("tags", "")
                        legacy_themes = meta.get("themes", "") or extract_section(body, "Themes") or ""
                        meta["keywords"] = legacy_tags or legacy_themes
                    meta["keywords_list"] = [k.strip() for k in meta.get("keywords","").split(",") if k.strip()]
                    meta["keywords_junk"] = bool(_keywords_junk(meta.get("keywords", "")))
                    _ek, _es = _export_cite_key(meta)
                    meta["export_key"] = _ek
                    meta["export_key_source"] = _es
                    meta["export_key_differs"] = bool(_es == "stored" and _ek != (meta.get("cite_key") or "").strip())
                    meta["conn_list"]  = [ln.strip() for ln in (meta["connections"] or "").splitlines() if ln.strip() and not ln.strip().startswith("<!--")]
                    status_hist = extract_section(body, "Status History")
                    if status_hist:
                        lines = [l.strip() for l in status_hist.splitlines() if l.strip() and not l.startswith("<!--")]
                        meta["last_status_change"] = lines[-1].lstrip("- ").strip() if lines else ""
                    else:
                        meta["last_status_change"] = ""
                    edit_hist = extract_section(body, "Edit History")
                    if edit_hist:
                        lines = [l.strip() for l in edit_hist.splitlines() if l.strip() and not l.startswith("<!--")]
                        meta["last_edit"] = lines[-1].lstrip("- ").strip() if lines else ""
                    else:
                        meta["last_edit"] = ""
                    refs.append(meta)
        except Exception:
            pass

    # v1.8.21: audit flags are computed live rather than trusted from the
    # values stored at create time. Stored flags went stale on every edit and
    # never picked up new rules. Cheap: regex checks over a few hundred refs.
    try:
        link_issues = _audit_cited_via(refs)
        doi_issues = _doi_audit([_tidy(r) for r in refs])   # v1.8.56: a DOI for another work was only known in Audit tools (seeds: one-audit)
        _rank = {"critical": 3, "warning": 2, "noise": 1}
        for meta in refs:
            iss = _audit_ref(_tidy(meta)) + link_issues.get(meta.get("_filename", ""), []) + doi_issues.get(meta.get("_filename", ""), [])
            w = max((_rank.get(i["severity"], 0) for i in iss), default=0)
            meta["audit_worst"]  = {3: "critical", 2: "warning", 1: "noise", 0: "clean"}[w]
            meta["audit_issues"] = json.dumps(iss)
    except Exception:
        pass
    return refs


def call_ollama(model_str: str, prompt: str, unload_after: bool = True, num_predict: int = -1, num_ctx: int = 0) -> str:
    """Send a non-streaming prompt to the local Ollama instance and return the response text.

    When unload_after is True (default), sets keep_alive=0 so the model is
    evicted from VRAM immediately -- prevents memory pressure when cycling
    through the council.  num_predict caps token output (-1 = model default).
    num_ctx is the context window. Left at 0, a short prompt uses Ollama's
    default; a long one gets a window sized to it (v1.8.37), because Ollama
    otherwise drops the start of the prompt without saying so. This covers
    every local call: council seats, all synthesis modes, imports.
    """
    import urllib.request as _ur
    if not num_ctx and len(prompt or "") > _CTX_AUTO_CHARS:
        num_ctx = _ctx_for(prompt)
    payload = json.dumps({
        "model":      model_str,
        "prompt":     prompt,
        "stream":     False,
        "keep_alive": 0 if unload_after else "5m",
        "options":    dict(({"num_predict": num_predict} if num_predict > 0 else {}),
                           **({"num_ctx": int(num_ctx)} if num_ctx and num_ctx > 0 else {}))
    }).encode()
    req = _ur.Request(f"{OLLAMA_BASE}/api/generate", data=payload, headers={"Content-Type": "application/json"})
    with _ur.urlopen(req, timeout=600 if num_ctx > 8192 else 300) as r:   # long reads take longer
        return json.loads(r.read()).get("response", "")


# Above this many characters a prompt plus its answer may not fit a
# 4,096-token window (about 2,600 tokens of prompt + 1,500 of answer).
_CTX_AUTO_CHARS = 8300


def _fit_texts(texts: dict, budget: int) -> tuple:
    """(texts, shortened names) so the total stays within budget characters.
    Short texts are kept whole; the longest are cut to one common length, and
    each cut is marked in the text."""
    if sum(len(t) for t in texts.values()) <= budget:
        return dict(texts), []
    left, cap, sizes = budget, 0, sorted(len(t) for t in texts.values())
    for i, n in enumerate(sizes):
        cap = left // (len(sizes) - i)
        if n > cap:
            break
        left -= n
    cut = [k for k, t in texts.items() if len(t) > cap]
    return {k: (t[:cap].rstrip() + "\n[shortened to fit]" if k in cut else t) for k, t in texts.items()}, cut


def run_synthesis(prompt: str, responses: dict, synthesis_model: str = "deepseek", synth_mode: str = "survey") -> str:
    """Run a local-model synthesis pass over the multi-model council responses.

    Takes the original prompt and a dict of {model_name: response_text},
    strips any <think> reasoning chains, then asks the synthesis model to
    produce a cross-model summary.  synth_mode controls the instruction
    framing ('survey' for broad review, 'challenge' for adversarial, etc.).

    Returns the raw synthesis text string.
    """
    settings  = load_settings()
    local_cfg = settings.get("models", {}).get("local", {})
    model_map = {
        "deepseek": local_cfg.get("reasoning",  "deepseek-r1:8b"),
        "qwen":     local_cfg.get("asia",       "qwen2.5:14b"),
        "mistral":  local_cfg.get("europe",     "mistral:7b"),
        "gemma":    local_cfg.get("multimodal", "gemma4:latest"),
        "llama":    local_cfg.get("general",    "llama3.1:8b"),
        "cohere":   local_cfg.get("canadian",   "command-r7b:latest"),
    }
    model_str = model_map.get(synthesis_model, local_cfg.get("reasoning", "deepseek-r1:8b"))

    # Strip <think>...</think> reasoning chains before synthesis
    # DeepSeek R1 exposes chain-of-thought in <think> tags — useful for the
    # researcher's own response cards but noise in synthesis input.
    import re as _re
    def strip_think(text: str) -> str:
        return _re.sub(r'<think>.*?</think>', '', text, flags=_re.DOTALL).strip()

    # Build response block with actual model names — explicit so synthesis
    # model cannot invent labels. The model names in brackets ARE the names
    # the synthesis must use when attributing claims.
    model_names = list(responses.keys())
    # v1.8.37: the answers must fit the local window with the prompt and the
    # instructions; the longest are shortened, and the result says which.
    _texts, _short = _fit_texts({m: _split_outside(strip_think(t))[0] for m, t in responses.items() if t},
                                max(12000, _CTX_MAX_CHARS - len(prompt) - 2500))
    response_block = "\n\n".join(f"[{model.upper()}]\n{text}" for model, text in _texts.items())
    names_list = ", ".join(m.upper() for m in model_names)

    if synth_mode == "prompt_pressure":
        # Prompt Pressure Test — examines the researcher's position before firing.
        # Target is the argument being made, not the generic shape of the question.
        # The +++ separator layers are deliberate context stacking — read them as
        # evidence of the researcher's existing thinking, not as padding.
        # Do not produce rubric output. Do not assume ignorance.
        # Find where the argument is weakest and push there specifically.
        synth_prompt = f"""You are a dissertation examiner who has read this researcher's work before. You are not introducing yourself to their ideas — you are pressure-testing an argument you already know is sophisticated.

The researcher may have used +++ to stack context layers. Everything before the last +++ is prior thinking they are bringing into this prompt. Read it as evidence of what they already know. Do not tell them what they already know.

RESEARCHER'S PROMPT (with any context layers):
{prompt}

Your job: find the load-bearing assumptions in this specific argument and push on the ones most likely to crack. Do not list generic gaps. Do not explain what academic rigour requires in the abstract. Engage with what is actually being claimed here.

Output exactly three sections. No preamble. No numbered lists. No meta-commentary. Write in direct prose — one or two sharp sentences per point, not a rubric.

## ASSUMED
What is this argument taking for granted that it cannot afford to take for granted? Name the specific assumption and why it is doing too much work here.

## UNASKED
What question does this argument most need to answer that it is currently avoiding? Not what is generically missing — what would destabilise this specific claim if left unaddressed.

## EXAMINER CHALLENGES
What would an examiner who knows this field say to this researcher's face — not to a generic student? What is the sharpest, most specific pushback on the argument as constructed?

Three sections only. No preamble. Be the examiner who has read the work, not the one who hasn't."""

    elif synth_mode == "pressure":
        synth_prompt = f"""You are a research pressure-tester. A researcher brought a half-formed idea and sent it through multiple AI models. Your job is not to summarize — assess what happened to the idea.

IMPORTANT: The models that responded are: {names_list}
When attributing a claim, use ONLY these names. Do not invent labels like CONVERSUS, COUNTERPOINTS, or ABSTRACT.
Output exactly three sections with these exact headers. No preamble. No restarts. No meta-commentary.

RESEARCHER'S PROMPT:
{prompt}

MODEL RESPONSES:
{response_block}

## SURVIVED
What held up under scrutiny across multiple responses? What did the models reinforce or leave standing?

## DESTABILIZED
What got contradicted, complicated, or weakened? Name which model (from {names_list}) challenged what.

## STILL OPEN
What remains genuinely unresolved? What did none of the models reach?

Be direct. No preamble. Output the three ## sections only."""

    else:
        synth_prompt = f"""You are a research synthesis engine. A researcher asked a question and received responses from multiple AI models. Synthesize into a single analytical summary.

IMPORTANT: The models that responded are: {names_list}
When attributing a claim, use ONLY these exact names. Do not invent labels like CONVERSUS, COUNTERPOINTS, ABSTRACT, PERFORMANCE, or CONVERSATION.
Output exactly four sections with these exact headers. No preamble. No restarts. No meta-commentary. No "Okay, here is..." introduction.

RESEARCHER'S QUESTION:
{prompt}

MODEL RESPONSES:
{response_block}

## CONSENSUS
What do the models agree on?

## DIVERGENCE
Where do they differ? Name which model (from {names_list}) said what.

## UNIQUE CONTRIBUTIONS
What does each model add that others missed? Name each model from {names_list}.

## ABSENT VOICES
What important angles did none of the models address?

Output the four ## sections only. No preamble. No restarts."""

    try:
        raw = call_ollama(model_str, synth_prompt)
        # Strip any <think> tags that leak into synthesis output itself
        out = strip_think(raw)
        if _short and synth_mode != "prompt_pressure":
            out += ("\n\n(Marginalia: the synthesis read shortened answers from "
                    + ", ".join(m.capitalize() for m in _short) + ", which were too long to fit in full.)")
        return out
    except Exception as e:
        return f"Synthesis unavailable — {synthesis_model} error: {e}"


# ─── Import parsers ───────────────────────────────────────────────────────────

def parse_csv_import(text: str) -> list:
    """Parse a CSV string into a list of reference dicts for import.

    Supports flexible column headers via field_map -- e.g. 'author' or
    'authors' both map to the 'authors' key.  Unknown columns are ignored.
    """
    records = []
    reader = csv.DictReader(io.StringIO(text))
    field_map = {
        "title": ["title"], "authors": ["authors", "author"],
        "year": ["year"], "source_type": ["source_type", "type", "sourcetype"],
        "url_doi": ["url_doi", "doi", "url"],
        "journal": ["journal", "container-title", "publication", "source"],
        "volume": ["volume", "vol"],
        "issue": ["issue", "number"],
        "pages": ["pages", "page"],
        "publisher": ["publisher"],
        "isbn": ["isbn", "isbn13", "isbn10"],
        "verification_status": ["verification_status", "status"],
        "physical_holding": ["physical_holding", "holding"],
        "holding_location": ["holding_location", "location"],
        "annotation": ["annotation"],
        "imported_notes": ["notes", "note"],   # v1.8.36: was read into the annotation
        "abstract": ["abstract"],   # v1.8.30: was read into the annotation
        "argument_connection": ["argument_connection", "argument"],
        "tags": ["tags", "keywords"],
        "themes": ["themes", "subject"],
        "connections": ["connections", "projects"],
        "accessed": ["accessed", "urldate", "retrieved", "access_date", "accessed_date"],
    }
    for row in reader:
        if not any(row.values()):
            continue
        norm = {k.lower().strip(): v for k, v in row.items()}
        rec = {}
        for canonical_key, aliases in field_map.items():
            for alias in aliases:
                if alias in norm and norm[alias].strip():
                    rec[canonical_key] = norm[alias].strip()
                    break
        if rec.get("tags") or rec.get("themes"):
            rec["keywords_source"] = "file"
        if rec.get("title"):
            records.append(rec)
    return records


_BIB_TYPE_MAP = {
    "article": "journal", "book": "book", "inbook": "chapter",
    "incollection": "chapter", "inproceedings": "conference paper",
    "conference": "conference paper", "proceedings": "conference paper",
    "phdthesis": "thesis", "mastersthesis": "thesis", "thesis": "thesis",
    "techreport": "report", "report": "report",
    "online": "web", "electronic": "web", "www": "web",
    "misc": "other", "unpublished": "other",
}


def _bib_entry_type(entry_type: str) -> tuple:
    """Map a BibTeX entry type to (source_type, genre). Shared by both parsers."""
    t = (entry_type or "").strip().lower()
    genre = {"mastersthesis": "Master's thesis", "phdthesis": "PhD thesis"}.get(t, "")
    return _BIB_TYPE_MAP.get(t, "other"), genre


# ─── LaTeX accents in imported BibTeX (v1.8.32) ──────────────────────────────
# Zotero, Google Scholar and Gemini write {\'e}, \"{o}, {\c{c}}, \ss. Import
# decodes them to the characters (accented, Müller, Françoise), so titles and
# names match the rest of the library and the duplicate check.
_LATEX_ACCENT = {"'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303",
                 "=": "\u0304", ".": "\u0307", "u": "\u0306", "v": "\u030c", "H": "\u030b",
                 "c": "\u0327", "k": "\u0328", "r": "\u030a"}
_LATEX_SPECIAL = {"ss": "ß", "o": "ø", "O": "Ø", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ",
                  "aa": "å", "AA": "Å", "l": "ł", "L": "Ł", "i": "ı", "j": "ȷ"}
_LATEX_SYM_ACC = re.compile(r"\\([\'`^\"~=.])\s*(?:\{\s*(\\?[A-Za-z]{1,2})\s*\}|(\\?[A-Za-z]))")
_LATEX_LET_ACC = re.compile(r"\\([uvHckr])(?:\s*\{\s*(\\?[A-Za-z]{1,2})\s*\}|\s+([A-Za-z]))")
_LATEX_SPEC_RE = re.compile(r"\\(ss|ae|AE|oe|OE|aa|AA|[oOlLij])(?![A-Za-z])\s?")


def _latex_decode(text: str) -> str:
    """{\\'e} -> é, \\ss -> ß, \\& -> &. Leaves anything it does not know."""
    t = str(text or "")
    if "\\" not in t:
        return t
    def base(ch):
        if ch.startswith("\\"):
            return {"i": "i", "j": "j"}.get(ch[1:], _LATEX_SPECIAL.get(ch[1:], ch[1:]))
        return ch
    def acc(m):
        b = base(m.group(2) or m.group(3) or "")
        return unicodedata.normalize("NFC", b[:1] + _LATEX_ACCENT[m.group(1)] + b[1:])
    for _ in range(2):   # nested forms: {\'{\i}}
        t = _LATEX_SYM_ACC.sub(acc, t)
        t = _LATEX_LET_ACC.sub(acc, t)
    t = _LATEX_SPEC_RE.sub(lambda m: _LATEX_SPECIAL[m.group(1)], t)
    t = re.sub(r"\\([&%$#_])", r"\1", t)
    t = re.sub(r"\{([^\W\d_])\}", r"\1", t)        # {é} -> é
    return t


def _bib_people(raw: str) -> str:
    """BibTeX "A and B" -> "A; B", accents decoded, tokens normalised."""
    if not raw:
        return ""
    return _normalise_author_tokens("; ".join(_split_bib_and(_latex_decode(raw))))



def _bf(src, name: str) -> str:
    """One plain BibTeX field, from either parser, on one line without braces."""
    v = src(name) if callable(src) else src.get(name, "")
    return re.sub(r"\s+", " ", str(v or "").replace("{", "").replace("}", "")).strip()


def _bib_more(rec: dict, src) -> None:
    """v1.8.52: BibLaTeX and older names for fields Marginalia already has.
    Zotero and Zettlr write several of these; they used to be dropped."""
    g = lambda *names: next((v for v in (_bf(src, n) for n in names) if v), "")
    def blank(field, value):
        if value and not str(rec.get(field) or "").strip():
            rec[field] = value
    sub = g("subtitle")
    if sub and rec.get("title") and sub.lower() not in rec["title"].lower():
        rec["title"] = rec["title"].rstrip(" :") + ": " + _latex_decode(sub)
    raw = str((src("translator") if callable(src) else src.get("translator", "")) or "")
    blank("translator", _bib_people(re.sub(r"\s+", " ", raw)))
    link = g("url") if "worldcat.org" in g("url").lower() else ""
    blank("oclc", _norm_oclc(g("oclc", "oclcnumber")) or _norm_oclc(link))
    if rec.get("imported_notes"):   # LaTeX marks in a note: \\textit{x}, ``quotes'', pp. 1--2
        t = re.sub(r"\\(?:textit|emph|textbf|textsc|textrm)\s*\{([^{}]*)\}", r"\1", rec["imported_notes"])
        rec["imported_notes"] = t.replace("``", "\u201c").replace("''", "\u201d").replace("--", "\u2013")
    blank("journal", _latex_decode(g("journaltitle", "maintitle")))
    blank("issue", g("issue"))
    blank("publisher", _latex_decode(g("organization", "howpublished")) if not re.match(r"^(?:\\url|https?:)", g("organization", "howpublished")) else "")
    blank("article_number", g("eid"))
    y = re.match(r"\d{3,4}", g("origdate", "origyear"))
    blank("original_year", y.group(0) if y else "")
    blank("event_title", _latex_decode(g("eventtitle")))
    blank("event_place", _latex_decode(g("venue")))
    blank("event_date", _norm_event_date(g("eventdate") or (g("date") if rec.get("event_title") and len(g("date")) > 7 else "")))   # our own export uses date
    kind = g("type")
    if rec.get("source_type") in ("thesis", "report") and kind:
        rec["genre"] = {"phdthesis": "PhD thesis", "mathesis": "Master's thesis", "mastersthesis": "Master's thesis", "techreport": "Technical report"}.get(kind.lower(), _latex_decode(kind))
    ep, et = g("eprint"), g("eprinttype", "archiveprefix").lower()
    if ep and (et == "arxiv" or re.fullmatch(r"\d{4}\.\d{4,5}(?:v\d+)?", ep)):
        blank("url_doi", "https://arxiv.org/abs/" + ep)
    elif ep and et == "eric":
        blank("eric_id", _eric_id(ep))
    elif ep and et == "jstor":
        blank("url_doi", "https://www.jstor.org/stable/" + ep)


def parse_bibtex_import(text: str) -> list:
    """Parse BibTeX-formatted text into a list of reference dicts for import.

    Uses bibtexparser when available, falls back to _parse_bibtex_minimal().
    Maps BibTeX entry types to Marginalia source_types, converts 'and'-separated
    authors to semicolons, and preserves the original cite key (the entry ID).
    Handles note/annote → ## Your Notes, abstract → ## Abstract.
    Multi-line values handled properly via brace-depth tracking in fallback.
    """
    try:
        import bibtexparser
        try:
            # v1: keep @online / @report etc. (default parser drops "non-standard" types silently)
            from bibtexparser.bparser import BibTexParser
            _parser = BibTexParser(common_strings=True, ignore_nonstandard_types=False)
            db = bibtexparser.loads(text, parser=_parser)
        except TypeError:
            db = bibtexparser.loads(text)
        _entries = db.entries
    except Exception:
        # ImportError (not installed) or AttributeError (bibtexparser v2,
        # which has no loads()) both fall back to the minimal parser.
        return _parse_bibtex_minimal(text)
    records = []
    for entry in _entries:
        entry = {k: (_latex_decode(v) if isinstance(v, str) and k not in ("ID", "ENTRYTYPE", "author", "editor") else v)
                 for k, v in entry.items()}
        authors = _bib_people(entry.get("author", ""))
        editors = _bib_people(entry.get("editor", ""))   # v1.8.32: editors were dropped
        _stype, _genre = _bib_entry_type(entry.get("ENTRYTYPE", ""))
        abstract   = strip_jats(entry.get("abstract", "").strip())
        annote_raw = entry.get("annote", "").strip()
        note_raw   = entry.get("note", "").strip()
        annotation = f"<!-- [imported] -->\n\n{annote_raw}" if annote_raw else ""
        note       = ""   # v1.8.36: the note field goes to Imported notes (was hidden in Your Notes)
        imported   = _clean_imported_note(_latex_decode(note_raw)) if note_raw else ""
        truncated = (note and len(note) > 50 and note[-1] not in '.!?') or \
                    (abstract and len(abstract) > 50 and abstract[-1] not in '.!?') or \
                    (annotation and len(annotation) > 50 and annotation[-1] not in '.!?')
        _kw = normalise_keywords(entry.get("keywords", ""))
        rec = {
            "title":        entry.get("title", "").replace("{", "").replace("}", ""),
            "authors":      authors,
            "year":         entry.get("year", ""),
            "source_type":  _stype,
            "genre":        _genre,
            "url_doi":      entry.get("doi", "") or entry.get("url", ""),
            "journal":      entry.get("journal", "") or entry.get("booktitle", ""),
            "volume":       entry.get("volume", ""),
            "issue":        entry.get("number", ""),
            "pages":        entry.get("pages", "").replace("--", "–"),
            # Reports carry their issuer in `institution`, theses in `school`.
            "publisher":    entry.get("publisher", "") or entry.get("institution", "") or entry.get("school", ""),
            "isbn":         _norm_isbn(entry.get("isbn", "")),
            "abstract":     abstract,
            "annotation":   annotation,
            "user_notes":   note,
            "imported_notes": imported,
            "keywords":     _kw,
            "keywords_source": "file" if _kw else "",
            "accessed":     entry.get("urldate", ""),
            "date":         entry.get("date", ""),
            "needs_review": truncated,
            "editors":      editors,
            "edition":      _norm_edition(_bf(entry, "edition")), "chapter_number": _norm_chapter(_bf(entry, "chapter")),   # v1.8.52: were dropped
            "publisher_place": _bf(entry, "address") or _bf(entry, "location"),
        }
        _bib_more(rec, entry)
        if editors and not authors:
            rec["authors"], rec["editors"], rec["authors_are_editors"] = editors, "", "true"   # edited book
        # Preserve the BibTeX entry's own cite key so the researcher keeps
        # their existing citation identifiers through import/export round-trips.
        bib_id = entry.get("ID", "").strip()
        if bib_id:
            rec["cite_key"] = bib_id
        if rec["title"]:
            records.append(rec)
    return records


def _parse_bibtex_minimal(text: str) -> list:
    """Fallback BibTeX parser when bibtexparser is not installed.

    v1.8.21 fix: the field regexes contained a literal backspace character
    (0x08) where a \\b word boundary was meant, so no field ever matched and
    every entry was dropped for "no title" (the Dec 1 block F finding).

    Handles multi-line field values by tracking brace depth — the previous regex
    version stopped at first newline, silently truncating Claude annotations.
    Extracts the entry cite key from @type{citekey, ...} format.
    """
    import re
    records = []
    entries = re.findall(r'@\w+\{[^@]+', text, re.DOTALL)
    for entry in entries:
        def field(name):
            m = re.search(rf'\b{name}\s*=\s*\{{', entry, re.IGNORECASE)
            if m:
                start = m.end()
                depth, i = 1, start
                while i < len(entry) and depth > 0:
                    if entry[i] == '{': depth += 1
                    elif entry[i] == '}': depth -= 1
                    i += 1
                val = entry[start:i-1].strip()
                return _latex_decode(re.sub(r'\s+', ' ', val))
            m2 = re.search(rf'\b{name}\s*=\s*"([^"]*)"', entry, re.IGNORECASE | re.DOTALL)
            return _latex_decode(re.sub(r'\s+', ' ', m2.group(1).strip())) if m2 else ""
        authors = _bib_people(field("author"))
        editors = _bib_people(field("editor"))   # v1.8.32
        _etype = re.match(r'@(\w+)\{', entry)
        _stype, _genre = _bib_entry_type(_etype.group(1) if _etype else "")
        abstract   = strip_jats(field("abstract").strip())
        annote_raw = field("annote").strip()
        note_raw   = field("note").strip()
        annotation = f"<!-- [imported] -->\n\n{annote_raw}" if annote_raw else ""
        note       = ""   # v1.8.36: the note field goes to Imported notes (was hidden in Your Notes)
        imported   = _clean_imported_note(_latex_decode(note_raw)) if note_raw else ""
        truncated = (note and len(note) > 50 and note[-1] not in '.!?') or \
                    (abstract and len(abstract) > 50 and abstract[-1] not in '.!?') or \
                    (annotation and len(annotation) > 50 and annotation[-1] not in '.!?')
        _kw = normalise_keywords(field("keywords"))
        rec = {
            "title":        field("title").replace("{","").replace("}",""),
            "authors":      authors,
            "year":         field("year"),
            "source_type":  _stype,
            "genre":        _genre,
            "url_doi":      field("doi") or field("url"),
            "journal":      field("journal") or field("booktitle"),
            "volume":       field("volume"),
            "issue":        field("number"),
            "pages":        field("pages").replace("--", "–"),
            "publisher":    field("publisher") or field("institution") or field("school"),
            "isbn":         _norm_isbn(field("isbn")),
            "abstract":     abstract,
            "annotation":   annotation,
            "user_notes":   note,
            "imported_notes": imported,
            "keywords":     _kw,
            "keywords_source": "file" if _kw else "",
            "accessed":     field("urldate"),
            "date":         field("date"),
            "needs_review": truncated,
            "editors":      editors,
            "edition":      _norm_edition(_bf(field, "edition")), "chapter_number": _norm_chapter(_bf(field, "chapter")),   # v1.8.52: were dropped
            "publisher_place": _bf(field, "address") or _bf(field, "location"),
        }
        _bib_more(rec, field)
        if editors and not authors:
            rec["authors"], rec["editors"], rec["authors_are_editors"] = editors, "", "true"   # edited book
        # Extract cite key from @type{citekey, ...}
        ck_match = re.match(r'@\w+\{([^,]+)', entry)
        if ck_match:
            rec["cite_key"] = ck_match.group(1).strip()
        if rec["title"]:
            records.append(rec)
    return records

def parse_ris_import(text: str) -> list:
    """Parse RIS-formatted text into a list of reference dicts for import.

    Handles standard RIS tags (TY, AU, TI, PY, DO, etc.).  Each ER tag
    terminates a record.  Multiple AU lines are joined with semicolons.
    """
    type_map = {"JOUR": "journal", "BOOK": "book", "CHAP": "chapter", "CONF": "conference", "CPAPER": "conference",
                "THES": "thesis", "RPRT": "report", "ELEC": "web", "WEB": "web", "GEN": "other"}
    records, current, authors = [], {}, []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line == "ER  -":
            if current.get("title"):
                current["authors"] = "; ".join(authors)
                if current.get("keywords"):
                    current["keywords_source"] = "file"
                if "_sp" in current:
                    current.setdefault("pages", current["_sp"])
                    del current["_sp"]
                records.append(current)
            current, authors = {}, []
            continue
        if len(line) < 6 or line[2:6] != "  - ":
            continue
        tag, val = line[:2].strip(), line[6:].strip()
        if tag == "TY":   current["source_type"] = type_map.get(val, "other")
        elif tag in ("TI","T1"): current["title"] = val
        elif tag in ("A2", "ED") and current.get("source_type") in ("chapter", "conference"):   # v1.8.52: were read as authors
            current["editors"] = "; ".join(x for x in (current.get("editors", ""), val) if x)
        elif tag in ("AU","A1","A2"): authors.append(val)
        elif tag == "ET": current["edition"] = _norm_edition(val)
        elif tag == "CY": current["publisher_place"] = val
        elif tag == "SE" and current.get("source_type") == "chapter": current["chapter_number"] = _norm_chapter(val)
        elif tag in ("PY","Y1"): current["year"] = val[:4]
        elif tag == "DO": current["url_doi"] = val
        elif tag in ("AN", "ID") and _eric_id(val): current["eric_id"] = _eric_id(val)   # v1.8.47
        elif tag == "UR": current.setdefault("url_doi", val)
        elif tag in ("JO","JF","T2","BT"): current.setdefault("journal", val)
        elif tag == "VL": current["volume"] = val
        elif tag == "IS": current["issue"] = val
        elif tag == "SP": current["_sp"] = val
        elif tag == "EP": current["pages"] = current.get("_sp", "") + "–" + val if current.get("_sp") else val
        elif tag == "PB": current["publisher"] = val
        elif tag == "SN" and _norm_isbn(val): current.setdefault("isbn", _norm_isbn(val))   # SN is ISSN for journals; only ISBNs pass
        elif tag == "AB": current["abstract"] = val   # v1.8.30: was the annotation
        elif tag == "KW": current["keywords"] = (current.get("keywords","") + ", " + val).strip(", ")
        elif tag == "N1":   # v1.8.36: notes go to Imported notes (were Argument Connection)
            _n1 = _clean_imported_note(val)
            if _n1:
                current["imported_notes"] = (current.get("imported_notes", "") + "\n\n" + _n1).strip()
        elif tag == "Y2": current["accessed"] = val
    return records


def lookup_doi(doi: str) -> dict:
    """CrossRef first; on any failure, doi.org content negotiation (v1.8.24).

    A CrossRef 404 usually means the DOI belongs to another registration
    agency (DataCite: Zenodo, OSF, repositories, theses; mEDRA; JaLC).
    doi.org answers for every agency when asked for CSL JSON. If doi.org
    also says 404, the DOI is not registered anywhere: probably mistyped.
    The result carries "_source" so history and the Fix panel name it.
    """
    res = _lookup_crossref(doi)
    if not res.get("_error"):
        res["_source"] = "CrossRef"
        return res
    alt = _lookup_doi_csl(doi)
    if not alt.get("_error"):
        return alt
    if "404" in alt["_error"] and "404" in res["_error"]:
        return {"_error": "this DOI is not registered anywhere (CrossRef and doi.org both: not found). "
                          "It is probably mistyped: use Find DOI, or tick No DOI exists.", "url_doi": res.get("url_doi", doi)}
    return {"_error": f"CrossRef: {res['_error']}; doi.org: {alt['_error']}", "url_doi": res.get("url_doi", doi)}


_ERIC_FIELDS = ("id,title,author,source,sourceid,publicationdateyear,description,subject,publicationtype,peerreviewed,"
                "isbn,issn,publisher,url,e_fulltextauth,institution")


def _eric_get(search: str, rows: int = 1) -> list:
    """Records from ERIC's public API (no key). Raises with a plain reason."""
    import urllib.request as _ur, urllib.parse as _up
    last = None
    for extra in ({"fields": _ERIC_FIELDS}, {}):   # without the list if it is refused
        q = _up.urlencode({"search": search, "format": "json", "start": 0, "rows": rows, **extra})
        try:
            with _ur.urlopen(_ur.Request("https://api.ies.ed.gov/eric/?" + q, headers={"User-Agent": f"Marginalia/{APP_VERSION}", "Accept": "application/json"}), timeout=15) as r:
                docs = (json.loads(r.read(4_000_000)).get("response") or {}).get("docs")
            if isinstance(docs, list):
                return [d for d in docs if isinstance(d, dict)]
            last = "the answer had no records in it"
        except Exception as e:
            last = str(e)
    raise RuntimeError(f"ERIC didn't answer as expected: {str(last)[:160]}")


def _eric_rec(doc: dict) -> dict:
    """An ERIC record in Marginalia's fields (same shape as lookup_doi)."""
    one = lambda v: str((v[0] if v else "") if isinstance(v, list) else (v or "")).strip()
    many = lambda v: [str(x).strip() for x in (v if isinstance(v, list) else [v] if v else []) if str(x).strip()]
    eid = _eric_id(one(doc.get("id")))
    kinds = " | ".join(many(doc.get("publicationtype"))).lower()
    kind = "journal" if eid.startswith("EJ") or "journal articles" in kinds else "thesis" if "dissertation" in kinds else \
        "book" if "books" in kinds else "conference presentation" if "speeches/meeting" in kinds else "report" if "reports" in kinds else "other"
    sid = one(doc.get("sourceid"))
    part = lambda rx: (re.search(rx, sid) or [None, ""])[1]
    pages = part(r"\bp(\d+(?:-\d+)?)\b")
    if "-" in pages:   # ERIC shortens the second number: p101-09
        x, y = pages.split("-")
        pages = x + "-" + (x[:len(x) - len(y)] + y if len(y) < len(x) else y)
    source, pub = one(doc.get("source")), one(doc.get("publisher"))
    if kind == "journal":
        pub = ""   # not printed for an article, and ERIC's holds a postal address
    else:
        pub = re.split(r"(?<!Ltd)(?<!Inc)(?<!Co)(?<!St)\. |;", source if source and source.lower() != "online submission" else pub)[0].strip(" .")[:120]
    url = one(doc.get("url"))
    doi = _norm_doi(url) if "10." in url else ""
    full = one(doc.get("e_fulltextauth")).upper() in ("T", "TRUE", "1")
    page = f"https://files.eric.ed.gov/fulltext/{eid}.pdf" if full else _eric_page(eid)
    ab = re.sub(r"\s*\[(?:ABSTRACT FROM AUTHOR|Author)\]\s*$", "", one(doc.get("description")), flags=re.I)
    return {"title": _decode_entities(one(doc.get("title"))), "authors": _decode_entities("; ".join(many(doc.get("author")))),
            "year": one(doc.get("publicationdateyear"))[:4], "source_type": kind, "journal": _decode_entities(source) if kind == "journal" else "",
            "volume": part(r"\bv(\d[\w-]*)"), "issue": part(r"\bn(\d[\w-]*)"), "pages": pages, "publisher": _decode_entities(pub),
            "genre": "PhD thesis" if "doctoral" in kinds else "Master's thesis" if "master" in kinds else "",
            "isbn": next((i for i in (_norm_isbn(x) for x in many(doc.get("isbn"))) if i), ""),
            "abstract": _decode_entities(strip_jats(ab)) if ab else "", "abstract_source": "ERIC" if ab else "",
            "keywords": ", ".join(many(doc.get("subject"))), "keywords_source": "eric" if doc.get("subject") else "",
            "eric_id": eid, "url_doi": doi or (page if eid.startswith("ED") else ""), "doi": doi, "full_text": full,
            "peer_reviewed": one(doc.get("peerreviewed")).upper() in ("T", "TRUE", "1"), "_source": "ERIC"}


def lookup_eric(eid: str) -> dict:
    """One ERIC record by its number, or {"_error"}."""
    try:
        docs = _eric_get(f'id:"{eid}"')
    except RuntimeError as e:
        return {"_error": str(e)}
    doc = next((d for d in docs if _eric_id((d.get("id") or [""])[0] if isinstance(d.get("id"), list) else d.get("id")) == eid), None)
    return _eric_rec(doc) if doc else {"_error": f"ERIC has no record {eid}. Check the number"}


def _lookup_doi_csl(doi: str) -> dict:
    """Any registration agency, via https://doi.org/<doi> with Accept: CSL JSON."""
    import urllib.request as _ur, urllib.parse as _up
    d = _norm_doi(doi) or doi.strip()
    try:
        req = _ur.Request("https://doi.org/" + _up.quote(d, safe="/:;()._-"),
                          headers={"Accept": "application/vnd.citationstyles.csl+json",
                                   "User-Agent": f"Marginalia/{APP_VERSION} (mailto:research@marginalia.local)"})
        with _ur.urlopen(req, timeout=12) as r:
            m = json.loads(r.read())
    except Exception as e:
        return {"_error": str(e), "url_doi": d}
    def first(v):
        return (v[0] if v else "") if isinstance(v, list) else (v or "")
    auths = "; ".join(("{" + a["literal"] + "}") if a.get("literal") else f"{a.get('family','')}, {a.get('given','')}".strip(", ")
                      for a in (m.get("author") or []) if isinstance(a, dict))
    year = ""
    for k in ("issued", "published-print", "published", "published-online"):
        try:
            year = str((m.get(k) or {}).get("date-parts", [[None]])[0][0] or "")
        except Exception:
            year = ""
        if year:
            break
    type_map = {"article-journal": "journal", "book": "book", "chapter": "chapter", "paper-conference": "conference",
                "thesis": "thesis", "report": "report", "article": "preprint", "webpage": "web", "post-weblog": "web"}
    abstract = str(m.get("abstract") or "")
    isbns = m.get("ISBN") or []
    isbns = isbns if isinstance(isbns, list) else [isbns]
    kw = m.get("keyword") or m.get("subject") or ""
    kw = ", ".join(kw) if isinstance(kw, list) else str(kw)
    return {
        "title": _decode_entities(str(first(m.get("title")))),
        "authors": _decode_entities(auths),
        "year": year,
        "source_type": type_map.get(m.get("type", ""), "other"),
        "url_doi": _norm_doi(d) or d,
        "journal": _decode_entities(str(first(m.get("container-title")))),
        "volume": str(m.get("volume") or ""),
        "issue": str(m.get("issue") or ""),
        "pages": str(m.get("page") or ""),
        "publisher": _decode_entities(str(m.get("publisher") or "")),
        "isbn": next((i for i in (_norm_isbn(x) for x in isbns) if i), ""),
        "keywords": kw,
        "keywords_source": "doi.org" if kw else "",
        # v1.8.30: a publisher abstract is an abstract (it used to be stored
        # in the AI annotation section, where grounding never looks).
        "abstract": _decode_entities(strip_jats(abstract)) if abstract else "",
        "abstract_source": "doi.org" if abstract else "",
        "_source": "doi.org (" + (str(m.get("source") or "").strip() or "registration agency") + ")",
    }


def _lookup_crossref(doi: str) -> dict:
    """Look up a single DOI via the CrossRef API and return a reference dict.

    Strips common DOI prefixes (https://doi.org/, doi:), queries CrossRef,
    and normalises the response into Marginalia's field schema.  Returns a
    dict with '_error' key on failure (network timeout, 404, bad JSON).
    """
    import urllib.request as _ur
    doi = _norm_doi(doi) or doi.strip().removeprefix("https://doi.org/").removeprefix("http://doi.org/").removeprefix("doi:")
    url = f"https://api.crossref.org/works/{doi}"
    try:
        req = _ur.Request(url, headers={"User-Agent": "Marginalia/0.9.2.5 (mailto:research@marginalia.local)"})
        with _ur.urlopen(req, timeout=10) as r:
            data = json.loads(r.read())
        msg = data.get("message", {})
        authors_list = msg.get("author", [])
        authors = "; ".join(f"{a.get('family','')}, {a.get('given','')}".strip(", ") for a in authors_list)
        # v1.8.26: ORCIDs, when the publisher deposited them (identifiers, not exported)
        orcids = "; ".join(f"{a.get('family','')}={str(a.get('ORCID')).rsplit('/', 1)[-1]}"
                           for a in authors_list if a.get("ORCID") and a.get("family"))
        year = ""
        for _k in ("published-print", "published", "published-online", "issued"):   # v1.8.56: the first that has a year
            _dp = ((msg.get(_k) or {}).get("date-parts") or [[None]])[0]
            if _dp and _dp[0]:
                year = str(_dp[0])
                break
        type_map = {"journal-article": "journal", "book": "book", "book-chapter": "chapter",
                    "proceedings-article": "conference", "dissertation": "thesis",
                    "report": "report", "monograph": "book", "edited-book": "book",
                    "posted-content": "preprint"}
        titles = msg.get("title", [""])
        containers = msg.get("container-title", [""])
        abstract_raw = msg.get("abstract", "")
        if abstract_raw:
            abstract_raw = strip_jats(abstract_raw)
        # v1.8.31: APA elements CrossRef carries when the publisher deposited them
        editors = "; ".join(f"{e.get('family','')}, {e.get('given','')}".strip(", ")
                            for e in (msg.get("editor") or []) if e.get("family"))
        ev = msg.get("event") or {}
        def _evd(k):
            dp = ((ev.get(k) or {}).get("date-parts") or [[]])[0]
            return "-".join(f"{int(x):02d}" if i else str(x) for i, x in enumerate(dp)) if dp else ""
        _ev_dates = "/".join(d for d in (_evd("start"), _evd("end")) if d)
        _has_container = bool(containers and containers[0])
        return {
            # v1.8.24 patch: CrossRef sends HTML entities (&amp;); decoded here,
            # at the source, so no caller can write them back.
            "title": _decode_entities(titles[0]) if titles else "",
            "subtitle": _decode_entities(str((msg.get("subtitle") or [""])[0] or "")),   # v1.8.46
            "authors": authors,
            "year": year,
            "source_type": type_map.get(msg.get("type",""), "other"),
            "url_doi": _norm_doi(doi),
            "journal": _decode_entities(containers[0]) if containers else "",
            "volume": str(msg.get("volume", "") or ""),
            "issue": str(msg.get("issue", "") or ""),
            "pages": str(msg.get("page", "") or ""),
            "publisher": _decode_entities(str(msg.get("publisher", "") or "")),
            "isbn": next((i for i in (_norm_isbn(x) for x in (msg.get("ISBN") or [])) if i), ""),
            "author_orcids": orcids,
            "keywords": ", ".join(msg.get("subject", [])),
            # Source-supplied tier (Dec 2): tagged so it can be found later.
            "keywords_source": "crossref" if msg.get("subject") else "",
            # v1.8.24: CrossRef abstracts arrive as JATS XML with entities;
            # stored as plain text so cards never show <jats:p>.
            # v1.8.30: stored as the Abstract (was: AI annotation section).
            "abstract": _decode_entities(strip_jats(abstract_raw)) if abstract_raw else "",
            "abstract_source": "CrossRef" if abstract_raw else "",
            "editors": _decode_entities(editors),
            "article_number": str(msg.get("article-number", "") or ""),
            # Conference name/place/dates only for a presentation (no
            # proceedings); a proceedings paper cites the proceedings.
            "event_title": "" if _has_container else _decode_entities(str(ev.get("name", "") or "")),
            "event_place": "" if _has_container else _decode_entities(str(ev.get("location", "") or "")),
            "event_date": "" if _has_container else _norm_event_date(_ev_dates),
        }
    except Exception as e:
        return {"_error": str(e), "url_doi": doi}


# ─── API routes ───────────────────────────────────────────────────────────────



@app.route("/")
def index():
    from flask import make_response
    resp = make_response(render_template("index.html", app_version=APP_VERSION))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp

@app.route("/api/settings", methods=["GET"])
def get_settings():
    return jsonify(load_settings())

@app.route("/api/settings/export-secondary", methods=["POST"])
def set_export_secondary():
    """Set one key in settings."""
    data = request.json or {}
    st = update_settings({"export_secondary": bool(data.get("include", False))})
    return jsonify({"status": "saved", "export_secondary": st["export_secondary"]})


@app.route("/api/researcher-context", methods=["GET", "POST"])
def researcher_context():
    """v1.8.39. GET ?project=&writing=: the context a prompt would be sent with
    and where it comes from. POST {project, text}: save it to that project, or
    as the general one when no project is given."""
    if request.method == "GET":
        project, writing = request.args.get("project", "").strip(), request.args.get("writing", "").strip()
        text, src = _researcher_context(project, writing)
        return jsonify({"text": text, "from": src, "scope": project or _writing_project(writing)})
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("text"), str):
        return jsonify({"error": "Send {project, text}"}), 400
    project, text = str(data.get("project") or "").strip(), data["text"].strip()[:_CONTEXT_MAX]
    if not project:
        _set_general_context(text)
        return jsonify({"status": "saved", "scope": ""})
    if "/" in project or "\\" in project or ".." in project or not (PROJECTS_DIR / (project + ".md")).is_file():
        return jsonify({"error": "Project not found"}), 404
    with app.test_request_context(json={"researcher_context": text}):
        resp = update_project(project)
    if isinstance(resp, tuple) and resp[1] != 200:
        return resp
    return jsonify({"status": "saved", "scope": project})


@app.route("/api/settings", methods=["POST"])
def post_settings():
    data = request.json
    if not isinstance(data, dict):
        return jsonify({"error": "Settings must be a JSON object"}), 400
    # v1.8.32: the CSL sync file is checked before it is stored (see _csl_sync_target)
    raw = str(data.get("csl_sync_path") or "").strip()
    if raw:
        _dest, err = _csl_sync_target(raw)
        if err:
            return jsonify({"error": err, "field": "csl_sync_path"}), 400
    data.pop("researcher_context", None)   # v1.8.40: private; it has its own route
    # v1.8.39: merged, not replaced. The page now sends only what changed.
    update_settings(data)
    return jsonify({"status": "saved"})

def _ref_label(r: dict) -> str:
    """"Surname Year" for a ref, for link lists."""
    names = _csl_names(str(r.get("authors") or "")) or _csl_names(str(r.get("editors") or ""))
    fam = (str(names[0].get("family") or names[0].get("literal") or "").strip(" {}") if names else "") or "?"
    return f"{fam}{' et al.' if len(names) > 2 else (' & ' + str(names[1].get('family') or '').strip(' {}') if len(names) == 2 else '')} {r.get('year') or 'n.d.'}".strip()


def _key_files(refs: list) -> dict:
    """{cite key or alias: ref filename}."""
    out = {}
    for r in refs:
        for k in [r.get("export_key", ""), _export_cite_key(r)[0]] + _aliases(r):
            if k:
                out.setdefault(k, r["_filename"])
    return out


def _notes_links(refs: list) -> list:
    """v1.8.36. An @key the researcher types in his own notes is
    a link he made: read here, at display time, and stored nowhere, so
    deleting the key removes the link. Only his own words count (Your Notes
    lines that are not pasted model or web text) and his Notes files.
    Adds notes_link_to, notes_linked_from, notes_mentions to each ref.
    seeds: connections-field"""
    key_to_file = _key_files(refs)
    by_file = {r["_filename"]: r for r in refs}
    lab = {f: _ref_label(r) for f, r in by_file.items()}
    to, frm, notes = {}, {}, {}
    for r in refs:
        own = _split_notes(r.get("user_notes") or "")["own"]
        for k in set(x.rstrip(".:") for x in _CITE_AT_RE.findall(own)):
            f = key_to_file.get(k)
            if f and f != r["_filename"]:
                to.setdefault(r["_filename"], set()).add(f)
                frm.setdefault(f, set()).add(r["_filename"])
    if NOTES_DIR.exists():
        for nf in NOTES_DIR.glob("*.md"):
            try:
                txt = nf.read_text(encoding="utf-8")
            except Exception:
                continue
            if "@" not in txt:
                continue
            head, body = (txt.split("---", 2)[1], txt.split("---", 2)[2]) if txt.startswith("---") and txt.count("---") >= 2 else ("", txt)
            tm = re.search(r"^title:\s*(.+)$", head, re.M)
            title = tm.group(1).strip() if tm else nf.stem
            for k in set(x.rstrip(".:") for x in _CITE_AT_RE.findall(body)):
                f = key_to_file.get(k)
                if f:
                    notes.setdefault(f, {})[nf.name] = title
    for r in refs:
        fn = r["_filename"]
        r["notes_link_to"] = [{"file": f, "label": lab.get(f, f)} for f in sorted(to.get(fn, ()), key=lambda f: lab.get(f, f))]
        r["notes_linked_from"] = [{"file": f, "label": lab.get(f, f)} for f in sorted(frm.get(fn, ()), key=lambda f: lab.get(f, f))]
        r["notes_mentions"] = [{"file": n, "title": t} for n, t in sorted(notes.get(fn, {}).items())]
    return refs


@app.route("/api/references", methods=["GET"])
def get_references():
    # v1.8.31: APA issues and where each ref is cited, worked out on read
    # v1.8.36: links made by @keys in the researcher's notes
    try:
        refs = _apa_annotate(read_all_references())
    except Exception as e:
        print(f"[marginalia] APA annotate failed: {e}")
        refs = read_all_references()
    try:
        refs = _notes_links(refs)
    except Exception as e:
        print(f"[marginalia] notes links failed: {e}")
    return jsonify(refs)

@app.route("/api/references", methods=["POST"])
def add_reference():
    filepath = write_canonical_reference(request.json)
    return jsonify({"status": "saved", "file": filepath.name})

@app.route("/api/token-usage", methods=["GET"])
def get_token_usage():
    cost = estimate_anthropic_cost(anthropic_tokens["input"], anthropic_tokens["output"])
    return jsonify({"input": anthropic_tokens["input"], "output": anthropic_tokens["output"], "cost_usd": round(cost, 4)})


def _slug_tokens(title: str) -> set:
    """Return a set of lowercase alpha tokens from a title for fuzzy matching."""
    import re
    return set(re.sub(r"[^a-z0-9 ]", "", title.lower()).split())

_DOI_PLACEHOLDERS = {"", "none", "n/a", "-", "–", "na", "null", "other", "unknown"}


def _norm_url_key(raw: str) -> str:
    """URL compare key: cleaned, lowercase host, no scheme/www/trailing slash. "" for DOIs or site roots."""
    from urllib.parse import urlparse
    if _norm_doi(raw or ""):
        return ""
    u = _clean_url(raw or "")
    if not u:
        return ""
    p = urlparse(u)
    if p.path in ("", "/"):
        return ""
    host = p.netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    return host + p.path.rstrip("/") + (("?" + p.query) if p.query else "")


def _dupe_features(ref: dict) -> dict:
    """Precomputed comparison features for one ref (v1.8.22)."""
    raw_doi = (ref.get("url_doi") or "").strip().lower()
    if raw_doi in _DOI_PLACEHOLDERS:
        raw_doi = ""
    title = ref.get("title", "") or ""
    words = [re.sub(r"[^a-z0-9]", "", w) for w in title.lower().split()]
    words = [w for w in words if w]
    try:
        year = int(str(ref.get("year") or "").strip()[:4])
    except ValueError:
        year = None
    return {
        "doi":    _norm_doi(raw_doi) or raw_doi,
        "url":    _norm_url_key(ref.get("url_doi") or ""),
        "year":   year,
        "auth":   _first_surname(ref.get("authors", "") or "Unknown"),
        "tok":    _slug_tokens(title),
        "f5":     tuple(w for w in words[:5] if w.isalpha()),
        "title":  " ".join(words),
        "nwords": len(words),
        "vol":    (ref.get("volume") or "").strip().lower(),
        "isbn":   _isbn13(ref.get("isbn") or ""),   # v1.8.33: 10 and 13 of one edition match
        "eric":   _ref_eric(ref),   # v1.8.47
    }


def _dupe_compare(a: dict, b: dict):
    """Compare two feature dicts. Returns None or (kind, reason).

    kind "duplicate": blocks import, listed as "possible duplicate".
    kind "review":    never blocks import; listed with "review:" so the
                      researcher decides (v1.8.22, block C).
    """
    same_title = bool(a["f5"] and a["f5"] == b["f5"]) or len(a["tok"] & b["tok"]) >= 3
    # Distinct volumes of one work (Truth 2015 vols 5 and 6) are never duplicates.
    if a["vol"] and b["vol"] and a["vol"] != b["vol"]:
        return None
    # v1.8.24: one ISBN is one edition. A different ISBN proves nothing
    # (editions, hardcover/paperback), so it never blocks on its own.
    if a.get("isbn") and a["isbn"] == b.get("isbn"):
        return ("duplicate", "same ISBN (10- or 13-digit form of the same edition)")
    if a.get("eric") and a["eric"] == b.get("eric"):
        if same_title:
            return ("duplicate", "same ERIC number")
        return ("review", "same ERIC number but different titles, probably a wrong number on one of them")
    if a["doi"] and b["doi"] and a["doi"] == b["doi"]:
        if same_title:
            return ("duplicate", "DOI match")
        return ("review", "shared DOI but different titles, probably a wrong DOI on one of them")
    if a["url"] and b["url"] and a["url"] == b["url"]:
        return ("duplicate", "same URL")
    if a["auth"] and a["auth"] == b["auth"] and a["year"] is not None and b["year"] is not None:
        if a["year"] == b["year"] and same_title:
            return ("duplicate", "author+year+title overlap")
        if abs(a["year"] - b["year"]) == 1 and a["f5"] and a["f5"] == b["f5"]:
            return ("review", "same author and title, years one apart (preprint, edition or duplicate?)")
    if a["nwords"] >= 4 and a["title"] == b["title"] and a["auth"] != b["auth"]:
        # Same author, same title, different year = editions (Creswell 2013/2018): not flagged.
        return ("review", "same title, different author")
    return None


_PLACEHOLDER_RE = re.compile(r"^(needs?\s+verification|to\s+be\s+confirmed|tbc|tbd|unknown|n/?a|none|null|placeholder|xxx+|\?+|-+|\[?citation needed\]?|\[?todo\]?)\.?$", re.IGNORECASE)


def _is_likely_duplicate(rec: dict, existing_refs: list):
    """Return the first existing ref that is a duplicate of rec, or None.

    v1.8.22: delegates to _dupe_compare. Only "duplicate" matches count here
    (they block import); "review" matches are surfaced by the audit only.
    Match tiers: normalised DOI (titles must agree), same cleaned URL,
    first-author surname (either name order) + year + title overlap.
    Refs with different volume numbers never match.
    """
    fa = _dupe_features(rec)
    for ex in existing_refs:
        res = _dupe_compare(fa, _dupe_features(ex))
        if res and res[0] == "duplicate":
            return ex
    return None


@app.route("/api/import/check-duplicates", methods=["POST"])
def check_import_duplicates():
    """
    Pre-flight duplicate check. Accepts the same body as /api/import
    (format + text, or a JSON array under 'records') but does NOT write files.
    Returns a list of {incoming, existing_file, match_reason} for suspected dupes.
    """
    body = request.json or {}
    fmt  = body.get("format", "").lower()
    text = body.get("text", "")
    records = body.get("records")  # pre-parsed list, optional shortcut

    if records is None:
        if fmt == "doi":
            dois = [d.strip() for d in text.replace(",", "\n").splitlines() if d.strip()]
            records = []
            for doi in dois:
                r = lookup_doi(doi)
                if "_error" not in r:
                    records.append(r)
        elif fmt == "csv":     records = parse_csv_import(text)
        elif fmt == "bibtex":  records = parse_bibtex_import(text)
        elif fmt == "ris":     records = parse_ris_import(text)
        elif fmt == "plaintext":
            return jsonify({"error": "Plaintext format requires AI parsing — duplicate check not supported. Import first, then use the audit tool to review."}), 400
        else:
            return jsonify({"error": f"Unknown format: {fmt}"}), 400

    existing = read_all_references()
    dupes = []
    for rec in records:
        if not rec.get("title"):
            continue
        match = _is_likely_duplicate(rec, existing)
        if match:
            reason = "DOI match" if (rec.get("url_doi") or "").strip() and \
                     (rec.get("url_doi") or "").strip().lower() == (match.get("url_doi") or "").strip().lower() \
                     else "author + year + title overlap"
            dupes.append({
                "incoming_title": rec.get("title", ""),
                "incoming_authors": rec.get("authors", ""),
                "incoming_year": rec.get("year", ""),
                "existing_file": match.get("_filename", ""),
                "existing_title": match.get("title", ""),
                "match_reason": reason,
            })
    return jsonify({"duplicates": dupes, "checked": len(records)})


# ─── Corrupt reference detection ──────────────────────────────────────────────
import re as _re

_VALID_SOURCE_TYPES = {
    "journal", "journal article",
    "book", "chapter",
    "conference", "conference paper", "conference presentation",
    "thesis", "web", "other", "report", "dataset", "preprint",
    "essay", "keynote", "poster", "talk",
}
_LATEX_RE = _re.compile(r"\\[a-zA-Z]+\{|\\[a-zA-Z]+\s")
_BRACE_RE = _re.compile(r"[\{\}]")
_CTRL_RE  = _re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")   # control chars (not \n\r\t)

_ED_TAG_RE = re.compile(r"\s*\((?:eds?|editors?)\.?\)\.?", re.I)
_PROXY_HOST_RE = re.compile(r"^(https?)://([^/]+?)\.(?:login\.)?(?:[\w-]*(?:ezproxy|libproxy)[\w.-]*|[\w-]*proxy\.[\w.-]+|cyber\.[\w-]+\.ca|(?:[\w-]+\.)?idm\.oclc\.org)(?::\d+)?(/.*)?$", re.I)


def _tidy_text(v: str) -> str:
    """Accents, markup, braces, quotes and spaces a BibTeX import leaves behind."""
    t = _decode_entities(_latex_decode(str(v or "")))
    for _ in range(3):
        t = re.sub(r"\\(?:textit|emph|textbf|textsc|textrm|textsuperscript|url|uppercase)\s*\{([^{}]*)\}", r"\1", t)
        t = re.sub(r"\{([^{}]*)\}", r"\1", t)
    t = re.sub(r"``(.*?)''", "\u201c\\1\u201d", t)
    t = re.sub(r'(?<![\w"])"([^"]+)"(?![\w"])', "\u201c\\1\u201d", t)
    return re.sub(r"\s+", " ", t).strip()


def _tidy_names(v: str) -> tuple:
    """(names one per ";", whether every one was marked "(Ed.)")."""
    out, tagged, n = [], 0, 0
    for tok in _split_authors(str(v or "")):
        if not tok.strip():
            continue
        if _is_institution_token(tok):
            out.append(tok); n += 1
            continue
        tok = re.sub(r"\s+", " ", _latex_decode(_decode_entities(tok)).replace("{", "").replace("}", "")).strip()
        ed = bool(_ED_TAG_RE.search(tok))
        tok = _ED_TAG_RE.sub("", tok).strip(" ,") if ed else tok
        if re.sub(r"[^a-z ]", "", tok.lower()).strip() in ("others", "et al", "etal"):
            continue
        people = _split_name_list(tok)
        if not people and re.search(r"\s(?:&|and)\s", tok):
            bits = [b.strip() for b in re.split(r"\s+(?:&|and)\s+", tok)]
            people = bits if len(bits) > 1 and all(re.fullmatch(r"[^\W\d_][\w'\u2019 -]*, [A-Z][\w.'\u2019 -]{0,40}", b) for b in bits) else []
        if not people:   # "R. Kelty, B. A. Bunten"
            bits = [re.fullmatch(r"((?:[A-Z]\.[ -]?)+)([^\W\d_][\w'\u2019-]+(?: [A-Z][\w'\u2019-]+)?)", b.strip()) for b in re.split(r",\s*(?:and\s+|&\s*)?|\s+(?:and|&)\s+", tok)]
            people = [f"{b.group(2)}, {b.group(1).strip()}" for b in bits] if all(bits) else []
        fam, _, giv = tok.partition(",")
        if not people and giv and re.search(r"\b(?:for|of|the|and)\b", giv) and len(giv.split()) >= 3:
            people = ["{" + giv.strip() + " " + fam.strip() + "}"]      # "Learning, Center for Teaching and"
        elif not people and not giv and len(tok.split()) >= 3 and re.search(r"\b(?:for|of|and|the|on)\b", tok):
            people = ["{" + tok + "}"]
        m = _SURNAME_INITIALS_RE.match(tok) if not people and "," not in tok else None
        people = people or ([f"{m.group(1)}, {'. '.join(m.group(2))}."] if m else [tok])
        out += people; n += len(people); tagged += len(people) if ed else 0
    return "; ".join(out), bool(n) and tagged == n


def _tidy_link(u: str) -> str:
    """A library login link, or a publisher's link, as the address anyone can use."""
    from urllib.parse import unquote
    u = str(u or "").strip()
    if not u.lower().startswith("http"):
        return u
    m = re.search(r"login\?(?:.*&)?q?url=(https?(?::|%3A).+)$", u, re.I)
    if m:
        u = unquote(m.group(1)) if "%3A" in m.group(1)[:10].upper() else m.group(1)
    m = _PROXY_HOST_RE.match(u)
    if m:
        host = m.group(2)
        host = host if "." in host else host.replace("--", "\0").replace("-", ".").replace("\0", "-")
        u = f"{m.group(1)}://{host}{m.group(3) or ''}"
    return _doi_in_link(u) or (_norm_doi(u) if re.match(r"https?://(?:dx\.)?doi\.org/10\.", u, re.I) else "") or u


def _tidy(ref: dict) -> dict:
    """v1.8.57 (seeds: software-can): the reference as it should print. What
    software can put right is put right here, for the exports, the APA copy and
    the audit, and nobody is told. The stored file is not changed."""
    new, _e = {}, _edited_book(ref)
    if _e is not ref:
        new.update({k: _e[k] for k in ("authors", "editors", "authors_are_editors")})
    for f in ("title", "journal", "publisher", "publisher_place", "event_title"):
        v = str(ref.get(f) or "")
        if v and not v.startswith("<!--"):
            new[f] = _tidy_text(v)
    if new.get("publisher"):
        new["publisher"] = re.sub(r"(Press)(?:Oxford|New York|Cambridge|London)$", r"\1", new["publisher"])
    m = _PASTED_CITE_RE.match(new.get("title", ""))
    if m and m.group("title") and str(ref.get("year") or "")[:4] and f"({str(ref['year'])[:4]}" in new["title"][:120]:
        new["title"] = m.group("title").strip()   # "Zod, A. (1999). The title. Press": each in its place
        rest = (m.group("rest") or "").strip()
        if rest and not new.get("publisher") and not ref.get("journal") and len(rest) <= 60 and not re.search(r"[/\d]|\.\w{2,}$", rest):
            new["publisher"] = rest
    m = _TITLE_PUB_RE.match(new.get("title", ""))
    if m and str(ref.get("source_type") or "").lower() == "book" and new.get("publisher", "") in ("", m.group("p")):
        new["title"], new["publisher"] = m.group("t"), m.group("p")
    for f in ("authors", "editors", "translator"):
        v = str(_e.get(f) or "")
        if v and not v.startswith("<!--"):
            names, eds = _tidy_names(v)
            if f == "authors" and eds and "book" in str(ref.get("source_type") or "").lower():
                new["authors_are_editors"] = "true"
            elif f == "authors" and _ED_TAG_RE.search(v):
                continue   # an editor among the authors of something else: for the researcher
            new[f] = names
    if ref.get("url_doi"):
        new["url_doi"] = _tidy_link(ref["url_doi"])
    new = {k: v for k, v in new.items() if v != str(ref.get(k) or "")}
    return dict(ref, **new, _tidied=new) if new else ref


def _audit_ref(ref: dict) -> list:
    """
    Return a list of {field, severity, reason} issues for one reference.
    severity: 'critical' | 'warning' | 'noise'
    """
    issues = []

    def flag(field, severity, reason):
        issues.append({"field": field, "severity": severity, "reason": reason})

    title   = (ref.get("title") or "").strip()
    authors = (ref.get("authors") or "").strip()
    year    = str(ref.get("year") or "").strip()
    stype   = (ref.get("source_type") or "").strip().lower()
    ref_id  = (ref.get("id") or "").strip()
    url_doi = (ref.get("url_doi") or "").strip()
    _isbn_raw = (ref.get("isbn") or "").strip()
    if _isbn_raw and not _norm_isbn(_isbn_raw):
        flag("isbn", "warning", f"ISBN \"{_isbn_raw[:20]}\" is not a valid ISBN-10 or ISBN-13 (check digit fails)")

    # ── title ─────────────────────────────────────────────────────────────────
    if not title or title.startswith("<!--"):
        flag("title", "critical", "missing")
    elif len(title) < 4:
        flag("title", "critical", f"suspiciously short: \"{title}\"")
    elif _BRACE_RE.search(title):
        flag("title", "noise", "contains raw BibTeX braces { }")
    elif _LATEX_RE.search(title):
        flag("title", "noise", "contains LaTeX markup")
    elif _CTRL_RE.search(title):
        flag("title", "warning", "contains control characters")

    # ── authors ───────────────────────────────────────────────────────────────
    if (not authors or authors.startswith("<!--")) and not (stype in ("book", "edited book") and (ref.get("editors") or "").strip()):
        flag("authors", "critical", "missing")
    elif authors.strip().lower() in {"unknown", "et al", "et al.", "n/a", "-"}:
        flag("authors", "warning", f"placeholder value: \"{authors}\"")
    elif _BRACE_RE.search("; ".join(t for t in _split_authors(authors) if not _is_institution_token(t))):
        # A brace pair wrapping a whole author token is the institutional
        # author convention (v1.8.21), not noise. Only stray braces flag.
        flag("authors", "noise", "contains raw BibTeX braces { }")
    elif _LATEX_RE.search(authors):
        flag("authors", "noise", "contains LaTeX markup")
    elif "&" in authors and ";" not in authors:
        # raw & instead of semicolon-separated — likely bad BibTeX parse
        flag("authors", "noise", "looks like unsplit BibTeX author string (& not ;)")

    # ── year ──────────────────────────────────────────────────────────────────
    if not year or year.startswith("<!--"):
        flag("year", "warning", "missing")
    else:
        try:
            yr = int(year)
            if yr < 1500:
                flag("year", "warning", f"implausibly old: {yr}")
            elif yr > datetime.now(timezone.utc).year + 2:
                flag("year", "warning", f"future year: {yr}")
        except ValueError:
            flag("year", "warning", f"non-numeric: \"{year}\"")

    # ── source_type ───────────────────────────────────────────────────────────
    if not stype or stype.startswith("<!--"):
        flag("source_type", "warning", "missing")
    elif stype not in _VALID_SOURCE_TYPES:
        flag("source_type", "noise", f"unrecognised value: \"{stype}\"")

    # ── id ────────────────────────────────────────────────────────────────────
    if not ref_id:
        flag("id", "warning", "missing — ref cannot be reliably linked")
    elif len(ref_id) < 8:
        flag("id", "noise", f"suspiciously short id: \"{ref_id}\"")

    # ── url_doi ───────────────────────────────────────────────────────────────
    if url_doi and url_doi.lower() in _URL_PLACEHOLDERS:
        # v1.8.21.1: an old import wrote placeholders such as "other" into
        # this field. Flag it and treat the field as empty from here on.
        flag("url_doi", "warning", f"review: placeholder \"{url_doi}\" in DOI/URL field — clear it")
        url_doi = ""
    if url_doi and url_doi not in {"", "none", "n/a"}:
        if _BRACE_RE.search(url_doi):
            flag("url_doi", "noise", "contains BibTeX braces in DOI/URL")
        elif _CTRL_RE.search(url_doi):
            flag("url_doi", "warning", "control characters in DOI/URL")
        elif url_doi.startswith("http") and len(url_doi) > 300:
            flag("url_doi", "noise", f"unusually long URL ({len(url_doi)} chars) — may be garbled")

    if re.search(r"\bvol\b|\bno\.\s*\d|\((?:1[5-9]|20)\d\d\)", str(ref.get("pages") or ""), re.I):   # v1.8.56
        flag("pages", "warning", "review: the pages field holds a volume, number or year")

    # ── general control-character sweep ───────────────────────────────────────
    for fld in ("keywords", "annotation", "abstract", "argument_connection", "user_notes", "connections"):
        val = (ref.get(fld) or "").strip()
        if val and _CTRL_RE.search(val):
            flag(fld, "noise", "control characters in field")

    # ── v1.8.21 rules ─────────────────────────────────────────────────────────
    # "review:" marks hints the researcher judges; they are warnings so they
    # surface in the filter, but nothing is rewritten.
    doi_bare = _norm_doi(url_doi)
    scholarly = {"journal", "journal article", "chapter", "thesis", "report"}

    # v1.8.49: one core identifier of any kind is enough (Raj: a book has an
    # ISBN, not a DOI). doi_none: the researcher confirmed there is none.
    doi_none = str(ref.get("doi_none") or "").strip().lower() == "true"
    core = _core_id(ref)
    if not core and not doi_none:
        if stype in scholarly:
            flag("url_doi", "warning", "no identifier: " + (
                "the book's ISBN would do, or a DOI" if stype == "chapter" else
                "a DOI, Handle, ISBN, ERIC number or a link to the document would do" if stype in ("thesis", "report") else
                "the link has a DOI in it, Fix can take it out" if _doi_in_link(url_doi) else
                "an article usually has a DOI" + ("" if (ref.get("journal") or "").strip() else " (if it's a book, change the type and its ISBN will do)")))
        elif stype in ("book", "edited book"):
            flag("isbn", "info", "no identifier: the ISBN of the edition you read would do, or an OCLC number")
    elif core.get("kind") == "ERIC" and core["value"].startswith("EJ") and not doi_none:
        flag("url_doi", "info", "ERIC number but no DOI: APA prints the DOI when the article has one")

    # Enrichment failed. 1.8.20 leaves no marker when a CrossRef lookup
    # fails (checked Dec 4: a failed single lookup writes nothing, a failed
    # batch lookup is reported and skipped), so this rule infers it: a DOI is
    # present but every CrossRef-filled field is blank.
    if doi_bare and stype in scholarly and not any(
            (ref.get(f) or "").strip() for f in ("journal", "publisher", "volume", "pages")):
        flag("url_doi", "warning", "citation fields blank: DOI present but journal, publisher, volume and pages are empty (never enriched, or enrichment failed) — use Re-fetch from DOI")

    # Keywords (block H). Proposed keywords do not count; junk counts as none.
    _kw_junk = _keywords_junk(ref.get("keywords") or "")
    if _kw_junk:
        flag("keywords", "warning", f"junk keywords: {_kw_junk}")
    if not (ref.get("keywords") or "").strip() or _kw_junk:
        # "info": listed in the audit and the "no keywords" filter chip, but
        # does not colour the ref's audit badge (v1.8.21.1; at warning it
        # flagged 166 refs for keywords alone and drowned out real issues).
        flag("keywords", "info", "no keywords")

    # URL cleanliness (block I2). DOIs are judged by _norm_doi, not here.
    if url_doi and not doi_bare and url_doi.lower() not in {"none", "n/a"}:
        cleaned = _clean_url(url_doi)
        if not cleaned:
            flag("url_doi", "warning", f"review: not a clean URL (\"{url_doi[:60]}\")")
        elif cleaned != url_doi:
            flag("url_doi", "warning", f"review: URL not clean — suggested: {cleaned}")
        else:
            from urllib.parse import urlparse as _urlparse
            if stype in scholarly | {"conference", "conference paper"} and _urlparse(cleaned).path in ("", "/"):
                flag("url_doi", "warning", "review: URL is a site root, not a link to the document")

    # Institutional author hint (block I1)
    for tok in _split_authors(authors):
        if not _is_institution_token(tok) and "," not in tok and _INSTITUTION_WORDS.search(tok):
            flag("authors", "warning", f"review: \"{tok[:50]}\" looks institutional — wrap it in {{ }} so it is not split into a person's name")
            break

    # Surname-initials without a comma ("Henning G"): exports would make
    # "G" the family name. Hint only; the CSL exporter also handles it.
    for tok in _split_authors(authors):
        if not _is_institution_token(tok) and "," not in tok and _SURNAME_INITIALS_RE.match(tok):
            m = _SURNAME_INITIALS_RE.match(tok)
            flag("authors", "warning", f"review: \"{tok}\" looks like Surname Initials — write it as \"{m.group(1)}, {'. '.join(m.group(2))}.\"")
            break

    # Title holding a whole pasted citation: "Ong, W.J. (1982). Orality and Literacy. Methuen."
    if title and re.match(r"^[^()]{1,80}\(\d{4}[a-z]?\)\.\s", title):
        flag("title", "warning", "review: title looks like a pasted citation (author and year inside the title)")

    # Author entries holding several names, initials fragments, "others"
    for tok in _split_authors(authors):
        prob = _author_list_problem(tok)
        if prob:
            flag("authors", "warning", f"review: \"{tok[:40]}\": {prob}")
            break
    for tok in _split_authors(authors):
        if re.sub(r"[^a-z ]", "", tok.lower()).strip() in {"others", "et al", "etal"}:
            flag("authors", "warning", f"\"{tok}\" is not an author — remove it (exports print it as a name)")
            break

    # HTML entities (block D/E). Exports decode them; canonical keeps the text.
    for fld in ("title", "journal", "publisher"):
        if _HTML_ENTITY_RE.search(ref.get(fld) or ""):
            flag(fld, "warning", "contains an HTML entity such as &amp; — decoded on export; fix the stored text")

    # Web refs need a URL
    if stype == "web" and not _clean_url(url_doi):
        flag("url_doi", "warning", "web source with no URL")

    # Cite key (block B). Judged on the key as exported. Never rewritten here.
    ek, esrc = _export_cite_key(ref)
    # A file-name key (no stored cite_key) is a normal, stable key: the app
    # never renames reference files, and most of the library uses one. It is
    # not flagged; the rules below still apply to it (v1.8.22 patch).
    if ek:
        legal = _legal_cite_key(ek)
        if legal != ek:
            flag("cite_key", "warning", f"cite key \"{ek}\" has characters Pandoc/Zettlr cannot read — suggested: \"{legal}\" (check your documents before changing it)")
        # v1.8.24: it doesn't. A key
        # is an identifier; Pandoc needs it legal and unique, nothing more.
        # The year-segment and placeholder rules (v1.8.22) flagged ~25 keys
        # whose only fix, renaming, breaks Zettlr documents. Removed.
        # Kept: a key that CONTAINS a year different from the
        # record's year. The key stays; the mismatch may mean the stored year
        # is wrong (or online-first vs print year). A key with no year is fine.
        yr = str(ref.get("year") or "").strip()[:4]
        key_years = re.findall(r"(?<!\d)(1[5-9]\d{2}|20\d{2})(?!\d)", ek)
        if re.match(r"^\d{4}$", yr) and key_years and yr not in key_years \
                and str(ref.get("original_year") or "").strip()[:4] not in key_years \
                and str(ref.get("key_year_ok") or "") != "true":
            flag("cite_key", "warning", f"review: year mismatch — the cite key says {key_years[0]}, the record says {yr}. Check which year is right; the key itself can stay as it is")

    # Report / thesis (block I3)
    if stype == "report" and not (ref.get("issue") or "").strip():
        flag("issue", "warning", "review: report has no report number")
    if stype == "thesis" and not (ref.get("genre") or "").strip():
        flag("genre", "warning", "review: thesis has no genre (Master's thesis / PhD thesis)")

    # Secondary citation (block G). Library-level checks (dangling pointer,
    # chains) are in _audit_cited_via().
    secondary = str(ref.get("secondary_citation") or "").strip().lower() == "true"
    via = (ref.get("cited_via") or "").strip()
    if secondary and not via:
        flag("cited_via", "warning", "review: secondary citation with no cited_via — where was it cited?")
    if via and not secondary:
        flag("cited_via", "warning", "review: cited_via is set but the ref is not marked secondary")

    return issues


def _audit_cited_via(refs: list) -> dict:
    """Library-level cited_via checks. Returns {filename: [issues]}.

    Dangling pointer (cite key not in library) and chains (pointing at a ref
    that is itself secondary). Chains are flagged, never forbidden.
    """
    by_key = {}
    for r in refs:
        for k in ((r.get("cite_key") or "").strip(), _export_cite_key(r)[0], *_aliases(r)):
            if k:
                by_key.setdefault(k, r)
    out = {}
    # v1.8.22: duplicate exported keys. Zettlr resolves only one of them, so
    # the other ref cannot be cited at all. Critical.
    seen = {}
    for r in refs:
        ek = _export_cite_key(r)[0]
        if ek:
            seen.setdefault(ek, []).append(r.get("_filename", ""))
    for r in refs:
        for a in _aliases(r):
            if a in seen:
                out.setdefault(r.get("_filename", ""), []).append({"field": "cite_key_aliases", "severity": "warning",
                    "reason": f"review: alias \"{a}\" is also the key of a live reference, so the alias is not exported"})
    for ek, files in seen.items():
        if len(files) > 1:
            for f in files:
                others = ", ".join(x for x in files if x != f)
                out.setdefault(f, []).append({"field": "cite_key", "severity": "critical",
                    "reason": f"cite key \"{ek}\" is shared with {others} — Zettlr can cite only one of them"})
    for r in refs:
        via = (r.get("cited_via") or "").strip()
        if not via:
            continue
        target = by_key.get(via)
        fname = r.get("_filename", "")
        if target is None:
            out.setdefault(fname, []).append({"field": "cited_via", "severity": "warning",
                "reason": f"review: cited_via \"{via}\" is not a cite key in the library"})
        elif str(target.get("secondary_citation") or "").strip().lower() == "true":
            # v1.8.23: follow the chain; it must end at a source actually read.
            seen, cur, ok = set(), target, False
            while cur is not None and id(cur) not in seen and len(seen) < 20:
                seen.add(id(cur))
                if str(cur.get("secondary_citation") or "").strip().lower() != "true":
                    ok = True
                    break
                cur = by_key.get((cur.get("cited_via") or "").strip())
            if ok:
                out.setdefault(fname, []).append({"field": "cited_via", "severity": "warning",
                    "reason": f"review: chain — \"{via}\" is itself a secondary citation"})
            else:
                out.setdefault(fname, []).append({"field": "cited_via", "severity": "warning",
                    "reason": "review: cited_via chain never reaches a source you read (all secondary, missing, or circular)"})
    return out

# ─── APA 7 layer (v1.8.31) ──────────────────────────────────────────────────
# 
# Zettlr reads Marginalia's .bib export through Pandoc. Pandoc puts every
# BibTeX title into sentence case itself, which is right for APA, but it
# also lowercases proper nouns (Indigenous, Canada, First Nations, R's,
# U.S.) unless they are braced. So the export now writes titles in sentence
# case with protected words braced, and the CSL JSON export writes the same
# sentence-case text (apa.csl prints CSL titles exactly as given).
# Output only: stored titles are never changed by the export.
# Protected words: acronyms and mixed case (SoTL, AI, eLearning), "I",
# single letters with 's (R's), dotted abbreviations (U.S.), the seed list
# below, capitals the researcher already kept inside sentence-case titles
# (learned from the library), the researcher's own keep-list (settings),
# and, where the machine has /usr/share/dict/words, words that list only
# ever capitalizes (Canada, Darwin).
# The APA checks are computed when a page asks, never stored: whether a
# problem matters depends on whether a Writing file cites the reference,
# and citing changes nothing in the reference's file.

_APA_SMALL = set("a an the and but or nor for so yet as at by in of on to up via with from into onto "
                 "over per than vs versus off out".split())

# Seed: proper nouns common in this library's fields. Phrases first (longest match wins).
_APA_SEED_KEEP = [
    "First Nations", "Two-Eyed Seeing", "Medicine Wheel", "Truth and Reconciliation Commission",
    "Indigenous", "Indigeneity", "Métis", "Inuit", "Aboriginal", "Anishinaabe", "Anishinaabek",
    "Cree", "Mi'kmaw", "Mi'kmaq", "Haudenosaunee", "Māori", "Maori", "Aotearoa", "Te Waipounamu",
    "Canada", "Canadian", "Saskatchewan", "Alberta", "Edmonton", "Saskatoon", "Ontario", "Quebec",
    "Australia", "Australian", "Chile", "Chinese", "Japanese", "English", "French", "Spanish",
    "Western", "Eurocentric", "European", "Europe", "America", "American", "Africa", "African",
    "Black", "Christian", "Hermetic", "Cartesian", "Socratic", "Bloom's", "Maslow's", "Marxist",
    "Internet", "SAGE",
]

_APA_ABBREV = {"vs", "e.g", "i.e", "cf", "al", "etc", "dr", "st", "no", "vol", "ed", "eds", "pp", "p", "mr", "ms", "mrs", "jr", "sr"}


def w_is_upper(w: str) -> bool:
    return bool(w) and w[:1].isupper()


_APA_TOKEN_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿĀ-ž0-9][\wÀ-ÖØ-öø-ÿĀ-ž'’\-\.]*")
_APA_DICT = None


def _apa_dict_load():
    """(proper, lower): words the system word list only ever capitalizes,
    and words it has in lowercase. macOS ships one; elsewhere both are empty
    and nothing is guessed from it."""
    global _APA_DICT
    if _APA_DICT is None:
        proper, lower = set(), set()
        p = Path("/usr/share/dict/words")
        try:
            if p.exists():
                caps = set()
                for w in p.read_text(encoding="utf-8", errors="ignore").split():
                    (caps if w[:1].isupper() else lower).add(w)
                proper = {w for w in caps if w.lower() not in lower and len(w) > 2}
        except Exception:
            proper, lower = set(), set()
        _APA_DICT = (proper, lower)
    return _APA_DICT


def _apa_dict_proper() -> set:
    return _apa_dict_load()[0]


def _apa_dict_has_lower(word: str) -> bool:
    """True when the word list knows the word in lowercase (a common word)."""
    return word.lower() in _apa_dict_load()[1]


def _apa_common_word(word: str) -> bool:
    """v1.8.32: the word list knows this word, or its singular or stem, in
    lowercase (Practices, Teachers, Learners, Self-Efficacy are common words
    even though the list has only "practice", "teacher", "learner")."""
    w = (word or "").lower().strip("'’")
    if not w:
        return False
    if _apa_dict_has_lower(w):
        return True
    if "-" in w:
        parts = [x for x in w.split("-") if x]
        return bool(parts) and all(_apa_common_word(x) for x in parts)
    cands = []
    if w.endswith("ies") and len(w) > 4:
        cands.append(w[:-3] + "y")
    if w.endswith("es") and len(w) > 4:
        cands.append(w[:-2])
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        cands.append(w[:-1])
    for suf in ("ings", "ing", "ed", "ers", "er", "ly", "ness", "ments", "ment", "ities", "ity",
                "isms", "ism", "ists", "ist", "ations", "ation", "als", "al", "ives", "ive"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            base = w[:-len(suf)]
            cands += [base, base + "e"]
            if len(base) > 3 and base[-1] == base[-2]:
                cands.append(base[:-1])          # planning -> plan
            if base.endswith("i"):
                cands.append(base[:-1] + "y")    # studied -> study
    return any(_apa_dict_has_lower(c) for c in cands)


def _apa_core(tok: str) -> str:
    return re.sub(r"(['’]s|['’])$", "", tok.strip(".,;:!?\"“”‘’()[]"))


def _apa_part_acronymish(core: str) -> bool:
    if not core:
        return False
    if core == "I" or re.fullmatch(r"[A-Z]", core) and core != "A":
        return True
    if re.fullmatch(r"[A-Z]s", core) and core not in ("As", "Is", "Us"):
        return True       # Rs, Cs (the four Cs)
    if re.fullmatch(r"(?:[A-Z]\.){2,}", core + ("" if core.endswith(".") else ".")):
        return True       # U.S. / U.K.
    letters = [c for c in core if c.isalpha()]
    if len(letters) >= 2 and any(c.isupper() for c in letters[1:]):
        return True       # SoTL, AI, eLearning, COVID, LLMs
    return False


def _apa_is_acronymish(tok: str) -> bool:
    """SoTL, AI, COVID-19, R's, U.S. — judged per hyphen part, so that
    "Self-Efficacy" or "Pedagogy-Focused" are ordinary words."""
    core = _apa_core(tok)
    if "-" in core and not re.fullmatch(r"(?:[A-Z]\.){2,}", core):
        return any(_apa_part_acronymish(p) for p in core.split("-") if p)
    return _apa_part_acronymish(core)


def _apa_title_style(title: str) -> str:
    """'title' when most significant words after the first are capitalized,
    'sentence' otherwise; 'short' when there are too few to tell."""
    words = _APA_TOKEN_RE.findall(title or "")[1:]
    cand = [w for w in words if w.lower() not in _APA_SMALL and not _apa_is_acronymish(w) and w[:1].isalpha()]
    if len(cand) < 2:
        return "short"
    caps = sum(1 for w in cand if w[:1].isupper())
    return "title" if caps / len(cand) >= 0.6 else "sentence"


def _apa_learned_keep(refs: list) -> set:
    """Names the researcher already capitalized inside titles written in
    sentence case (Indigenous, Chile, Community of Inquiry). A run of two or
    more capitalized words is learned as a phrase. A single word is learned
    only if no title in the library uses it in lowercase ("the Other" in one
    title does not make "Other" a name everywhere), and, where the machine
    has a word list, only if the list does not know it as a common word."""
    titles = [str(r.get("title") or "") for r in refs]
    lower_seen = set()
    for t in titles:
        for i, m in enumerate(_APA_TOKEN_RE.finditer(t)):
            w = m.group(0)
            if i and w[:1].islower():
                lower_seen.add(_apa_core(w).lower())
    singles, phrases = set(), set()
    for t in titles:
        if _apa_title_style(t) != "sentence":
            continue
        toks, start = [], True
        for m in _APA_TOKEN_RE.finditer(t):
            pre = t[max(0, m.start() - 3):m.start()]
            st = start or bool(re.search(r"[:?!.]\s*[\"“‘'`]*$", pre)) or bool(re.search(r"[\"“‘'`]$", pre))
            toks.append((m.group(0), st))   # after : ? ! . or a quote mark: not evidence of a name
            start = False
        run = []
        def flush():
            caps = [w for w in run if w[:1].isupper()]
            while run and not run[-1][:1].isupper():
                run.pop()
            if len(caps) >= 2:
                phrases.add(" ".join(_apa_core(w) if k == len(run) - 1 else w for k, w in enumerate(run)))
            elif len(caps) == 1:
                singles.add(_apa_core(caps[0]))
            run.clear()
        for w, st in toks:
            if st or _apa_is_acronymish(w):
                flush()
                continue
            if w[:1].isupper():
                run.append(w)
            elif run and w.lower() in ("of", "and", "the", "de", "la", "du", "von", "van"):
                run.append(w)
            else:
                flush()
        flush()
    out = set()
    for w in singles:
        if len(w) < 2 or w.lower() in lower_seen or w.lower() in _APA_SMALL:
            continue
        if _apa_dict_proper() and _apa_dict_has_lower(w.lower()) and w not in _APA_SEED_KEEP:
            continue
        out.add(w)
    return out | {p for p in phrases if len(p) > 3}


def _apa_keep_context(refs: list = None) -> dict:
    """Everything the sentence-case pass needs, built once per request."""
    refs = refs if refs is not None else read_all_references()
    st = load_settings() or {}
    user = [str(w).strip() for w in (st.get("apa_keep_words") or []) if str(w).strip()]
    words, phrases = {}, []
    not_names = {str(w).strip().lower() for w in (st.get("apa_not_names") or [])}
    for w in list(_APA_SEED_KEEP) + sorted(_apa_learned_keep(refs)) + user:
        if " " in w.strip():
            phrases.append(w.strip())
        else:
            words[_apa_core(w).lower()] = _apa_core(w)
    for w in user:   # the researcher's spelling wins
        if " " not in w:
            words[_apa_core(w).lower()] = _apa_core(w)
    # Surnames of authors in the library (Abramović, Levinas, Wynter) when
    # no title uses the word in lowercase (so "Brown" or "Young" stay common).
    lower_seen = set()
    for r in refs:
        for k, m in enumerate(_APA_TOKEN_RE.finditer(str(r.get("title") or ""))):
            if k and m.group(0)[:1].islower():
                lower_seen.add(_apa_core(m.group(0)).lower())
    # v1.8.32: names read through _csl_names, so "Sylvia Wynter" (given name
    # first) protects Wynter as "Wynter, S." always did; editors count too.
    _PART = r"(?:van|von|de|da|del|della|der|den|du|la|le|di|dos|das|ten|ter)"
    for r in refs:
        names = _csl_names(str(r.get("authors") or "")) + _csl_names(str(r.get("editors") or ""))
        for nm in names:
            fam = str(nm.get("family") or "").strip(" {}")
            if not fam:
                continue
            giv = str(nm.get("given") or "")
            tail = re.search(r"((?:\b" + _PART + r"\s+)+)$", giv)
            if tail and " " not in fam:
                fam = tail.group(1).strip() + " " + fam   # "Max van" + "Manen"
            if " " in fam and re.fullmatch(r"(?:[a-z]+ )+[A-Z][\wÀ-ÿ'’\-]+", fam):
                phrases.append(fam)   # da Vinci, van Manen, de la Mora Velasco
                _g = re.sub(r"(?:\b" + _PART + r"\s*)+$", "", giv).strip()
                if re.fullmatch(r"[A-ZÀ-Þ][a-zà-ÿ'’\-]{2,}", _g):
                    phrases.append(_g + " " + fam)   # v1.8.57: Leonardo da Vinci
                continue
            if " " in fam or len(fam) < 3 or not fam[:1].isupper():
                continue
            if re.fullmatch(r"[A-ZÀ-Þ][a-zà-ÿ'’\-]{2,}", giv.strip()):
                phrases.append(giv.strip() + " " + fam)   # "Sylvia Wynter" in a title keeps both
            if fam.lower() in lower_seen or fam.lower() in _APA_SMALL or fam.lower() in words:
                continue
            if _apa_dict_proper():
                if not _apa_dict_has_lower(fam.lower()):
                    words[fam.lower()] = fam
            elif any(ord(ch) > 127 for ch in fam):
                words[fam.lower()] = fam   # no word list: only names no English word spells (Abramović)
    phrases = sorted(set(phrases), key=len, reverse=True)
    return {"doi_recs": _doi_records(), "not_names": not_names, "words": words, "phrases": phrases, "user": user, "dict": _apa_dict_proper()}


def _apa_sentence_case(text: str, ctx: dict) -> tuple:
    """(sentence-case text, [(start, end) spans to protect]) for APA output.
    First word and the first word after : ? ! are capitalized; protected
    words keep their capitals; in a title already in sentence case every
    capital is taken as deliberate."""
    t = re.sub(r"\s+", " ", (text or "").replace(" ", " ").replace(" ", " ")).strip()
    t = re.sub(r"\s+([:?!])", r"\1", t)
    t = re.sub(r"``(.*?)''", "\u201c\\1\u201d", t)         # LaTeX quotes
    t = re.sub(r"(?<=\d)--(?=\d)", "\u2013", t)            # 1972--1977
    t = re.sub(r"\s+--\s+", " \u2013 ", t)
    if not t:
        return "", []
    style = _apa_title_style(t)
    # Phrase matches first (case-insensitive), recorded by span
    taken = []
    _tl = t.lower()
    for ph in ctx.get("phrases", []):
        if ph.lower() not in _tl:
            continue   # v1.8.32: cheap test first (about 300 phrases with library names)
        for m in re.finditer(r"(?<![\w])" + re.escape(ph) + r"(?![\w])", t, re.I):
            if not any(a < m.end() and m.start() < b for a, b, _p in taken):
                taken.append((m.start(), m.end(), ph))
    out, spans, pos, start = [], [], 0, True
    toks = list(_APA_TOKEN_RE.finditer(t))
    i = 0
    while i < len(toks):
        m = toks[i]
        seg_start = m.start()
        between = t[pos:seg_start]
        if re.search(r"[:?!]", between):
            start = True
        elif i and (toks[i - 1].group(0).endswith(".") or "." in between) and w_is_upper(m.group(0)):
            # "Learn. Apply. Repeat." — a new sentence, unless the period
            # closes an abbreviation (vs., e.g., et al.) or an initial
            prev = toks[i - 1].group(0).lower().rstrip(".")
            if prev not in _APA_ABBREV and not re.fullmatch(r"[a-z]", prev):
                start = True
        out.append(between)
        ph = next((x for x in taken if x[0] == seg_start), None)
        if ph:
            o0 = sum(len(s) for s in out)
            out.append(ph[2])
            spans.append((o0, o0 + len(ph[2])))
            pos = ph[1]
            while i < len(toks) and toks[i].start() < ph[1]:
                i += 1
            start = False
            continue
        w = m.group(0)
        core = _apa_core(w)
        o0 = sum(len(s) for s in out)
        keep = ctx["words"].get(core.lower())
        if keep and core.lower() not in _APA_SMALL:
            new = w.replace(core, keep, 1) if core else w
            spans.append((o0, o0 + len(new)))
        elif _apa_is_acronymish(w):
            new = w
            spans.append((o0, o0 + len(new)))
        elif style == "sentence" and w[:1].isupper() and not start:
            new = w
            spans.append((o0, o0 + len(new)))
        elif w[:1].isupper() and not start and re.match(r"\s+(?:[A-Z]\w+\s+)?\d+\b", t[m.end():]) and core.lower() in ("bill", "act", "order", "ministerial", "treaty", "article", "section", "regulation", "directive", "resolution"):
            new = w   # v1.8.56: a numbered law is a name (Bill 27)
            spans.append((o0, o0 + len(new)))
        elif w[:1].isupper() and not start and core in ctx.get("dict", ()):
            new = w
            spans.append((o0, o0 + len(new)))
        elif start:
            new = w[:1].upper() + w[1:] if style == "sentence" else w[:1].upper() + w[1:].lower()
            if style == "title" and "-" in w:
                parts = new.split("-")
                new = "-".join([parts[0]] + [p.lower() for p in parts[1:]])
            if i:   # a later sentence start: Pandoc would lowercase it in a .bib title
                spans.append((o0, o0 + len(new)))
        else:
            if "-" in w:
                new = "-".join(p if (_apa_part_acronymish(_apa_core(p)) or ctx["words"].get(_apa_core(p).lower()))
                               else p.lower() for p in w.split("-"))
            else:
                new = w.lower() if w[:1].isupper() else w
        out.append(new)
        pos = m.end()
        start = False
        i += 1
    out.append(t[pos:])
    return "".join(out), spans


def _apa_title_out(text: str, ctx: dict) -> str:
    return _apa_sentence_case(text, ctx)[0]


def _apa_bib_title(text: str, ctx: dict) -> str:
    """Sentence-case title for the .bib export with protected words braced,
    so Pandoc keeps their capitals. A lowercase word after an abbreviation
    ("vs. digital", "e.g. the") is braced too: Pandoc would read the period
    as the end of a sentence and capitalize it."""
    s, spans = _apa_sentence_case(text, ctx)
    # LaTeX specials Pandoc would read as markup ($ starts math: a title
    # "My $60 million…" came out empty)
    def _esc(x):
        return re.sub(r"(?<!\\)([$%#])", r"\\\1", x)
    for m in re.finditer(r"\.\s+([a-z][\w'’\-]*)", s):
        if not any(a <= m.start(1) < b for a, b in spans):
            spans.append((m.start(1), m.end(1)))
    pieces, last = [], 0
    for a, b in sorted(set(spans)):
        if a < last:
            continue
        pieces.append(_esc(s[last:a])); pieces.append("{" + _esc(s[a:b]) + "}"); last = b
    pieces.append(_esc(s[last:]))
    return "".join(pieces)


def _apa_lowered_words(text: str, ctx: dict) -> list:
    """Capitalized words that the sentence-case pass lowercases and that may
    be proper nouns (unknown to the word list, or no list on this machine)."""
    s, _ = _apa_sentence_case(text, ctx)
    src = {m.group(0).lower(): m.group(0) for m in _APA_TOKEN_RE.finditer(text or "")}
    outw = [m.group(0) for m in _APA_TOKEN_RE.finditer(s)]
    lowered = []
    for w in outw:
        orig = src.get(w.lower(), w)
        if orig != w and orig[:1].isupper() and w[:1].islower() and w.lower() not in _APA_SMALL:
            core = _apa_core(orig)
            if ctx.get("dict") and _apa_common_word(core):
                continue
            if core not in lowered:
                lowered.append(core)
    return lowered


_APA_PROXY_RE = re.compile(r"cyber\.[\w-]+\.ca|ezproxy|proxy\.|proquest\.com|scribd\.com|resolver\.scholarsportal|"
                           r"\.idm\.oclc\.org|libproxy", re.I)
_APA_PRESENTATION = {"conference presentation", "keynote", "talk", "poster"}
_APA_JOURNAL = {"journal", "journal article"}


def _apa_check(ref: dict, ctx: dict) -> list:
    """APA 7 issues for one reference: {field, cls, reason}.
    cls: prints (prints wrong), missing (APA element absent), case."""
    out, ref = [], _tidy(ref)   # v1.8.57: as it prints
    # v1.8.59: what the DOI's own record doesn't have isn't missing (many online
    # journals give no pages), nor is what the researcher says doesn't exist.
    _rec = (ctx.get("doi_recs") or {}).get(_norm_doi(str(ref.get("url_doi") or ""))) or {}
    _none = set(str(ref.get("apa_none") or "").split())
    if _rec.get("title") and not _rec.get("error"):
        _none |= ({"pages"} if not _rec.get("pages") and not _rec.get("article_number") else set()) | ({"volume"} if not _rec.get("volume") else set())
    def add(field, cls, reason, **more):
        if cls == "missing" and field in _none:
            return
        out.append({"field": field, "cls": cls, "reason": reason, **more})
    g = lambda k: str(ref.get(k) or "").strip()
    stype = g("source_type").lower()
    title = g("title")
    url = g("url_doi")

    # ── Case ───────────────────────────────────────────────────────────────
    if title and _apa_title_style(title) == "title":
        # The export sets the capitals. Only a word that may be a name is a question.
        low = [w for w in _apa_lowered_words(title, ctx) if _apa_core(w).lower() not in ctx.get("not_names", ())]
        if low and ctx.get("dict"):   # without a word list every word would be a question
            add("title", "case", ("is this a name? " if len(low) == 1 else "are these names? ") + ", ".join(low[:6]) + ". Prints in lowercase", names=low[:6])
    jn = g("journal")

    # ── Prints wrong ───────────────────────────────────────────────────────
    if title.endswith(":"):
        add("title", "prints", "title ends with a colon — looks cut off")
    if re.search(r"\.\s+[A-Z][\w&.' ]{0,40}\b(Press|Publishing|Publishers|Books|Verlag|Routledge|Sage|Wiley|Springer|Methuen|Autonomedia)\.?$", title):
        add("title", "prints", "the publisher is pasted into the title — move it to Publisher")
    if re.search(r"``|''|\s{2,}", title):
        add("title", "prints", "stray markup or double spaces in the title")
    a = g("authors")
    if re.search(r"\(eds?\.?\)", a, re.I):
        add("authors", "prints", "an editor is stored as an author with \"(Ed.)\" — prints \"(Ed. ).\"; in Edit, move the name to Editors and leave Authors blank")
    if url and _APA_PROXY_RE.search(url):
        add("url_doi", "prints", "readers cannot open this link (library proxy, login or file host) — use the DOI or an open URL")
    pub = g("publisher")
    if re.search(r"Press(Oxford|New York|Cambridge|London)$", pub):
        add("publisher", "prints", f"publisher garbled by CrossRef: \"{pub}\"")

    # ── Missing APA elements, by type ──────────────────────────────────────
    if stype in _APA_JOURNAL:
        if not jn:
            add("journal", "missing", "journal article with no journal name")
        else:
            if not g("volume"):
                add("volume", "missing", "no volume")
            if not g("pages") and not g("article_number"):
                add("pages", "missing", "no page range or article number")
    elif stype == "book":
        if not pub:
            add("publisher", "missing", "book with no publisher")
    elif stype == "chapter":
        miss = [n for n, k in (("book title", "journal"), ("editors", "editors"),
                               ("pages (or a chapter number)", "pages"), ("publisher", "publisher"))
                if not g(k) and not (k == "pages" and g("chapter_number"))]
        if miss:
            add("chapter", "missing", "chapter missing " + ", ".join(miss))
    elif stype in ("conference", "conference paper"):
        if jn:
            if not g("pages") and not g("article_number"):
                add("pages", "missing", "proceedings paper with no pages")
        else:
            miss = [n for n, k in (("conference name", "event_title"), ("place", "event_place"),
                                   ("conference dates", "event_date")) if not g(k)]
            if miss:
                add("event", "missing", "conference item with no proceedings: give " + ", ".join(miss)
                    + " (or the proceedings title)")
    elif stype in _APA_PRESENTATION:
        miss = [n for n, k in (("conference name", "event_title"), ("place", "event_place"),
                               ("conference dates", "event_date")) if not g(k)]
        if miss:
            add("event", "missing", "presentation missing " + ", ".join(miss))
    elif stype == "report" and not pub:
        add("publisher", "missing", "report with no issuing organization (Publisher)")
    return out


# Severity by use: (not cited, cited in a Writing file)
_APA_SEV = {"prints": ("warning", "critical"), "missing": ("missing", "warning"), "case": ("info", "warning")}
_APA_RANK = {"critical": 4, "warning": 3, "missing": 2, "noise": 1, "info": 0}


def _apa_level(issues: list, cited: bool) -> list:
    return [dict(i, severity=_APA_SEV.get(i["cls"], ("info", "info"))[1 if cited else 0]) for i in issues]


def _apa_worst(issues: list) -> str:
    if not issues:
        return ""
    return max((i["severity"] for i in issues), key=lambda s: _APA_RANK.get(s, 0))


_DUPE_MEMO = {"at": None, "out": {}}


def _dupe_issues(refs: list) -> dict:
    """{file: issues} for references that look like the same work. Worked out
    again only when something it compares has changed (v1.8.56)."""
    feats = [_dupe_features(r) for r in refs]
    at = hash(tuple((r.get("_filename", ""), repr(f)) for r, f in zip(refs, feats)))
    if _DUPE_MEMO["at"] != at:
        out = {}
        for i, a in enumerate(refs):
            for j in range(i + 1, len(refs)):
                res = _dupe_compare(feats[i], feats[j])
                if res is None:
                    continue
                kind, reason = res
                prefix = "possible duplicate" if kind == "duplicate" else "review: possible duplicate"
                for x, y in ((a, refs[j]), (refs[j], a)):
                    fx, fy = x.get("_filename", ""), y.get("_filename", "")
                    out.setdefault(fx, []).append({"field": "library", "severity": "warning", "reason": f"{prefix} of {fy} ({reason})",
                                                   **({"doi_why": ["shared"]} if "wrong DOI" in reason else {"dup": fy})})
        _DUPE_MEMO.update(at=at, out=out)
    return {k: [dict(i) for i in v] for k, v in _DUPE_MEMO["out"].items()}


def _apa_annotate(refs: list) -> list:
    """Adds apa, apa_worst and cited_in to each ref dict (read time only)."""
    ctx = _apa_keep_context(refs)
    cited = _cited_in_writing(refs=refs)
    for r in refs:
        fn = r.get("_filename", "")
        c = cited.get(fn, [])
        r["cited_in"] = c
        _t = _tidy(r)
        r["core_id"] = _core_id(_t)   # v1.8.49
        r["tidied"] = _t.get("_tidied") or {}   # v1.8.57: what prints instead of what is stored
        r["apa"] = _apa_level(_apa_check(r, ctx), bool(c))
        r["apa_title"] = _apa_title_out(str(_t.get("title") or ""), ctx)
        r["apa_worst"] = _apa_worst(r["apa"])
    try:
        dup = _dupe_issues(refs)   # so the audit buttons count what Audit tools counts
    except Exception:
        dup = {}
    for r in refs:
        r["dup_of"] = [i["reason"] for i in dup.get(r.get("_filename", ""), [])]
    return refs


def _keys_used(body: str) -> dict:
    """{@key: times} as cited in a text, in order of first use."""
    out = {}
    for k in _CITE_AT_RE.findall(body or ""):
        k = k.rstrip(".:")
        out[k] = out.get(k, 0) + 1
    return out


def _two_keys_note(ref: dict, used: dict) -> str:
    """v1.8.51: one source cited under its old and its new key in the same text.
    Both keys work, but Zettlr counts two works. "" when there is only one."""
    own = [k for k in dict.fromkeys([ref.get("export_key", ""), _export_cite_key(ref)[0]] + _aliases(ref)) if k and used.get(k)]
    if len(own) < 2:
        return ""
    yr = str(ref.get("year") or "n.d.")
    return ("one source under " + ("two" if len(own) == 2 else str(len(own))) + " keys: " + ", ".join(f"@{k} ({used[k]}\u00d7)" for k in own)
            + f". Zettlr lists it {'twice' if len(own) == 2 else str(len(own)) + ' times'}, as {yr}a and {yr}b. In Zettlr, replace "
            + " and ".join("@" + k for k in own[1:]) + f" with @{own[0]}, then import the text again")


def _writing_refcheck(refs: list = None) -> dict:
    """Per Writing file: cited references with their problems, and @keys
    that no reference answers to (Pandoc prints those as ???)."""
    refs = refs if refs is not None else read_all_references()
    ctx = _apa_keep_context(refs)
    key_to_ref = {}
    for r in refs:
        for k in [r.get("export_key", ""), _export_cite_key(r)[0]] + _aliases(r):
            if k:
                key_to_ref.setdefault(k, r)
    feats = {r.get("_filename", ""): _dupe_features(r) for r in refs}
    out = {}
    for fp in sorted(WRITING_DIR.glob("*.md")):
        try:
            text = fp.read_text(encoding="utf-8")
        except Exception:
            continue
        slug = fp.stem
        body = text
        if text.startswith("---") and text.count("---") >= 2:
            head, body = text.split("---", 2)[1], text.split("---", 2)[2]
            for line in head.splitlines():
                if line.startswith("slug: "):
                    slug = line[6:].strip() or slug
        _wfp, _wmeta, _wbody = _read_writing(fp.stem)
        if _wfp:
            body = _writing_cite_text(_wmeta, slug, _wbody)   # v1.8.34: the imported text counts
        keys, unknown = [], []
        used = _keys_used(body)
        for k in used:
            (keys if k in key_to_ref else unknown).append(k)
        rows, seen = [], set()
        for k in keys:
            r = key_to_ref[k]
            fn = r.get("_filename", "")
            if fn in seen:
                continue
            seen.add(fn)
            issues = _apa_level(_apa_check(r, ctx), True)
            ai = r.get("audit_issues") or []
            if isinstance(ai, str):
                try:
                    ai = json.loads(ai)
                except Exception:
                    ai = []
            for i in ai:
                if isinstance(i, dict) and i.get("severity") in ("critical", "warning") and i.get("field") != "keywords":
                    issues.append({"field": i.get("field", ""), "cls": "audit", "severity": i["severity"],
                                   "reason": i.get("reason", "")})
            if _is_secondary(r):
                issues.append({"field": "secondary_citation", "cls": "prints", "severity": "critical",
                               "reason": "secondary citation cited with @ — it is not in the export, so it prints as ???; "
                                         "cite the source you read and write \"as cited in\""})
            _two = _two_keys_note(r, used)
            if _two:
                issues.append({"field": "two_keys", "cls": "prints", "severity": "critical", "reason": _two})
            fa = feats.get(fn)
            for r2 in refs:
                fn2 = r2.get("_filename", "")
                if fn2 == fn:
                    continue
                res = _dupe_compare(fa, feats.get(fn2))
                if res:
                    issues.append({"field": "library", "cls": "prints", "severity": "critical",
                                   "reason": f"possible duplicate of {fn2} ({res[1]}) — two records print as 2001a / 2001b"})
            rows.append({"key": k, "filename": fn, "title": r.get("title", ""), "year": r.get("year", ""),
                         "authors": r.get("authors", ""), "issues": issues, "worst": _apa_worst(issues)})
        out[slug] = {"file": fp.name, "cited": rows, "unknown_keys": unknown,
                     "clean": sum(1 for x in rows if not x["issues"] or x["worst"] in ("info", "noise")),
                     "attention": sum(1 for x in rows if x["worst"] in ("warning", "critical"))}
    return out


@app.route("/api/writing/refcheck", methods=["GET"])
def writing_refcheck():
    slug = (request.args.get("slug") or "").strip()
    data = _writing_refcheck()
    if slug:
        data = {slug: data.get(slug, {"cited": [], "unknown_keys": [], "clean": 0, "attention": 0})}
    return jsonify(data)


@app.route("/api/apa/keep-words", methods=["GET", "POST"])
def apa_keep_words():
    """The researcher's list of words APA output keeps capitalized
    (proper nouns the rules cannot know). Merged into settings."""
    st = load_settings() or {}
    if request.method == "POST":
        _body = request.get_json(silent=True)
        if not isinstance(_body, dict) or "words" not in _body:
            # v1.8.36 audit: a bad body used to save an empty list (wiping it)
            return jsonify({"error": "Send {words: ...}"}), 400
        raw = _body.get("words", "")
        items = raw if isinstance(raw, list) else re.split(r"[\n,;]+", str(raw))
        clean = []
        for w in items:
            w = re.sub(r"\s+", " ", str(w)).strip()[:60]
            if w and re.fullmatch(r"[\wÀ-ÖØ-öø-ÿĀ-ž'’\-\. ]+", w) and w not in clean:
                clean.append(w)
        st = update_settings({"apa_keep_words": clean[:500]})
    ctx = _apa_keep_context()
    return jsonify({"words": st.get("apa_keep_words") or [], "learned": sorted(_apa_learned_keep(read_all_references())),
                    "seed": _APA_SEED_KEEP, "word_list": bool(ctx["dict"])})


@app.route("/api/apa/name", methods=["POST"])
def apa_name():
    """v1.8.57: {word, name: true|false}: the answer to "is this a name?", for
    every title. A name keeps its capital; anything else isn't asked again."""
    d = request.get_json(silent=True)
    d = d if isinstance(d, dict) else {}
    w = re.sub(r"\s+", " ", str(d.get("word") or "")).strip()[:60]
    if not re.fullmatch(r"[\wÀ-ÖØ-öø-ÿĀ-ž'’\-\. ]+", w) or not isinstance(d.get("name"), bool):
        return jsonify({"error": "Send {word, name: true or false}"}), 400
    st = load_settings() or {}
    yes = [x for x in st.get("apa_keep_words") or [] if str(x).lower() != w.lower()]
    no = [x for x in st.get("apa_not_names") or [] if str(x).lower() != w.lower()]
    (yes if d["name"] else no).append(w)
    update_settings({"apa_keep_words": yes[-500:], "apa_not_names": no[-500:]})
    return jsonify({"status": "saved", "word": w, "name": d["name"]})


@app.route("/api/references/audit", methods=["GET"])
def audit_references():
    """
    Scan all canonical reference files for corrupt or malformed fields.
    Returns a list of refs with issues, sorted critical-first.
    Query params:
      severity=critical|warning|noise  (default: all)
      limit=N                          (default: 200)
    """
    severity_filter = request.args.get("severity", "").lower()
    try:
        limit = int(request.args.get("limit", 200))
    except ValueError:
        limit = 200

    severity_rank = {"critical": 0, "warning": 1, "missing": 2, "noise": 3, "info": 4}
    results = []

    all_refs = list(read_all_references())

    # ── Field-quality audit ────────────────────────────────────────────────
    issue_map = {}   # filename → list of issues
    link_issues = _audit_cited_via(all_refs)
    doi_issues = _doi_audit(all_refs)   # v1.8.44: from DOIs already looked up
    # v1.8.31: APA 7 checks, quiet (info) unless a Writing file cites the ref
    try:
        _apa_annotate(all_refs)
    except Exception:
        pass
    for ref in all_refs:
        fname  = ref.get("_filename", "")
        apa = [{"field": "APA " + i["field"], "severity": i["severity"],
                **({"names": i["names"]} if i.get("names") else {}), "reason": i["reason"] + (" (cited in " + ", ".join(ref.get("cited_in") or []) + ")" if ref.get("cited_in") else "")}
               for i in (ref.get("apa") or [])]
        issues = _audit_ref(_tidy(ref)) + link_issues.get(fname, []) + doi_issues.get(fname, []) + apa
        if issues:
            issue_map[fname] = issues

    # ── Dedup audit (passive discovery) ───────────────────────────────────
    # For each ref, check it against all subsequent refs in the list.
    # _is_likely_duplicate(rec, list) returns the first matching ref or None.
    # We call it with a single-element list so we get a precise pairwise signal.
    # Only flags pairs once; surfaces both members with a cross-reference.
    for fa, iss in _dupe_issues(all_refs).items():
        issue_map.setdefault(fa, []).extend(iss)

    # ── Build results ──────────────────────────────────────────────────────
    ref_by_fname = {r.get("_filename", ""): r for r in all_refs}
    for fname, issues in issue_map.items():
        if severity_filter and not any(i["severity"] == severity_filter for i in issues):
            continue
        ref  = ref_by_fname.get(fname, {})
        worst = min(issues, key=lambda i: severity_rank.get(i["severity"], 9))
        results.append({
            "filename":   fname,
            "title":      (ref.get("title") or "")[:80],
            "authors":    (ref.get("authors") or "")[:60],
            "year":       ref.get("year", ""),
            "worst":      worst["severity"],
            "issues":     issues,
        })

    results.sort(key=lambda r: severity_rank.get(r["worst"], 9))
    return jsonify({"refs": results[:limit], "total": len(results)})


@app.route("/api/references/audit/backfill", methods=["POST"])
def audit_backfill():
    """
    Rewrite every ref file that is missing audit_worst/audit_issues frontmatter.
    Field-quality only — no dedup (dedup stays library-wide, not per-file).
    Safe to call repeatedly; skips refs that already have audit_worst set.
    Returns {updated, skipped}.
    """
    updated = 0
    skipped = 0
    for filepath in sorted(REFERENCES_DIR.glob("*.md")):
        try:
            text = filepath.read_text(encoding="utf-8")
            if not text.startswith("---"):
                skipped += 1
                continue
            parts = text.split("---", 2)
            if len(parts) < 3:
                skipped += 1
                continue
            fm_raw = parts[1]
            # Skip if already scored
            if "audit_worst:" in fm_raw:
                skipped += 1
                continue
            # Parse frontmatter into dict
            meta = {}
            for line in fm_raw.strip().splitlines():
                if ": " in line:
                    k, v = line.split(": ", 1)
                    meta[k.strip()] = v.strip()
            # Compute audit flags
            _issues     = _audit_ref(_tidy(meta))
            _sev_rank   = {"critical": 3, "warning": 2, "noise": 1}
            _worst_sev  = max((_sev_rank.get(i["severity"], 0) for i in _issues), default=0)
            _worst      = {3: "critical", 2: "warning", 1: "noise", 0: "clean"}[_worst_sev]
            _issues_json = json.dumps(_issues)
            # Inject two lines before the closing --- of frontmatter
            new_fm = fm_raw.rstrip() + f"\naudit_worst: {_worst}\naudit_issues: {_issues_json}\n"
            filepath.write_text("---" + new_fm + "---" + parts[2], encoding="utf-8")
            updated += 1
        except Exception:
            skipped += 1
    return jsonify({"updated": updated, "skipped": skipped})


@app.route("/api/import/preview", methods=["POST"])
def preview_import():
    """Parse a file/text and return a count of importable records without writing anything.
    Used by the ingest confirmation modal."""
    records, fmt = [], None
    if request.files:
        file = request.files.get("file")
        if not file:
            return jsonify({"error": "No file received"}), 400
        project  = (request.form.get("project") or "").strip()
        filename = file.filename.lower()
        text = file.read().decode("utf-8", errors="replace")
        if filename.endswith(".csv"):    fmt, records = "csv",    parse_csv_import(text)
        elif filename.endswith(".bib"):  fmt, records = "bibtex", parse_bibtex_import(text)
        elif filename.endswith(".ris"):  fmt, records = "ris",    parse_ris_import(text)
        else: return jsonify({"error": f"Unsupported file type: {filename}"}), 400
    elif request.is_json:
        body = request.json
        fmt  = body.get("format","").lower()
        text = body.get("text","")
        project = body.get("project","").strip()
        if fmt == "doi":
            records = [{"title": d.strip()} for d in text.replace(",","\n").splitlines() if d.strip()]
        elif fmt == "csv":     records = parse_csv_import(text)
        elif fmt == "bibtex":  records = parse_bibtex_import(text)
        elif fmt == "ris":     records = parse_ris_import(text)
        elif fmt == "plaintext": records = [{"title": "parsed"}]  # can't count without calling model
        else: return jsonify({"error": f"Unknown format: {fmt}"}), 400
    else:
        return jsonify({"error": "No file or JSON body received"}), 400
    valid = [r for r in records if r.get("title")]
    return jsonify({"count": len(valid), "format": fmt, "project": project})


_BLANK_FIELDS = ("journal", "volume", "issue", "pages", "publisher", "isbn", "editors", "translator", "oclc", "edition", "chapter_number", "publisher_place",
                 "article_number", "original_year", "event_title", "event_place", "event_date", "genre", "accessed", "url_doi",
                 "abstract", "keywords", "imported_notes")


def _import_blanks(rec: dict, ref: dict) -> dict:
    """What an import record has and the reference in the library lacks. Only
    offered; nothing is written here. A link to a site's front page is left
    out, and "accessed" only comes with a link. seeds: type-form"""
    out = {}
    for f in _BLANK_FIELDS:
        new, old = str(rec.get(f) or "").strip(), str(ref.get(f) or "").strip()
        if not new or (old and not old.startswith("<!--")):
            continue
        if f == "url_doi" and not _norm_doi(new) and re.match(r"^https?://[^/\s]+/?$", new, re.I):
            continue
        if f == "editors" and str(ref.get("authors_are_editors") or "").lower() == "true":
            continue
        if f == "accessed" and not (out.get("url_doi") or str(ref.get("url_doi") or "").strip() or str(rec.get("url_doi") or "").strip()):
            continue
        out[f] = new
    if "accessed" in out and "url_doi" not in out and not str(ref.get("url_doi") or "").strip():
        out.pop("accessed")
    return out


@app.route("/api/import", methods=["POST"])
def import_references():
    """Import references from file upload or JSON body into the canonical library.

    Accepts CSV, BibTeX, RIS files or JSON payloads (including DOI batch
    and plaintext parsed via local LLM).  For each parsed record, runs
    dupe detection against the existing library, writes a canonical .md
    file via write_canonical_reference(), and streams SSE progress events
    back to the client.

    Returns SSE event stream: one 'ref' event per written record, 'error'
    events for parse failures, and a final 'done' event with counts.
    """
    records, parse_errors, fmt = [], [], None
    project = ""
    _import_source = "import"
    if request.files:
        file = request.files.get("file")
        if not file:
            return jsonify({"error": "No file received"}), 400
        project  = (request.form.get("project") or "").strip()
        filename = file.filename.lower()
        _import_source = Path(file.filename or "import").name   # v1.8.36
        text = file.read().decode("utf-8", errors="replace")
        if filename.endswith(".csv"):    fmt, records = "csv",     parse_csv_import(text)
        elif filename.endswith(".bib"):  fmt, records = "bibtex",  parse_bibtex_import(text)
        elif filename.endswith(".ris"):  fmt, records = "ris",     parse_ris_import(text)
        else: return jsonify({"error": f"Unsupported file type: {filename}"}), 400
    elif request.is_json:
        body = request.json
        fmt     = body.get("format", "").lower()
        text    = body.get("text", "")
        _import_source = f"pasted {fmt or 'text'}"
        project = body.get("project", "").strip()
        if fmt == "doi":
            dois = [d.strip() for d in text.replace(",", "\n").splitlines() if d.strip()]
            for doi in dois:
                result = lookup_doi(doi)
                if "_error" in result: parse_errors.append(f"{doi}: {result['_error']}")
                else: records.append(result)
        elif fmt == "csv":     records = parse_csv_import(text)
        elif fmt == "bibtex":  records = parse_bibtex_import(text)
        elif fmt == "ris":     records = parse_ris_import(text)
        elif fmt == "plaintext":
            settings  = load_settings()
            model_str = settings.get("models", {}).get("local", {}).get("reasoning", "deepseek-r1:8b")
            parse_prompt = f"""Parse the following reference list into JSON. Return ONLY a JSON array, no other text.
Each object must have: title, authors, year, source_type, url_doi, themes
authors = semicolon-separated. source_type = journal|book|chapter|conference|thesis|report|web|preprint|other

REFERENCE LIST:
{text}"""
            try:
                raw = call_ollama(model_str, parse_prompt).strip()
                if raw.startswith("```"): raw = "\n".join(raw.split("\n")[1:])
                if raw.endswith("```"):   raw = "\n".join(raw.split("\n")[:-1])
                records = json.loads(raw.strip())
                # v1.8.21: the model guessed these themes from a citation
                # string alone. They go to the holding pen, not keywords.
                for _r in records if isinstance(records, list) else []:
                    if isinstance(_r, dict):
                        _th = _r.pop("themes", "") or ""
                        _r.pop("keywords", None); _r.pop("tags", None)
                        if isinstance(_th, list):
                            _th = ", ".join(str(t) for t in _th)
                        if str(_th).strip():
                            _r["keywords_proposed"] = str(_th)
                            _r["keywords_proposed_source"] = "plaintext-parse"
            except Exception as e:
                parse_errors.append(f"Local model parse failed: {e}")
        else:
            return jsonify({"error": f"Unknown format: {fmt}"}), 400
    else:
        return jsonify({"error": "No file or JSON body received"}), 400

    imported, skipped, rejection_reasons, import_warnings = [], [], [], []
    have = []   # v1.8.52: already in the library, with the blanks this record could fill
    existing_refs = read_all_references()
    if not isinstance(records, list):
        parse_errors.append("The parser returned something other than a list of references; nothing imported.")
        records = []
    for i, rec in enumerate(records):
        if not isinstance(rec, dict):
            skipped.append(rec); rejection_reasons.append(f"Record {i+1}: not a reference record ({type(rec).__name__})")
            continue
        # v1.8.26 (#4): placeholder text is not data. A placeholder title is
        # a rejection; elsewhere the field is emptied, flagged for review,
        # and the import result says so.
        _ph = [f for f in ("title", "authors", "year", "url_doi", "journal", "publisher")
               if _PLACEHOLDER_RE.match(str(rec.get(f) or "").strip())]
        if "title" in _ph or not str(rec.get("title") or "").strip():
            reason = (f"Record {i+1}: title is a placeholder (\"{str(rec.get('title'))[:40]}\")" if "title" in _ph
                      else f"Record {i+1}: no title field — cannot create reference")
            skipped.append(rec)
            rejection_reasons.append(reason)
            continue
        for f in _ph:
            import_warnings.append(f'"{rec["title"][:60]}": {f} was a placeholder ("{str(rec.get(f))[:30]}") — emptied, marked needs review')
            rec[f] = ""
            rec["needs_review"] = True
        # Check for duplicates before writing (against the library AND the
        # records already imported from this same file)
        dup = _is_likely_duplicate(rec, existing_refs)
        if dup:
            _cmp = _dupe_compare(_dupe_features(rec), _dupe_features(dup))
            match_type = _cmp[1] if _cmp else "duplicate"
            where = "earlier in this import" if dup.get("_this_import") else "in the library"
            reason = f'"{rec["title"][:60]}": duplicate of "{dup.get("title","")[:60]}" {where} ({match_type})'
            skipped.append(rec)
            rejection_reasons.append(reason)
            if not dup.get("_this_import") and dup.get("_filename") and _cmp and _cmp[0] == "duplicate":
                _bl = _import_blanks(rec, dup)
                if _bl:
                    have.append({"file": dup["_filename"], "title": dup.get("title", ""), "fields": _bl, "source": _import_source})
            continue
        try:
            rec.setdefault("verification_status", "imported")
            rec.setdefault("reading_status", "unread")
            rec.setdefault("physical_holding", "none")
            if project and not rec.get("connections"):
                rec["connections"] = f"{project} | imported"
            rec["_import_source"] = _import_source   # v1.8.36: stamps Imported notes
            imported.append(write_canonical_reference(rec).name)
            existing_refs.append(dict(rec, _this_import=True))
        except Exception as e:
            parse_errors.append(f'"{rec.get("title","")[:60]}": write failed — {e}')

    if imported:
        log_path = SESSIONS_DIR / "imports.md"
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        log_entry = f"\n### {timestamp} — {fmt} import\n"
        if project: log_entry += f"- Project: {project}\n"
        log_entry += f"- Imported: {len(imported)}\n"
        if skipped:  log_entry += f"- Skipped: {len(skipped)}\n"
        for reason in rejection_reasons[:5]:
            log_entry += f"  - {reason[:120]}\n"
        if len(rejection_reasons) > 5:
            log_entry += f"  - ... and {len(rejection_reasons)-5} more\n"
        if parse_errors: log_entry += f"- Errors: {len(parse_errors)}\n"
        for f_name in imported[:10]:
            log_entry += f"  - {f_name}\n"
        if len(imported) > 10:
            log_entry += f"  - ... and {len(imported)-10} more\n"
        try:
            if log_path.exists():
                existing = log_path.read_text(encoding="utf-8")
                log_path.write_text(existing.rstrip() + "\n" + log_entry, encoding="utf-8")
            else:
                log_path.write_text(f"# Import Log\n{log_entry}", encoding="utf-8")
        except Exception:
            pass

    # v1.8.44: a file's DOIs are checked against its titles, in the background
    if imported and fmt != "doi":
        _new = [r for r in read_all_references() if r["_filename"] in set(imported) and _norm_doi(r.get("url_doi") or "")]
        if _new and _doi_check_start(_new):
            import_warnings.append(f"{len(_new)} DOI{'s are' if len(_new) > 1 else ' is'} being checked against the titles; any that don't fit will be listed under Audit tools in References")

    return jsonify({"format": fmt, "imported": len(imported), "skipped": len(skipped),
                     "errors": parse_errors, "rejection_reasons": rejection_reasons, "warnings": import_warnings,
                     "files": imported, "project": project, "have": have})


@app.route("/api/doi-lookup", methods=["POST"])
def doi_lookup():
    doi = request.json.get("doi", "")
    if not doi: return jsonify({"error": "No DOI provided"}), 400
    if _eric_id(doi):
        return jsonify(lookup_eric(_eric_id(doi)))   # v1.8.47
    isbn, oclc = _norm_isbn(str(doi)), _oclc_typed(doi) or (_norm_oclc(doi) if "worldcat.org" in str(doi).lower() else "")
    if isbn or oclc:   # v1.8.57
        rec = lookup_book(isbn) if isbn else lookup_book("", oclc)
        if rec.get("_error"):
            if oclc and "no record" in rec["_error"]:
                rec["_error"] += f". It is the only open catalogue that answers to OCLC numbers. See https://www.worldcat.org/oclc/{oclc} and add the book by hand"
            return jsonify(rec)
        return jsonify({k: v for k, v in dict(rec, keywords=_id_keywords(rec, "isbn"), keywords_source="open library", oclc=oclc).items() if v and not k.startswith("_kw")})
    return jsonify(lookup_doi(doi))


@app.route("/api/setup-status", methods=["GET"])
def setup_status():
    has_any_cloud_key = any([
        bool(KEYS.get("gemini")),
        bool(KEYS.get("anthropic")),
        bool(KEYS.get("openai")),
    ])
    ollama_models_path = os.getenv("OLLAMA_MODELS_PATH", "")
    setup_file = "setup.env" if (APP_ROOT / "setup.env").exists() else ".env"
    return jsonify({
        "configured":        has_any_cloud_key,
        "has_gemini":        bool(KEYS.get("gemini")),
        "has_anthropic":     bool(KEYS.get("anthropic")),
        "has_openai":        bool(KEYS.get("openai")),
        "has_ollama_path":   bool(ollama_models_path),
        "ollama_models_path": ollama_models_path,
        "setup_file":        setup_file,
        "setup_file_path":   str(APP_ROOT / setup_file),
    })


@app.route("/api/local-models", methods=["GET"])
def get_local_models():
    import urllib.request as _ur
    LOCAL_MODEL_MAP = {
        "deepseek": ["deepseek-r1"],
        "qwen":     ["qwen2.5", "qwen"],
        "mistral":  ["mistral"],
        "gemma":    ["gemma4", "gemma"],
        "llama":    ["llama3.1", "llama3", "llama"],
        "cohere":   ["command-r7b", "command-r"],
    }
    installed = {}
    try:
        req = _ur.Request(f"{OLLAMA_BASE}/api/tags", headers={"Content-Type": "application/json"})
        with _ur.urlopen(req, timeout=5) as r:
            data = json.loads(r.read())
        ollama_models = {m["name"]: m for m in data.get("models", [])}
        claimed_ollama_names = set()
        for chip_key, prefixes in LOCAL_MODEL_MAP.items():
            found = None
            for name, info in ollama_models.items():
                for prefix in prefixes:
                    if name.startswith(prefix):
                        found = {"installed": True, "model_str": name, "size_gb": round(info.get("size", 0) / 1e9, 1)}
                        claimed_ollama_names.add(name)
                        break
                if found:
                    break
            installed[chip_key] = found or {"installed": False, "model_str": None, "size_gb": 0}
        for name, info in ollama_models.items():
            if name not in claimed_ollama_names:
                chip_key = "ollama:" + name
                installed[chip_key] = {"installed": True, "model_str": name, "size_gb": round(info.get("size", 0) / 1e9, 1), "dynamic": True}
    except Exception as e:
        for chip_key in LOCAL_MODEL_MAP:
            installed[chip_key] = {"installed": None, "model_str": None, "size_gb": 0, "error": str(e)}
    return jsonify(installed)


@app.route("/api/key-status", methods=["GET"])
def key_status():
    return jsonify({
        "gemini":    bool(KEYS.get("gemini")),
        "anthropic": bool(KEYS.get("anthropic")),
        "openai":    bool(KEYS.get("openai")),
        "deepseek":  True,
        "gemma":     True,
        "llama":     True,
        "qwen":      True,
        "mistral":   True,
        "cohere":    True,
    })


# ─── Gemini (v1.8.30) ──────────────────────────────────────────────────────────
# Dec 10 diagnosis on the server: the free-tier key gets HTTP 503 "high demand"
# within ~3 s, or no answer for 60-170 s. Not a network or library fault.
# So: one shared client (google-genai 3.x closes a client nobody holds), a
# per-attempt limit, a few spaced retries inside an overall budget, and a
# plain-language reason when Google never answers.
GEMINI_MODEL          = "gemini-3.8-flash"  # verified: 2026-12
GEMINI_ATTEMPT_SECS   = 60
GEMINI_BUDGET_SECS    = 170
GEMINI_RETRY_WAITS    = (6, 15, 30)
_gemini_client        = None
_gemini_client_lock   = threading.Lock()


def _gemini_get_client():
    global _gemini_client
    with _gemini_client_lock:
        if _gemini_client is None:
            from google import genai as _gg
            _gemini_client = _gg.Client(api_key=KEYS["gemini"])
        return _gemini_client


def _gemini_classify(err) -> tuple:
    """(kind, retry?, plain message) for a Gemini exception."""
    s = f"{type(err).__name__}: {err}"
    low = s.lower()
    code = getattr(err, "code", None) or getattr(err, "status_code", None)
    try:
        code = int(code) if code is not None else None
    except (TypeError, ValueError):
        code = None
    if code == 503 or "503" in s or "unavailable" in low or "high demand" in low or "overloaded" in low:
        return ("busy", True, "Google is busy (high demand on Gemini).")
    if code == 429 or "429" in s or "resource_exhausted" in low or "quota" in low:
        return ("limit", True, "Google's free-tier limit was reached for now.")
    if "timeout" in low or "timed out" in low or "deadline" in low or "504" in s:
        return ("timeout", True, "Google sent no answer within the time limit.")
    if code in (401, 403) or "api key" in low or "permission" in low or "unauthenticated" in low:
        return ("key", False, "Google rejected the API key: check GOOGLE_API_KEY in setup.env.")
    if code == 404 or "not found" in low:
        return ("model", False, f"Google does not recognise the model name {GEMINI_MODEL}.")
    if code and 500 <= code < 600:
        return ("busy", True, f"Google had a server error ({code}).")
    return ("other", False, "Gemini error: " + s[:160])


def _gemini_generate(prompt: str, budget: float = None, sleep=time.sleep) -> tuple:
    """Return (text, None) or (None, plain message). Never raises."""
    budget = GEMINI_BUDGET_SECS if budget is None else budget
    t0 = time.time()
    try:
        from google.genai import types as _gt
        client = _gemini_get_client()
    except Exception as e:
        return (None, "Gemini is not available on this server (google-genai): " + str(e)[:120])
    tries, last_msg, kinds = 0, "", []
    waits = list(GEMINI_RETRY_WAITS)
    while True:
        tries += 1
        left = budget - (time.time() - t0)
        per = max(5, min(GEMINI_ATTEMPT_SECS, int(left)))
        try:
            r = client.models.generate_content(
                model=GEMINI_MODEL, contents=prompt,
                config=_gt.GenerateContentConfig(http_options=_gt.HttpOptions(timeout=per * 1000)),
            )
            text = (getattr(r, "text", None) or "").strip()
            if text:
                return (text, None)
            kind, retry, last_msg = ("empty", True, "Google returned an empty answer.")
        except Exception as e:
            kind, retry, last_msg = _gemini_classify(e)
        kinds.append(kind)
        if not retry or not waits:
            break
        wait = waits.pop(0)
        if (time.time() - t0) + wait + 5 > budget:
            break
        sleep(wait)
    elapsed = int(time.time() - t0)
    tail = f" Tried {tries} time{'s' if tries != 1 else ''} over {elapsed} s." if tries > 1 else ""
    return (None, last_msg + tail)


_CONTEXT_MAX = 4000


def _project_context(slug: str) -> str:
    """A project's own researcher context, or ""."""
    slug = str(slug or "").strip()
    if not slug or "/" in slug or "\\" in slug or ".." in slug:
        return ""
    fp = PROJECTS_DIR / (slug + ".md")
    if not fp.is_file():
        return ""
    parts = fp.read_text(encoding="utf-8").split("---", 2)
    return _unesc_heads(_extract_section_text(parts[2], "Researcher Context")) if len(parts) == 3 else ""


def _writing_project(slug: str) -> str:
    """The project a writing piece belongs to, or ""."""
    slug = str(slug or "").strip()
    if not slug or "/" in slug or "\\" in slug or ".." in slug or not (WRITING_DIR / (slug + ".md")).is_file():
        return ""
    m = re.search(r"(?m)^project:[ \t]*(\S.*)$", (WRITING_DIR / (slug + ".md")).read_text(encoding="utf-8")[:3000])
    return m.group(1).strip() if m else ""


def _researcher_context(project: str = "", writing: str = "") -> tuple:
    """(text, where it came from). v1.8.39: the project's own, else the general one."""
    for slug in (str(project or "").strip(), "" if project else _writing_project(writing)):
        text = _project_context(slug)
        if text:
            return text, f"project {slug}"
    text = _general_context()
    return text, ("general" if text else "")


# v1.8.39: "sounding" (about 50 words). Like \\sloppy in a Pandoc header,
# a line may run a little loose so that it doesn't break.
_LOOSE_WORDS = 110


def _loose_end(text: str) -> str:
    """A sounding answer that ran on is ended at a full sentence, never inside
    one. Up to about twice the 50 words asked for is left as it is."""
    body, outside = _split_outside(text or "")
    if len(body.split()) <= _LOOSE_WORDS:
        return text
    kept, n = [], 0
    for m in re.finditer(r"\S.*?(?:[.!?][\"”’')\]]*(?=\s|$)|$)", body, re.S):
        w = len(m.group(0).split())
        if kept and n + w > _LOOSE_WORDS:
            break
        kept.append(m.group(0).strip()); n += w
    out = " ".join(kept).strip()
    if len(out) < len(re.sub(r"\s+", " ", body).strip()):
        out += " …"
    if outside:
        out += "\n\n" + _OUTSIDE_HEAD + "\n" + "\n".join("- " + i for i in outside)
    return out


# The one line asked for before a longer answer (~200 words and up). Saved
# with the session, never sent to a model. seeds: the-compass
_LINE_SURE = ("clearly", "probably", "maybe", "doubtfully")
_LINE_VERBS = ("extends", "supports", "contradicts", "depends on", "is the same idea as", "other")


def _clean_line(d) -> dict:
    """The line as checked fields, or {} when it isn't complete."""
    if not isinstance(d, dict):
        return {}
    t = lambda k, n=160: re.sub(r"\s+", " ", str(d.get(k) or "")).strip()[:n]
    slot = lambda k: t(k).lstrip("@").strip()
    if d.get("form") == "connect":
        out = {"form": "connect", "a": slot("a"), "b": slot("b"), "sure": t("sure"), "verb": t("verb"),
               "because": t("because", 1000)}
        if out["sure"] not in _LINE_SURE or out["verb"] not in _LINE_VERBS or not out["a"] or not out["b"] \
                or out["a"].lower() == out["b"].lower() or not out["because"]:
            return {}
        return out
    if d.get("form") == "read":
        out = {"form": "read", "a": slot("a"), "x": t("x", 500), "y": t("y", 500)}
        return out if out["a"] and out["x"] and out["y"] else {}
    return {}


def _line_text(ln: dict, keys: set = None) -> str:
    """The line as a sentence. A slot that is a cite key gets its @."""
    at = lambda v: ("@" + v) if (v in keys if keys is not None else re.fullmatch(r"[\w:.#$%&+?<>~/-]+", v)) else v
    if ln.get("form") == "connect":
        verb = "relates to" if ln["verb"] == "other" else ln["verb"]
        return f"{at(ln['a'])} {ln['sure']} {verb} {at(ln['b'])} because {ln['because']}"
    if ln.get("form") == "read":
        return f"Does {at(ln['a'])} mean {ln['x']}, or {ln['y']}?"
    return ""


def call_model(model, prompt, num_predict=-1, context=None):
    # Researcher context block — the project's, or the general one in settings
    # when context is not given (v1.8.39).
    # Tells the council who they're talking to and what kind of response is useful.
    # Without this block the council defaults to assistant mode regardless of synthesis mode.
    settings = load_settings()
    researcher_context = (_general_context() if context is None else context).strip()
    disposition = settings.get("disposition", "balance")
    disposition_instructions = {
        "build":     "Your role is generative — build on the researcher's ideas, extend connections, find supporting threads. Be constructive and expansive.",
        "balance":   "Your role is balanced — engage honestly with the argument, note both where it holds and where it needs work.",
        "challenge": "Your role is adversarial — find the weakest point in the argument and press it. Surface what's missing. Do not validate.",
    }
    disposition_text = disposition_instructions.get(disposition, disposition_instructions["balance"])

    word_count_map = {
        75:  "Respond in about 50 words. Finish your last sentence rather than stopping short; a few words over is fine.",
        300: "Respond in approximately 200 words or less.",
        750: "Respond in approximately 500 words or less.",
    }
    word_limit = word_count_map.get(num_predict, "")

    STYLE_PREAMBLE = (
        "Begin your response with substantive content. "
        "Do not open with affirmations, compliments, or observations about the quality of the question. "
        "Respond in plain prose. Do not use markdown headers (##, ###), bullet points, numbered lists, "
        "or bold/italic formatting unless the content is genuinely a list or requires code blocks. "
        "Write as if corresponding with a peer researcher, not tutoring a student."
        + (f" {word_limit}" if word_limit else "")
        + f"\n\nDISPOSITION: {disposition_text}"
        + "\n\n"
        + (f"RESEARCHER CONTEXT: {researcher_context}\n\n" if researcher_context else "")
    )
    prompt = STYLE_PREAMBLE + prompt
    settings  = load_settings()
    local_cfg = settings.get("models", {}).get("local", {})
    try:
        if model == "gemini" and KEYS.get("gemini"):
            # v1.8.30: google-genai only (the legacy google-generativeai path
            # is gone; Google ended its support). Retries on busy/limit/timeout
            # inside a time budget; the caller runs this in the background.
            text, err = _gemini_generate(prompt)
            return (model, text, err, 0, 0)
        elif model == "anthropic" and KEYS.get("anthropic"):
            import anthropic as _anth
            client = _anth.Anthropic(api_key=KEYS["anthropic"])
            msg = client.messages.create(model="claude-haiku-4-5", max_tokens=1024,  # verified: 2026-10
                                         messages=[{"role": "user", "content": prompt}])
            return (model, msg.content[0].text, None, msg.usage.input_tokens, msg.usage.output_tokens)
        elif model == "openai" and KEYS.get("openai"):
            from openai import OpenAI
            client = OpenAI(api_key=KEYS["openai"])
            r = client.chat.completions.create(model="gpt-4o", messages=[{"role": "user", "content": prompt}])  # verified: 2026-10
            return (model, r.choices[0].message.content, None, 0, 0)
        elif model == "deepseek":
            return (model, call_ollama(local_cfg.get("reasoning", "deepseek-r1:8b"), prompt), None, 0, 0)
        elif model == "gemma":
            return (model, call_ollama(local_cfg.get("multimodal", "gemma4:latest"), prompt), None, 0, 0)
        elif model == "llama":
            return (model, call_ollama(local_cfg.get("general", "llama3.1:8b"), prompt), None, 0, 0)
        elif model == "qwen":
            return (model, call_ollama(local_cfg.get("asia", "qwen2.5:14b"), prompt), None, 0, 0)
        elif model == "mistral":
            return (model, call_ollama(local_cfg.get("europe", "mistral:7b"), prompt), None, 0, 0)
        elif model == "cohere":
            return (model, call_ollama(local_cfg.get("canadian", "command-r7b:latest"), prompt), None, 0, 0)
        elif model.startswith("ollama:"):
            return (model, call_ollama(model[len("ollama:"):], prompt), None, 0, 0)
        else:
            return (model, None, "No key configured", 0, 0)
    except Exception as e:
        return (model, None, str(e), 0, 0)


MODEL_ORDER  = ["gemini", "anthropic", "openai", "deepseek", "qwen", "mistral", "cohere", "gemma", "llama"]
CLOUD_MODELS = {"gemini", "anthropic", "openai"}
LOCAL_MODELS = {"deepseek", "gemma", "llama", "qwen", "mistral", "cohere"}


# ─── SLM RAG — web retrieval layer ────────────────────────────────────────────
# qwen2.5:0.5b (397MB) or llama3.2:1b (1.3GB) fires after Send:
#   1. SLM builds a tight DDG search query from the researcher's prompt
#   2. DuckDuckGo HTML search fetches snippets (no API key required)
#   3. Snippets packaged as [RETRIEVED CONTEXT] block with date + coverage window
#   4. Block prepended to local model calls; Gemini gets coverage declaration only
# Observe-only — never blocks the main prompt call. Times out silently if slow.

SLM_MODELS = {"qwen2.5:0.5b", "llama3.2:1b"}
# Oldest council model cutoff (Qwen 2.5, Dec 2023) → today
RAG_COVERAGE_START = "December 2023"


_QUERY_DROP = set("""what which who whom whose when where why how is are was were be been do does did can could would should may
might will the a an of in on at to for from by with about into between and or but as if than then that this these those it its
their his her there relationship relate relates related align aligns way ways mean means meaning explain describe discuss compare
please search query""".split())


def _search_words(text: str, most: int = 7) -> str:
    """The words worth searching for (v1.8.39). The small helper model often
    hands the question back whole, and a whole question finds nothing."""
    out = []
    for w in re.findall(r"[^\W_][\w'’-]*", text or ""):
        w = re.sub(r"['’]s$", "", w)
        if len(w) > 2 and w.lower() not in _QUERY_DROP and w.lower() not in (x.lower() for x in out):
            out.append(w)
    return " ".join(out[:most])


def _ddg_snippets(query: str, max_results: int = 5) -> tuple:
    """
    Fetch DuckDuckGo Lite search snippets without an API key.
    Uses POST to lite.duckduckgo.com/lite/ — returns results where the
    html.duckduckgo.com GET endpoint bot-detects and returns a blank page.
    Class name on this endpoint is 'result-snippet' (hyphen, not underscore).
    Returns (plain-text snippets, reason when there are none).
    """
    import urllib.request as _ur
    import urllib.parse
    import html
    import re
    import ssl
    data = urllib.parse.urlencode({"q": query, "kl": "us-en"}).encode()
    req = _ur.Request(
        "https://lite.duckduckgo.com/lite/",
        data=data,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    try:
        ctx = ssl.create_default_context()
        with _ur.urlopen(req, timeout=10, context=ctx) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        app.logger.warning(f"RAG _ddg_snippets network error: {e}")
        return [], "DuckDuckGo could not be reached from the server (" + str(e)[:80] + ")"

    # lite endpoint uses class="result-snippet" (hyphen)
    snippets = re.findall(r'class=["\']result-snippet["\'][^>]*>(.*?)</(?:td|span|a)>', body, re.DOTALL)
    if not snippets:
        app.logger.warning(f"RAG _ddg_snippets: no snippets found in DDG Lite response (body len={len(body)})")
        # v1.8.39: a robot check looks like "nothing found" unless we say so
        if re.search(r"anomaly|challenge-form|bots use DuckDuckGo", body, re.I):
            return [], "DuckDuckGo answered with a robot check instead of results. Nothing is wrong with your prompt; try again later"
    clean = []
    for s in snippets[:max_results]:
        s = re.sub(r"<[^>]+>", " ", s)
        s = html.unescape(s).strip()
        s = re.sub(r"\s+", " ", s)
        if s:
            clean.append(s)
    return clean, ("" if clean else "found nothing")


@app.route("/api/rag-query", methods=["POST"])
def rag_query():
    """
    SLM RAG layer: given a researcher prompt, use a small local model to
    build a DDG search query, fetch snippets, and return a formatted
    [RETRIEVED CONTEXT] block ready to prepend to council calls.

    Body: { "prompt": str, "slm_model": "qwen2.5:0.5b"|"llama3.2:1b" }
    Returns: { "context_block": str, "coverage_window": str }
          or { "error": str } on failure (caller ignores gracefully)
    """
    body = request.json or {}
    prompt_text = (body.get("prompt") or "").strip()
    # v1.8.29: the page sends "model"; it used to be ignored (always 0.5b)
    slm_model   = (body.get("slm_model") or body.get("model") or "qwen2.5:0.5b").strip()

    if not prompt_text:
        return jsonify({"error": "empty prompt"}), 400
    if slm_model not in SLM_MODELS:
        return jsonify({"error": f"unknown SLM model: {slm_model}"}), 400

    today_str = datetime.utcnow().strftime("%Y-%m-%d")

    # Step 1: SLM builds a search query from the researcher's prompt
    query_prompt = (
        "You are a search assistant. Given a research question, output ONLY a "
        "concise web search query (5-10 words, no quotes, no explanation).\n\n"
        f"Research question: {prompt_text[:600]}\n\nSearch query:"
    )
    try:
        slm_query = call_ollama(
            slm_model, query_prompt,
            unload_after=True, num_predict=30
        ).strip().strip('"').strip("'")
    except Exception as e:
        # v1.8.30: say why, in words (the page used to show only "failed")
        es = str(e)
        if "not found" in es.lower() or "404" in es:
            return jsonify({"error": f"the search helper model {slm_model} is not installed on the server (ollama pull {slm_model})"}), 500
        if "connection" in es.lower() or "refused" in es.lower():
            return jsonify({"error": "Ollama is not answering on the server"}), 500
        return jsonify({"error": "the search helper model failed: " + es[:120]}), 500

    if not slm_query:
        return jsonify({"error": f"the search helper model {slm_model} returned no search words"}), 500

    # Step 2: Fetch DDG snippets
    slm_query = re.sub(r"(?i)^\s*(search query|query)\s*:\s*", "", slm_query.splitlines()[0]).strip(' "\'')
    if len(slm_query.split()) > 9 or "?" in slm_query:   # the question itself, not a search
        slm_query = _search_words(slm_query)
    slm_query = slm_query or _search_words(_final_block(prompt_text))
    snippets, reason = _ddg_snippets(slm_query, max_results=5)
    if not snippets and reason == "found nothing":
        again = _search_words(_final_block(prompt_text), 5)
        if again and again.lower() != slm_query.lower():
            slm_query = again
            snippets, reason = _ddg_snippets(slm_query, max_results=5)
    if not snippets:
        return jsonify({"error": f"the web search found nothing for: {slm_query[:80]}" if reason == "found nothing" else reason}), 502

    # Step 3: Package context block
    snippets_text = "\n".join(f"- {s}" for s in snippets)
    context_block = (
        f"[RETRIEVED CONTEXT — {today_str}]\n"
        f"[Coverage window: {RAG_COVERAGE_START}–{today_str}]\n"
        f"[Source: web · query: {slm_query}]\n\n"
        f"{snippets_text}\n"
        f"[END RETRIEVED CONTEXT]"
    )
    coverage_declaration = (
        f"[Web coverage window: {RAG_COVERAGE_START}–{today_str}. "
        f"Retrieved context injected into local model calls.]"
    )

    return jsonify({
        "context_block":       context_block,
        "coverage_declaration": coverage_declaration,
        "query_used":          slm_query,
        "snippet_count":       len(snippets),
    })


@app.route("/api/prompt", methods=["POST"])
def handle_prompt():
    """Main council prompt route -- dispatches a research prompt to multiple models.

    Flow: saves an early session file (so the prompt survives a crash),
    injects RAG context if present, fans out to the requested model list
    (local Ollama + cloud APIs), streams SSE progress per model, then runs
    synthesis and writes the complete session back to canonical.

    Expects JSON body with: prompt, models[], synthesis_model, synth_mode,
    num_predict, project, writing, disposition, full_prompt, rag_context,
    rag_coverage.  Returns SSE event stream.
    """
    global anthropic_tokens
    data            = request.json
    prompt          = data.get("prompt", "")
    synthesis_ctx   = data.get("synthesis_context", "").strip()
    if synthesis_ctx:
        prompt = f"[SYNTHESIS CONTEXT — generated by previous model pass]\n{synthesis_ctx}\n\n+++\n\n{prompt}"
    models          = data.get("models", [])
    synthesis_model = data.get("synthesis_model", "deepseek")
    synth_mode      = data.get("synth_mode", "survey")
    num_predict     = int(data.get("num_predict", 75))
    project_tag     = data.get("project", "")
    writing_tag     = data.get("writing", "")
    # Per-request disposition override — saves to settings so call_model picks it up
    req_disposition = str(data.get("disposition") or "").strip()
    if req_disposition in ("build", "balance", "challenge"):
        update_settings({"disposition": req_disposition})
    else:
        req_disposition = str((load_settings() or {}).get("disposition") or "balance")   # v1.8.35: recorded
    full_prompt     = data.get("full_prompt", prompt)
    # v1.8.21: follow-up linkage. Only a plain session filename that exists.
    parent_session  = (data.get("parent_session") or "").strip()
    if parent_session and ("/" in parent_session or "\\" in parent_session or ".." in parent_session
                           or not parent_session.endswith(".md") or not (SESSIONS_DIR / parent_session).exists()):
        parent_session = ""
    why = re.sub(r"[ \t]+", " ", str(data.get("why") or "")).strip()[:1000]
    # v1.8.39: ~50 words is sounding; from ~200 the page asks for one line first
    sounding = num_predict == 75 and bool(data.get("sounding"))
    line = {} if sounding else _clean_line(data.get("line"))
    if line:
        why = _line_text(line, {_export_cite_key(r)[0] for r in read_all_references()})
    ctx_text, ctx_from = _researcher_context(project_tag, writing_tag)
    extra = {"sounding": sounding, "line": line, "context": ctx_text, "context_from": ctx_from, "length": num_predict}
    # v1.8.40: the researcher's own terms that are ticked. seeds: phduffins
    ph_items = _ph_pick(data.get("phduffins"))
    extra["phduffins"] = ph_items
    extra["phduffins_declined"] = [d for d in _ph_pick(data.get("phduffins_declined")) if d["id"] not in {x["id"] for x in ph_items}]
    ph_text = _ph_block(ph_items)

    # ── Minimal session save — fires immediately before any model calls ────────
    # The prompt is the research gesture. If the stream dies (timeout, disconnect,
    # crash), the spark is captured and the session exists for review and re-fire.
    # Responses and synthesis are written back progressively as they arrive.
    early_session_path = None
    try:
        early_session_path = write_canonical_session(
            full_prompt, {}, "",
            project=project_tag, writing=writing_tag, parent_session=parent_session, why=why,
                        library_keys=None, library_ran=False, synth_flags=None, disposition=req_disposition, extra=extra
        )
    except Exception as e:
        import sys
        print(f"EARLY SESSION WRITE FAILED: {e}", file=sys.stderr, flush=True)
    extra["early_path"] = early_session_path
    # ──────────────────────────────────────────────────────────────────────────

    # ── RAG context injection ──────────────────────────────────────────────────
    # Frontend fires /api/rag-query before this call, passes back context_block
    # (full snippet block) and coverage_declaration (compact summary for cloud).
    # Local models get the full block prepended; Gemini gets coverage only.
    # Both are optional — if absent, prompt is passed through unchanged.
    rag_context    = (data.get("rag_context") or "").strip()
    rag_coverage   = (data.get("rag_coverage") or "").strip()
    prompt_local   = (f"{rag_context}\n\n{prompt}") if rag_context else prompt
    prompt_cloud   = (f"{rag_coverage}\n\n{prompt}") if rag_coverage else prompt

    # v1.8.29: library grounding. Ticked refs go to EVERY model (local and
    # cloud); when the check ran and nothing matched, the models are told so.
    lib_files = [f for f in (data.get("library_refs") or []) if isinstance(f, str) and _pen_path(f)]
    # v1.8.32: "your library has nothing on this" only when nothing matched;
    # matches you left unticked are your choice, not an empty library.
    lib_ran = bool(data.get("library_check")) and not data.get("library_matched")
    lib_pass, lib_around = _passage_choice(data, lib_files)
    lib_scope = project_tag or writing_tag
    lib_prompt = _ph_strip(full_prompt, ph_items + extra["phduffins_declined"])   # his terms aren't expected in the library
    lib_text, lib_keys, lib_meta = _grounding_block(lib_files, lib_ran, lib_prompt, lib_scope, lib_pass)
    lib_local = lib_text
    if lib_around:   # text read around a passage goes to local models only
        lib_local, lib_keys, lib_meta = _grounding_block(lib_files, lib_ran, lib_prompt, lib_scope, lib_pass, lib_around)
    # v1.8.35: who ticked each supplied source, and what the check ticked that you unticked
    _auto = {f for f in (data.get("library_auto") or []) if isinstance(f, str)}
    lib_who = {m["key"]: ("the library check" if m.get("file") in _auto else "you") for m in (lib_meta or []) if m.get("key")}
    lib_pages = {m["key"]: _pages_note(m) for m in (lib_meta or []) if m.get("passages")}
    lib_declined = []
    _decl = [f for f in (data.get("library_declined") or []) if isinstance(f, str) and _pen_path(f)][:50]
    if _decl:
        for r in read_all_references():
            if r.get("_filename") in _decl:
                lib_declined.append(_export_cite_key(r)[0])
    if ph_text:
        prompt_local = ph_text + "\n\n" + prompt_local
        prompt_cloud = ph_text + "\n\n" + prompt_cloud
    if lib_text:
        prompt_local = lib_local + "\n\n" + prompt_local
        prompt_cloud = lib_text + "\n\n" + prompt_cloud
    _now = datetime.now(timezone.utc).isoformat()
    _sess = early_session_path.name if early_session_path else ""
    _log_activity([{"ts": _now, "ref": f, "kind": "supplied", "project": project_tag, "writing": writing_tag, "session": _sess} for f in lib_files] +
                  [{"ts": _now, "ref": f, "kind": "matched", "project": project_tag, "writing": writing_tag, "session": _sess}
                   for f in (data.get("library_matched") or []) if isinstance(f, str) and _pen_path(f) and f not in lib_files])

    dynamic_local = [m for m in models if m.startswith("ollama:")]
    cloud_ordered = [m for m in MODEL_ORDER if m in models and m in CLOUD_MODELS]
    local_ordered = [m for m in MODEL_ORDER if m in models and m in LOCAL_MODELS] + dynamic_local

    def generate():
        import concurrent.futures
        results, errors = {}, {}
        # v1.8.30: cloud models run in the background from the start, in
        # parallel with the local models. Synthesis does not wait for a cloud
        # model that is still trying (Gemini on the free tier). An answer that
        # arrives after synthesis is shown on its card, marked late, and added
        # to the saved session as "(arrived after synthesis)" — also when the
        # browser has gone, because the worker's own callback writes it.
        lock  = threading.Lock()
        state = {"closed": False, "handled": set(), "session_path": None}
        cloud_futs, emitted = {}, set()

        payloads = {}

        def _cloud_payload(m, fut):
            if m in payloads:
                return payloads[m]
            payloads[m] = _cloud_payload_once(m, fut)
            return payloads[m]

        def _cloud_payload_once(m, fut):
            try:
                _m, result, error, in_tok, out_tok = fut.result()
            except Exception as e:
                return None, str(e)
            if in_tok:
                with _tokens_lock:
                    anthropic_tokens["input"]  += in_tok
                    anthropic_tokens["output"] += out_tok
            if result:
                return (_loose_end(result) if sounding else result), None
            err_msg = error or "No response"
            if m != "gemini" and ("429" in str(err_msg) or "quota" in str(err_msg).lower() or "rate" in str(err_msg).lower()):
                err_msg = "Rate limited — free tier quota exceeded. Add a paid key or retry later."
            return None, err_msg

        def _err_event(m, msg, late=False):
            soft = str(msg).startswith("Google ")
            return json.dumps({"event": "late_error" if late else "error", "model": m,
                               "error": msg, "soft": soft}) + "\n"

        def drain():
            out = []
            for m, fut in cloud_futs.items():
                if m in emitted or not fut.done():
                    continue
                emitted.add(m)
                text, err = _cloud_payload(m, fut)
                if text:
                    results[m] = text
                    out.append(json.dumps({"event": "result", "model": m, "text": text}) + "\n")
                else:
                    errors[m] = err
                    out.append(_err_event(m, err))
            return out

        def _late_done(m, fut):
            # Runs in the worker thread when a cloud call finishes. Only acts
            # once the session has been finalised and the generator has not
            # already taken care of this model.
            with lock:
                if not state["closed"] or m in state["handled"]:
                    return
                state["handled"].add(m)
                text, _err = _cloud_payload(m, fut)
                if text and state["session_path"]:
                    _append_late_response(state["session_path"], m, text)

        if cloud_ordered:
            bg = concurrent.futures.ThreadPoolExecutor(max_workers=len(cloud_ordered))
            for m in cloud_ordered:
                yield json.dumps({"event": "start", "model": m}) + "\n"
                fut = bg.submit(call_model, m, prompt_cloud, num_predict, ctx_text)
                cloud_futs[m] = fut
                fut.add_done_callback(lambda f, m=m: _late_done(m, f))
            bg.shutdown(wait=False)

        for model in local_ordered:
            for e in drain():
                yield e
            yield json.dumps({"event": "start", "model": model}) + "\n"
            time.sleep(0.05)
            yield json.dumps({"event": "heartbeat"}) + "\n"
            _, result, error, _, _ = call_model(model, prompt_local, num_predict, ctx_text)
            if result:
                result = _loose_end(result) if sounding else result
                results[model] = result
                yield json.dumps({"event": "result", "model": model, "text": result}) + "\n"
            else:
                errors[model] = error or "No response"
                yield json.dumps({"event": "error", "model": model, "error": errors[model]}) + "\n"
        for e in drain():
            yield e

        # Fewer than two answers: synthesis needs the cloud ones, so wait.
        while len(results) < (1 if sounding else 2) and any(m not in emitted for m in cloud_futs):
            concurrent.futures.wait([f for m, f in cloud_futs.items() if m not in emitted],
                                    timeout=10, return_when=concurrent.futures.FIRST_COMPLETED)
            yield json.dumps({"event": "heartbeat"}) + "\n"
            for e in drain():
                yield e

        pending = [m for m in cloud_futs if m not in emitted]
        for m in pending:
            yield json.dumps({"event": "background", "model": m,
                              "message": "Still trying in the background." if sounding else "Still trying in the background — the synthesis went ahead without it."}) + "\n"

        synthesis = ""
        synth_flags = []
        attr_flags = []
        if len(results) > 1 and not sounding:   # sounding: only if asked (Re-synthesise)
            yield json.dumps({"event": "synthesis_start"}) + "\n"
            synthesis = run_synthesis(prompt, results, synthesis_model=synthesis_model, synth_mode=synth_mode)
            yield json.dumps({"event": "synthesis", "text": synthesis}) + "\n"
            # v1.8.29: terms the synthesis attributes to models that none of them said
            synth_flags = _synthesis_claim_check(synthesis, results, full_prompt)
            yield json.dumps({"event": "synthesis_check", "flags": synth_flags}) + "\n"
        # v1.8.30: citations in the responses that the library cannot back
        attr_flags = _attribution_check(results, lib_meta)
        _said = dict(results, synthesis=synthesis) if synthesis else dict(results)
        attr_flags += _quote_check(_said, lib_meta, full_prompt, " ".join(d[k] for d in ph_items for k in _PH_ANSWERS))   # v1.8.38
        if attr_flags:
            yield json.dumps({"event": "attribution_check", "flags": attr_flags}) + "\n"
        # v1.8.38: whose link is it, and what the passages lean on
        link_flags = _ph_credit_check(_said, ph_items, lib_meta) + _link_check(_said, lib_meta)
        if link_flags:
            yield json.dumps({"event": "link_check", "flags": link_flags}) + "\n"
        outside = [{"model": m, "item": i} for m, t in results.items() for i in _split_outside(t)[1]] \
            if any(m.get("passages") for m in lib_meta or []) else []
        if outside:
            yield json.dumps({"event": "outside_light", "items": outside}) + "\n"

        session_filename = None
        with lock:
            if results or early_session_path:
                try:
                    if early_session_path and early_session_path.exists():
                        updated_path = write_canonical_session(
                            full_prompt, results, synthesis,
                            project=project_tag, writing=writing_tag, parent_session=parent_session, why=why,
                            library_keys=lib_keys, library_ran=lib_ran, synth_flags=synth_flags, disposition=req_disposition, library_who=lib_who, library_declined=lib_declined,
                            attr_flags=attr_flags, library_pages=lib_pages, link_flags=link_flags, outside=outside, extra=extra
                        )
                        if updated_path and updated_path != early_session_path:
                            early_session_path.unlink(missing_ok=True)
                        session_filename = (updated_path or early_session_path).name
                        state["session_path"] = updated_path or early_session_path
                    elif results:
                        saved_path = write_canonical_session(
                            full_prompt, results, synthesis,
                            project=project_tag, writing=writing_tag, parent_session=parent_session, why=why,
                            library_keys=lib_keys, library_ran=lib_ran, synth_flags=synth_flags, disposition=req_disposition, library_who=lib_who, library_declined=lib_declined,
                            attr_flags=attr_flags, library_pages=lib_pages, link_flags=link_flags, outside=outside, extra=extra
                        )
                        session_filename = saved_path.name if saved_path else None
                        state["session_path"] = saved_path
                    else:
                        session_filename = early_session_path.name if early_session_path else None
                        state["session_path"] = early_session_path
                except Exception as e:
                    import sys
                    print(f"FINAL SESSION UPDATE FAILED: {e}", file=sys.stderr, flush=True)
                    session_filename = early_session_path.name if early_session_path else None
                    state["session_path"] = early_session_path
            state["closed"] = True
            # Cloud answers that finished during synthesis: record them now.
            for m in pending:
                if cloud_futs[m].done() and m not in state["handled"]:
                    state["handled"].add(m)
                    text, _err = _cloud_payload(m, cloud_futs[m])
                    if text and state["session_path"]:
                        _append_late_response(state["session_path"], m, text)

        cost = estimate_anthropic_cost(anthropic_tokens["input"], anthropic_tokens["output"])
        yield json.dumps({
            "event":              "done",
            "session_saved":      bool(results),
            "session_filename":   session_filename,
            "sounding":           sounding,
            "anthropic_cost_usd": round(cost, 4),
            "pending":            pending,
        }) + "\n"

        # Keep the stream open for late cloud answers (the card updates if
        # the page is still open; the session file is updated either way).
        waiting = [m for m in pending]
        while waiting:
            concurrent.futures.wait([cloud_futs[m] for m in waiting], timeout=10,
                                    return_when=concurrent.futures.FIRST_COMPLETED)
            yield json.dumps({"event": "heartbeat"}) + "\n"
            for m in list(waiting):
                if not cloud_futs[m].done():
                    continue
                waiting.remove(m)
                text, err = _cloud_payload(m, cloud_futs[m])
                with lock:   # save before telling the page (the callback may not have run yet)
                    if m not in state["handled"]:
                        state["handled"].add(m)
                        if text and state["session_path"]:
                            _append_late_response(state["session_path"], m, text)
                if text:
                    yield json.dumps({"event": "late_result", "model": m, "text": text}) + "\n"
                else:
                    yield _err_event(m, err, late=True)
        yield json.dumps({"event": "closed"}) + "\n"


    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"}
    )


@app.route("/api/references/<ref_filename>", methods=["PUT"])
def update_reference(ref_filename):
    """Update a single canonical reference file from the edit modal.

    Accepts a JSON body of field updates.  Reads the existing .md file,
    patches frontmatter keys and body sections (Abstract, Annotation, etc.),
    re-runs audit scoring, and writes the file back.  If the title or
    authors changed enough to alter the filename slug, renames the file
    and returns the new filename so the frontend can update its state.

    Path-traversal and sandbox checks run before any file I/O.
    """
    if "/" in ref_filename or "\\" in ref_filename or ".." in ref_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (REFERENCES_DIR / ref_filename).resolve()
    if REFERENCES_DIR.resolve() not in filepath.parents:
        return jsonify({"error": "Invalid path"}), 400
    if not filepath.exists():
        return jsonify({"error": "Reference not found"}), 404

    data = request.json or {}
    text = filepath.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "Invalid canonical format"}), 400

    meta = {}
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()

    body = parts[2]
    def replace_section(body, heading, new_content):
        return _set_section(body, heading, str(new_content)) if new_content else body

    def ensure_sections(body):
        # v1.8.36: Argument Connection retired; no longer added to refs that lack it
        for section in ["Connections", "Abstract", "Annotation", "Your Notes", "Edit History", "Status History"]:
            if not _section_span(body, section):
                placeholder = {
                    "Themes": "<!-- Conceptual themes — full phrases, one per line as: - theme -->",
                    "Connections": "<!-- Connections to writing/projects: name | note -->",
                    "Abstract": "<!-- Machine-fetched abstract — use Enrich from Index to populate -->",
                    "Annotation": "<!-- AI annotation — run Generate to populate -->",
                    "Argument Connection": "<!-- How does this source support, complicate, or challenge your research argument? -->",
                    "Your Notes": "<!-- Your own critical reading of this source -->",
                }.get(section, "")
                if placeholder:
                    body = body.rstrip() + "\n\n## " + section + "\n" + placeholder + "\n"
        return body

    body = ensure_sections(body)

    # ── v1.8.21 edit history: compare against the values BEFORE this save ────
    # Up to 1.8.20 the frontmatter comparison ran after meta had been
    # overwritten, so frontmatter edits were never logged, and every long
    # section sent by the edit modal was logged on every save whether it had
    # changed or not. Prior values were never kept. Now: short fields log
    # old → new inline; long sections log only on a real change and their
    # prior text goes to a sidecar file in canonical/history/.
    old_meta = dict(meta)
    _section_map = [("abstract", "Abstract"), ("annotation", "Annotation"),
                    ("argument_connection", "Argument Connection"),
                    ("user_notes", "Your Notes"), ("connections", "Connections"),
                    ("imported_notes", "Imported notes"),   # v1.8.36
                    ("source_text", "Copied from source")]   # v1.8.38
    # v1.8.38: copied passages arrive as a list; text sent as such (a merge)
    # is parsed first, so nothing in it can open another section.
    data.pop("source_text", None) if "source_passages" in data else None
    if "source_passages" in data or data.get("source_text"):
        try:
            _ps = data.pop("source_passages") if "source_passages" in data else _parse_passages(str(data["source_text"]))
            data["source_text"] = _serialise_passages(_ps)
        except ValueError as e:
            return jsonify({"error": f"Copied from source: {e}"}), 400
        if not data["source_text"]:
            if _extract_section_text(body, "Copied from source"):
                data["source_text"] = "<!-- passages copied from the source, with pages -->"
            else:
                data.pop("source_text")
    old_sections = {k: _extract_section_text(body, h) for k, h in _section_map}
    history_entries = []

    for key, heading in _section_map:
        if key in data and data[key]:
            new_text = str(data[key]).strip()
            if new_text != old_sections[key].strip():
                rel = _save_history_sidecar(ref_filename, key, old_sections[key], new_text)
                if old_sections[key]:
                    history_entries.append(f"{key} (prior text: {rel})")
                else:
                    history_entries.append(f"{key} (was empty; saved: {rel})")
            body = replace_section(body, heading, data[key])
            meta.pop(key, None)

    # Write all tracked frontmatter fields from data into meta
    tracked = ["title","authors","year","source_type","url_doi","cite_key",
               "journal","volume","issue","pages","publisher",
               "physical_holding","holding_location","verification_status","reading_status","needs_review","keywords",
               "genre","secondary_citation","cited_via","accessed","doi_none","isbn","key_year_ok","doi_ok",
               "cite_key_aliases","s2_id","openalex_id","eric_id","eric_only","author_orcids","pdf_file","pdf_sha256",
               "weights","abstract_source",
               # v1.8.31: APA 7 elements
               "editors","authors_are_editors","event_title","event_place","event_date",
               "article_number","original_year","edition","chapter_number","publisher_place","translator","oclc","ids_ok","apa_none"]
    _moved_oclc = False
    if {"authors", "editors", "source_type"} & set(data):
        _who = _edited_book({k: data[k] if k in data else old_meta.get(k) for k in ("source_type", "authors", "editors", "authors_are_editors")})
        if str(_who.get("authors_are_editors") or "") == "true" and _who["authors"] and not _who["editors"]:
            data = dict(data, authors=_who["authors"], editors="", authors_are_editors="true")
    for field in tracked:
        if field in data:
            val = str(data[field]).strip() if data[field] is not None else ""
            # v1.8.24 security: frontmatter is one line per key; a newline in a
            # value sent to this route would create forged keys.
            val = re.sub(r"[\r\n]+", " ", val)
            if field == "keywords" and val:
                val = normalise_keywords(val)
            if field == "source_type" and not val and (old_meta.get("source_type") or "").strip():
                # Type-wipe guard (Dec 3 bug): never overwrite a stored type
                # with an empty value. An empty select is a UI failure, not
                # a decision.
                continue
            if field == "source_type":
                val = _one_type(val)
            if field == "edition":
                val = _norm_edition(val)
            if field == "chapter_number":
                val = _norm_chapter(val)
            if field == "authors" and val:
                val = _normalise_author_tokens(val)
            if field == "cite_key":
                _old_key = (old_meta.get("cite_key") or "").strip()
                if val != _old_key:
                    _others = _existing_cite_keys() - {_export_cite_key(dict(old_meta, _filename=ref_filename))[0]} - set(_aliases(old_meta))
                    if val:
                        # A key typed by the researcher is made Pandoc-legal and unique.
                        val = _unique_key(_legal_cite_key(val) or "unknown", _others)
                    elif _old_key:
                        # Cleared on purpose: generate a fresh key (what the panel promises).
                        val = _generate_cite_key(data.get("authors", old_meta.get("authors", "")),
                                                 data.get("year", old_meta.get("year", "")),
                                                 data.get("title", old_meta.get("title", "")), _others)
                    # Both empty: the ref keeps exporting under its file name, so a
                    # key Zettlr may already use is never changed behind the scenes.
            if field == "url_doi" and val and val != (old_meta.get("url_doi") or "").strip():
                # A NEW value is normalised (DOI bare, URL cleaned). An
                # unchanged stored value is left exactly as it was.
                if _ERIC_NUM_RE.match(val):   # v1.8.47: an ERIC number typed here
                    meta["eric_id"] = _eric_id(val)
                    val = _eric_page(_eric_id(val))
                _hk, _hv = _norm_handle(val)
                if _hk:
                    val = _hv
                _d = _norm_doi(val)
                val = _d or ((_clean_url(val) or val) if val.startswith("http") else val)
            if field == "eric_id":
                if val and not _eric_id(val):
                    return jsonify({"error": f"\u201c{val[:40]}\u201d isn't an ERIC number. They look like EJ1234567 or ED123456."}), 400
                val = _eric_id(val)
            if field in ("secondary_citation", "doi_none", "key_year_ok", "authors_are_editors", "eric_only"):
                val = "true" if val.lower() in ("true", "1", "yes") else ""
            if field == "doi_ok":
                val = _norm_doi(val)
            if field == "apa_none":   # v1.8.59: parts this work doesn't have
                val = " ".join(x for x in ("journal", "volume", "pages", "publisher", "chapter", "event") if x in val.split())
            if field == "oclc":
                val = _norm_oclc(val)
            if field in ("editors", "translator") and val:
                val = _normalise_author_tokens(val)
            if field == "event_date" and val:
                val = _norm_event_date(val) or val
            if field == "original_year":
                val = val if re.fullmatch(r"\d{3,4}", val) else ""
            if field == "accessed" and val:
                val = _norm_date(val) or val
            if field == "cite_key_aliases":
                # v1.8.26 security: aliases make extra keys export, so only the
                # merge route may set them (never the edit panel or the API).
                # v1.8.30 audit: checked on a server-side marker the merge
                # route sets; the "_source" a client sends no longer counts.
                if getattr(_flask_g, "internal_source", "") != "merge":
                    continue
                val = ", ".join(_aliases({"cite_key_aliases": val}))
            if field == "abstract_source":
                val = re.sub(r"[^\w .()\-/:]", "", val)[:60]
            if field == "weights":
                # v1.8.30: source weight is the researcher's judgment only —
                # set by the A/S/C chip (its own route), never by the edit
                # panel, a fixer or a model. Internal; never exported.
                if getattr(_flask_g, "internal_source", "") != "weight":
                    continue
                val = _weights_str(_parse_weights(val))
            if field == "pdf_file" and val and not _attachment_path(val):
                continue   # v1.8.27: only a stored attachment can be linked
            if field == "pdf_sha256":
                val = re.sub(r"[^0-9a-f]", "", val.lower())[:64]
            if field in ("s2_id", "openalex_id"):
                val = re.sub(r"[^\w]", "", val)[:40]
            if field in ("isbn", "url_doi") and _oclc_typed(val):   # v1.8.57: in the wrong box
                meta["oclc"] = _oclc_typed(val)
                if str(old_meta.get("oclc") or "") != meta["oclc"]:
                    history_entries.append(f"oclc: {_fm_value(old_meta.get('oclc', ''))} \u2192 {_fm_value(meta['oclc'])}")
                _moved_oclc, val = True, ""
            if field == "oclc" and _moved_oclc and not val:
                continue
            if field == "isbn" and val:
                # An invalid ISBN is kept as typed; the audit flags it.
                val = _norm_isbn(val) or val
            old_val = str(old_meta.get(field, "") or "").strip()
            if val != old_val and not (field == "source_type" and val == _one_type(old_val)):
                history_entries.append(f"{field}: {_fm_value(old_val)} → {_fm_value(val)}")
            meta[field] = val

    # Keywords edited by hand become human-tier (provenance tiers, Dec 2).
    # v1.8.24: a Fix proposal the researcher accepted keeps its source tier
    # (openalex / openlibrary / file); only typed keywords become "human".
    _fix_ks = re.sub(r"[^a-z\- ]", "", str(data.get("_keywords_source") or "").lower())[:30]
    if "keywords" in data and (meta.get("keywords") or "") != (old_meta.get("keywords") or "") and _fix_ks:
        if meta.get("keywords"):
            history_entries.append(f"keywords_source: {_fm_value(old_meta.get('keywords_source',''))} → {_fm_value(_fix_ks)}")
            meta["keywords_source"] = _fix_ks
        else:
            meta.pop("keywords_source", None)
    elif "keywords" in data and (meta.get("keywords") or "") != (old_meta.get("keywords") or ""):
        if meta.get("keywords"):
            if (old_meta.get("keywords_source") or "") != "human":
                history_entries.append(f"keywords_source: {_fm_value(old_meta.get('keywords_source',''))} → \"human\"")
            meta["keywords_source"] = "human"
        else:
            meta.pop("keywords_source", None)

    # v1.8.30: an abstract typed or changed in the edit panel is the
    # researcher's text now; one cleared keeps no stale source label.
    if "abstract" in data and "abstract_source" not in data:
        _new_ab = str(data.get("abstract") or "").strip()
        if _new_ab and _new_ab != old_sections["abstract"].strip():
            if (old_meta.get("abstract_source") or "") != "edited by you":
                history_entries.append(f"abstract_source: {_fm_value(old_meta.get('abstract_source',''))} → \"edited by you\"")
            meta["abstract_source"] = "edited by you"

    # v1.8.46: a new key that came with new details (the DOI window, Fix). The
    # old one goes on exporting beside it, so documents that cite it still work.
    if data.get("_keep_old_key") is True and "cite_key" in data:   # v1.8.55: cleared counts too
        _was = _export_cite_key(dict(old_meta, _filename=ref_filename))[0]
        _is = _export_cite_key(dict(meta, _filename=ref_filename))[0]
        if _was != _is:
            _al = ", ".join(k for k in dict.fromkeys(_aliases(old_meta) + _aliases({"cite_key_aliases": _was})) if k != _is)
            if _al != (old_meta.get("cite_key_aliases") or ""):
                history_entries.append(f"cite_key_aliases: {_fm_value(old_meta.get('cite_key_aliases', ''))} → {_fm_value(_al)}")
                meta["cite_key_aliases"] = _al

    # Remove legacy fields from frontmatter on save
    meta.pop("tags", None)
    meta.pop("themes", None)

    meta["updated_at"] = datetime.now(timezone.utc).isoformat()

    # v1.8.26: "No DOI exists" records which indexes were searched, when a
    # Find DOI search ran in the last day (evidence, not just a checkbox).
    if meta.get("doi_none") == "true" and old_meta.get("doi_none") != "true":
        _chk = _doi_search_log.get(ref_filename)
        if _chk and (datetime.now(timezone.utc) - _chk["at"]).total_seconds() < 86400:
            meta["doi_checked"] = ", ".join(_chk["sources"]) + " (" + _chk["at"].strftime("%Y-%m-%d") + ")"
            history_entries.append(f"doi_checked: {_fm_value(meta['doi_checked'])}")

    # v1.8.24: changes accepted from the Fix panel name their source.
    _fix_src = re.sub(r"[\r\n\]\[]+", " ", str(data.get("_source") or "")).strip()[:60]
    if _fix_src and _fix_src != "weight" and history_entries:
        history_entries = [e + f" (Fix: {_fix_src})" for e in history_entries]
    body = _append_edit_history(body, history_entries)

    # Refresh the stored audit flags so the library badge reflects this edit.
    try:
        _aref = dict(meta)
        for key, heading in _section_map:
            _aref[key] = _extract_section_text(body, heading)
        _iss = _audit_ref(_tidy(_aref))
        _rank = {"critical": 3, "warning": 2, "noise": 1}
        _w = max((_rank.get(i["severity"], 0) for i in _iss), default=0)
        meta["audit_worst"]  = {3: "critical", 2: "warning", 1: "noise", 0: "clean"}[_w]
        meta["audit_issues"] = json.dumps(_iss)
    except Exception:
        pass

    # Use "is not None and v != \"\"" rather than "if v" to preserve falsy values
    # like needs_review: false and reading_status: unread which are meaningful
    fm_lines = "\n".join(f"{k}: {v}" for k, v in meta.items() if v is not None and v != "")
    new_file = f"---\n{fm_lines}\n---\n{_body_start(body)}"
    filepath.write_text(new_file, encoding="utf-8")
    return jsonify({"status": "updated", "filename": ref_filename})


@app.route("/api/references/<ref_filename>/cite-key", methods=["POST"])
def cite_key_preview(ref_filename):
    """v1.8.55, for the Edit form (seeds: key-in-sight). Writes nothing.
    {cite_key, authors, year, title} as typed -> the key it exports under now,
    the older ones that still work, and the key a save would give."""
    ref = _ref_by_file(ref_filename)
    if ref is None:
        return jsonify({"error": "Reference not found"}), 404
    d = request.get_json(silent=True)
    d = d if isinstance(d, dict) else {}
    t = {f: str(d.get(f) if d.get(f) is not None else ref.get(f) or "").strip()[:2000] for f in ("cite_key", "authors", "year", "title")}
    now, source = _export_cite_key(ref)
    stored, typed, mine = str(ref.get("cite_key") or "").strip(), t["cite_key"], _aliases(ref)
    others = _existing_cite_keys() - {now} - set(mine)
    new, taken = now, ""
    if typed != stored:
        if typed:
            legal = _legal_cite_key(typed) or "unknown"
            new = _export_cite_key({"cite_key": _unique_key(legal, others)})[0]
            if legal in others:
                who = next((r for r in _read_refs_light() if legal == _export_cite_key(r)[0] or legal in _aliases(r)), {})
                taken = f"{who.get('authors', '')[:60]} ({who.get('year', '')}) {who.get('title', '')[:80]}".strip() if who else "another reference"
        else:
            new = _export_cite_key({"cite_key": _generate_cite_key(t["authors"], t["year"], t["title"], others)})[0]
    out = {"now": now, "source": source, "also": [k for k in mine if k not in (now, new)], "new": new, "typed": typed, "taken": taken,
           "keeps": new == now or _aliases({"cite_key_aliases": now}) == [now], "suggest": ""}
    settled = str(ref.get("key_year_ok") or "") == "true" and all(t[f] == str(ref.get(f) or "").strip() for f in ("authors", "year"))
    if new == now and not settled:   # the year or first author no longer fits the key
        out["suggest"] = _rekey(ref, {f: t[f] for f in ("authors", "year", "title") if t[f]})
    return jsonify(out)


@app.route("/api/references/<ref_filename>", methods=["DELETE"])
def delete_reference(ref_filename):
    if "/" in ref_filename or "\\" in ref_filename or ".." in ref_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (REFERENCES_DIR / ref_filename).resolve()
    if REFERENCES_DIR.resolve() not in filepath.parents:
        return jsonify({"error": "Invalid path"}), 400
    if not filepath.exists():
        return jsonify({"error": "Reference not found"}), 404
    # v1.8.22: move to trash instead of unlinking. "deleted" kept for the client.
    trash_name = _move_to_trash(filepath, "references")
    return jsonify({"status": "deleted", "trashed": True, "trash_name": trash_name, "filename": ref_filename})


@app.route("/api/references/<ref_filename>/status", methods=["PATCH"])
def update_reference_status(ref_filename):
    if "/" in ref_filename or "\\" in ref_filename or ".." in ref_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (REFERENCES_DIR / ref_filename).resolve()
    if REFERENCES_DIR.resolve() not in filepath.parents:
        return jsonify({"error": "Invalid path"}), 400
    if not filepath.exists():
        return jsonify({"error": "Reference not found"}), 404

    new_status = (request.json or {}).get("status", "")
    valid = {"surfaced", "imported", "located", "verified"}
    if new_status not in valid:
        return jsonify({"error": f"Invalid status. Must be one of: {valid}"}), 400

    text = filepath.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "Invalid canonical format"}), 400

    meta = {}
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()

    old_status = meta.get("verification_status", "surfaced")
    meta["verification_status"] = new_status

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    body = parts[2]
    body = _log_line(body, "Status History", f"- {old_status} → **{new_status}** [{timestamp}]")

    fm_lines = "\n".join(f"{k}: {v}" for k, v in meta.items() if v is not None and v != "")
    filepath.write_text(f"---\n{fm_lines}\n---\n{_body_start(body)}", encoding="utf-8")
    return jsonify({"status": "updated", "verification_status": new_status})


# ─── Projects ─────────────────────────────────────────────────────────────────

@app.before_request
def _refuse_odd_names():
    """v1.8.46 audit: no file here has a null byte or a 250-character name."""
    if any("\x00" in str(v) or len(str(v)) > 250 for v in (request.view_args or {}).values()):
        return jsonify({"error": "Invalid name"}), 400


@app.route("/api/projects", methods=["GET"])
def get_projects():
    """All projects with their frontmatter, framing, onion and a count of
    references connected to each (Connections lines naming the slug exactly)."""
    projects  = []
    seen_slugs = set()
    all_refs  = read_all_references()
    for filepath in sorted(PROJECTS_DIR.glob("*.md")):
        try:
            text = filepath.read_text(encoding="utf-8")
            if text.startswith("---"):
                parts = text.split("---", 2)
                if len(parts) >= 3:
                    meta = {}
                    for line in parts[1].strip().splitlines():
                        if ": " in line:
                            k, v = line.split(": ", 1)
                            meta[k.strip()] = v.strip()
                    meta["_filename"] = filepath.name
                    if not meta.get("slug"):
                        meta["slug"] = meta.get("name", filepath.stem)
                    if not meta.get("label"):
                        meta["label"] = meta.get("slug", filepath.stem)
                    body = parts[2]
                    if _section_span(body, "Framing"):   # v1.8.39: whole-line headings only
                        meta["framing"] = _extract_section_text(body, "Framing")
                    meta["researcher_context"] = _unesc_heads(_extract_section_text(body, "Researcher Context"))   # v1.8.39
                    # Parse Research Onion section
                    if _section_span(body, "Research Onion"):
                        onion_raw = _extract_section_text(body, "Research Onion")
                        if "```json" in onion_raw:
                            try:
                                json_str = onion_raw.split("```json")[1].split("```")[0].strip()
                                meta["research_onion"] = json.loads(json_str)
                            except (json.JSONDecodeError, IndexError):
                                pass
                    slug = meta["slug"]
                    connected = [r for r in all_refs
                                 if any(slug == line.split("|")[0].strip()
                                        for line in (r.get("conn_list") or []))]
                    meta["ref_count"] = len(connected)
                    meta["ref_titles"] = [r.get("title","")[:60] for r in connected[:5]]
                    meta["archived"] = _is_archived(meta)   # v1.8.45
                    if meta["slug"] not in seen_slugs:
                        seen_slugs.add(meta["slug"])
                        projects.append(meta)
        except Exception:
            pass
    return jsonify(projects)


def _project_items_count(slug: str) -> int:
    """How many items point at a project slug (writing, notes, sessions,
    connected refs, weights, default project). A rename would orphan them."""
    n = 0
    for fp in WRITING_DIR.glob("*.md"):
        if re.search(r"^project:\s*" + re.escape(slug) + r"\s*$", fp.read_text(encoding="utf-8")[:3000], re.M):
            n += 1
    for d in (NOTES_DIR, SESSIONS_DIR):
        if d.exists():
            for fp in d.glob("*.md"):
                try:
                    head = fp.read_text(encoding="utf-8")[:4000]
                except Exception:
                    continue
                if re.search(r"^project:\s*" + re.escape(slug) + r"\s*$", head, re.M):
                    n += 1
    for r in read_all_references():
        if any(slug == line.split("|")[0].strip() for line in (r.get("conn_list") or [])) \
                or re.search(r"(?:^|,)\s*" + re.escape(slug) + r"\s*=", r.get("weights", "") or ""):
            n += 1
    if (load_settings() or {}).get("default_project") == slug:
        n += 1
    return n


@app.route("/api/projects/<project_slug>", methods=["PUT"])
def update_project(project_slug):
    """Edit a project's label, status, abstract, framing and Research Onion.
    The slug can only change while nothing points at it (v1.8.34): renaming
    used to rename the project file alone and orphan every item that names
    the old slug. A rename that carries everything with it is planned."""
    safe = project_slug.replace("/","").replace("..","")
    filepath = PROJECTS_DIR / (safe + ".md")
    if not filepath.exists():
        return jsonify({"error": "Not found"}), 404
    data  = request.json or {}
    text  = filepath.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "Invalid format"}), 400
    meta = {}
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()
    for field in ["label", "status", "abstract"]:
        if field in data:
            meta[field] = _clean_fm_value(data[field])   # v1.8.34 audit
    new_slug = normalise_slug_project(data.get("slug", "").strip()) if data.get("slug") else ""
    if new_slug and new_slug != safe:
        _n = _project_items_count(safe)
        if _n:
            return jsonify({"error": f"Can't rename yet: {_n} item{'s' if _n != 1 else ''} point at '{safe}' "
                                     "(writing, notes, sessions, references, weights). Renaming would orphan them; "
                                     "a rename that moves everything with it is planned.", "items": _n}), 409
        meta["slug"] = new_slug
        new_filepath = PROJECTS_DIR / (new_slug + ".md")
        if new_filepath.exists():
            # v1.8.22 security audit: a rename onto an existing slug used to
            # overwrite that file silently, then delete the original.
            return jsonify({"error": f"Slug '{new_slug}' is already in use"}), 409
    else:
        new_filepath = filepath
    meta["updated_at"] = datetime.now(timezone.utc).isoformat()
    body = parts[2]
    if "framing" in data and data["framing"]:
        body = _set_section(body, "Framing", str(data["framing"]))
    if "researcher_context" in data:   # v1.8.39; empty clears it
        ctx = _esc_heads(str(data["researcher_context"] or "")[:_CONTEXT_MAX])
        if ctx or _section_span(body, "Researcher Context"):
            body = _set_section(body, "Researcher Context", ctx or "<!-- Who you are in this project; sent with every prompt under it -->")
    # Save Research Onion data
    if "research_onion" in data:
        onion_block = "```json\n" + json.dumps(data["research_onion"], indent=2) + "\n```"
        body = _set_section(body, "Research Onion", onion_block)
    fm_lines = "\n".join(f"{k}: {v}" for k, v in meta.items() if v)
    new_filepath.write_text(f"---\n{fm_lines}\n---\n{_body_start(body)}", encoding="utf-8")
    if new_filepath != filepath:
        filepath.unlink()
    return jsonify({"status": "updated", "slug": new_slug or safe})


@app.route("/api/projects", methods=["POST"])
def create_project():
    """Create a project file. The slug is chosen here and should stay (see
    update_project). Refuses an existing slug rather than overwriting it."""
    data = request.json or {}
    label = _clean_fm_value(data.get("label", ""))
    raw_slug = data.get("slug", "").strip() or "_".join(label.lower().split()[:4])
    slug = normalise_slug_project(raw_slug)
    if not slug:
        return jsonify({"error": "Project slug required"}), 400
    filename = slug + ".md"
    filepath = PROJECTS_DIR / filename
    if filepath.exists():   # v1.8.34 audit: used to overwrite the existing project
        _arch = _is_archived(_front(filepath))
        return jsonify({"error": f"A project with the slug '{slug}' already exists" + (" and is archived. Reactivate it instead, or pick another slug" if _arch else "")}), 409
    framing  = data.get("framing", "")
    abstract = _clean_fm_value(data.get("abstract", ""))
    canonical = f"""---
label: {label or slug}
slug: {slug}
status: active
abstract: {abstract}
created_at: {datetime.now(timezone.utc).isoformat()}
updated_at: {datetime.now(timezone.utc).isoformat()}
---

## Framing
{framing or "<!-- Research question or framing for this project -->"}

## Research Onion

## Sessions

## Syntheses

"""
    filepath.write_text(canonical, encoding="utf-8")
    return jsonify({"status": "created", "filename": filename, "slug": slug, "label": label or slug})


@app.route("/api/projects/<project_name>", methods=["GET"])
def get_project(project_name):
    filepath = PROJECTS_DIR / (project_name.replace("/","").replace("..","") + ".md")
    if not filepath.exists():
        return jsonify({"error": "Not found"}), 404
    # v1.8.33: exact slug, as the project list counts ("phd" no longer matches "my_project")
    refs = [r for r in read_all_references()
            if any(project_name == line.split("|")[0].strip()
                   for line in (r.get("conn_list") or []))]
    return jsonify({"ref_count": len(refs), "refs": [r.get("title","") for r in refs]})


# ─── Writing ──────────────────────────────────────────────────────────────────

@app.route("/api/writing", methods=["GET"])
def get_writing():
    items = []
    for filepath in sorted(WRITING_DIR.glob("*.md")):
        try:
            text = filepath.read_text(encoding="utf-8")
            if text.startswith("---"):
                parts = text.split("---", 2)
                if len(parts) >= 3:
                    meta = {}
                    for line in parts[1].strip().splitlines():
                        if ": " in line:
                            k, v = line.split(": ", 1)
                            meta[k.strip()] = v.strip()
                    meta["_filename"] = filepath.name
                    if not meta.get("slug"):
                        meta["slug"] = filepath.stem
                    if not meta.get("title"):
                        meta["title"] = meta["slug"]
                    meta["archived"] = _is_archived(meta)   # v1.8.45
                    items.append(meta)
        except Exception:
            pass
    titles = {w["slug"]: w["title"] for w in items}
    for w in items:   # which pieces were started from which; read, not stored twice
        if w.get("reuse_of"):
            w["reuse_title"] = titles.get(w["reuse_of"], "")
        used = [{"slug": x["slug"], "title": x["title"], "target": x.get("target", "")} for x in items if x.get("reuse_of") == w["slug"] and x is not w]
        if used:
            w["reused_in"] = used
    return jsonify(items)


@app.route("/api/writing/<writing_slug>", methods=["PUT"])
def update_writing(writing_slug):
    safe = writing_slug.replace("/","").replace("..","")
    filepath = WRITING_DIR / (safe + ".md")
    if not filepath.exists():
        return jsonify({"error": "Not found"}), 404
    data  = request.json or {}
    text  = filepath.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "Invalid format"}), 400
    meta = {}
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()
    for field in ["title", "type", "project", "status", "abstract", "target"]:
        if field == "status" and str(data.get("status")) == "archived":
            # v1.8.45: archived is no longer a status, so the real one survives it
            meta.setdefault("archived_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
            continue
        if field in data:
            meta[field] = _clean_fm_value(data[field])   # v1.8.34 audit: no frontmatter forging
    # v1.8.34: notes this piece grew from (the raw mess), by file name
    if "notes" in data:
        raw = data["notes"] if isinstance(data["notes"], list) else str(data["notes"] or "").split(";")
        keep = []
        for nf in raw:
            nf = str(nf).strip()
            if re.fullmatch(r"[\w.\-]+\.md", nf) and (NOTES_DIR / nf).exists() and nf not in keep:
                keep.append(nf)
        meta["notes"] = "; ".join(keep)
    new_slug = normalise_slug_writing(data.get("slug", "").strip()) if data.get("slug") else ""
    if new_slug and new_slug != safe:
        meta["slug"] = new_slug
        new_filepath = WRITING_DIR / (new_slug + ".md")
        if new_filepath.exists():
            # v1.8.22 security audit: a rename onto an existing slug used to
            # overwrite that file silently, then delete the original.
            return jsonify({"error": f"Slug '{new_slug}' is already in use"}), 409
    else:
        new_filepath = filepath
    meta["updated_at"] = datetime.now(timezone.utc).isoformat()
    if new_slug and new_slug != safe and not meta.get("text_dir") and (WRITING_TEXT_DIR / safe).is_dir():
        meta["text_dir"] = safe   # imported text stays with the piece after a rename
    fm_lines = "\n".join(f"{k}: {v}" for k, v in meta.items() if v)
    new_filepath.write_text(f"---\n{fm_lines}\n---\n{_body_start(parts[2])}", encoding="utf-8")
    if new_filepath != filepath:
        filepath.unlink()
        for fp in WRITING_DIR.glob("*.md"):   # v1.8.45: pieces started from this one follow its new name
            if _read_writing(fp.stem)[1].get("reuse_of") == safe:
                _set_front(fp, {"reuse_of": new_slug})
    return jsonify({"status": "updated", "slug": new_slug or safe})


@app.route("/api/writing", methods=["POST"])
def create_writing():
    data = request.json or {}
    title = data.get("title", "").strip()
    raw_slug = data.get("slug", "").strip() or "-".join(title.lower().split()[:4])
    slug = normalise_slug_writing(raw_slug)
    if not title:
        return jsonify({"error": "Title required"}), 400
    filename = slug + ".md"
    filepath = WRITING_DIR / filename
    if filepath.exists():   # v1.8.34 audit: used to overwrite the existing piece
        _arch = _is_archived(_front(filepath))
        return jsonify({"error": f"A writing piece with the slug '{slug}' already exists" + (" and is archived. Reactivate it instead, or pick another slug" if _arch else "")}), 409
    title = _clean_fm_value(title)   # v1.8.34 audit
    canonical = f"""---
title: {title}
slug: {slug}
type: {_clean_fm_value(data.get("type", "other"))}
project: {_clean_fm_value(data.get("project", ""))}
status: drafting
target: {_clean_fm_value(data.get("target", ""))}
abstract: {_clean_fm_value(data.get("abstract", ""))}
created_at: {datetime.now(timezone.utc).isoformat()}
updated_at: {datetime.now(timezone.utc).isoformat()}
---

## Argument

## Connected References

## Notes

"""
    filepath.write_text(canonical, encoding="utf-8")
    return jsonify({"status": "created", "filename": filename, "slug": slug})


# ─── Writing: finished text (v1.8.34) ─────────────────────────────────────────
# and "writing needs to be
# the organized ideas and notes the raw mess". A Writing piece holds the text
# of a finished piece, imported from its Zettlr .md (a copy is right: finished
# text doesn't change). Each import is kept as a version under
# canonical/writing/_text/<text_dir>/; the piece's frontmatter names the
# folder, so renaming the piece doesn't orphan its versions. Nothing is ever
# written back to the Zettlr file. seeds: writing-harvest
WRITING_TEXT_DIR = WRITING_DIR / "_text"
_WRITING_TEXT_MAX = 2_000_000
_WRITING_TEXT_EXT = (".md", ".markdown", ".txt")
_TEXT_DIR_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,80}$")


def _clean_fm_value(v) -> str:
    """One line, no frontmatter forging (a newline could add a key). Three
    dashes would end the front matter early, so they become a dash (v1.8.45)."""
    return re.sub(r"-{3,}", "\u2014", re.sub(r"[\r\n]+", " ", str(v if v is not None else ""))).strip()


def _body_start(body: str) -> str:
    """The body as it follows the closing ---. It is read with that line's
    newline in front; writing it back as is added a blank line at every save."""
    return re.sub(r"^\r?\n", "", body, count=1)


def _read_writing(slug: str):
    """(path, meta, body) for a Writing piece by slug, or (None, {}, "")."""
    safe = re.sub(r"[^A-Za-z0-9_\-]", "", slug or "")
    fp = WRITING_DIR / (safe + ".md")
    if not safe or not fp.exists():
        return None, {}, ""
    text = fp.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return fp, {}, text
    meta = {}
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()
    meta.setdefault("slug", fp.stem)
    return fp, meta, parts[2]


def _write_writing(fp, meta: dict, body: str):
    fm = "\n".join(f"{k}: {_clean_fm_value(v)}" for k, v in meta.items() if str(v).strip())
    fp.write_text(f"---\n{fm}\n---\n{_body_start(body)}", encoding="utf-8")


def _writing_text_folder(meta: dict, slug: str):
    """The piece's version folder, or None when its name isn't a plain slug."""
    name = (meta.get("text_dir") or slug or "").strip()
    if not _TEXT_DIR_RE.match(name):
        return None
    return WRITING_TEXT_DIR / name


def _writing_versions(meta: dict, slug: str) -> list:
    d = _writing_text_folder(meta, slug)
    if not d or not d.is_dir():
        return []
    def _order(f):
        stamp, _, n = f.name.split("__", 1)[0].partition("-")
        return (stamp, int(n) if n.isdigit() else 1, f.name)
    return sorted((f for f in d.iterdir() if f.is_file() and f.suffix == ".md"), key=_order)


def _split_yaml_front(text: str):
    """(yaml block, body) for a Markdown file that starts with --- front matter."""
    if text.startswith("---"):
        m = re.match(r"^---[ \t]*\r?\n(.*?)\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)", text, re.S)
        if m:
            return m.group(1), text[m.end():]
    return "", text


def _writing_text(meta: dict, slug: str, version: str = "") -> tuple:
    """(text, version file name) of the latest version, or the named one."""
    vs = _writing_versions(meta, slug)
    if not vs:
        return "", ""
    f = next((v for v in vs if v.name == version), None) if version else vs[-1]
    if not f:
        return "", ""
    try:
        return f.read_text(encoding="utf-8"), f.name
    except Exception:
        return "", ""


def _writing_outline(text: str) -> list:
    """ATX headings outside code fences and front matter: [{level, title}]."""
    _y, body = _split_yaml_front(text)
    out, fence = [], False
    for line in body.splitlines():
        if re.match(r"^\s*(```|~~~)", line):
            fence = not fence
            continue
        if fence:
            continue
        m = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if m:
            out.append({"level": len(m.group(1)), "title": m.group(2).strip()})
    return out


def _writing_cite_text(meta: dict, slug: str, body: str) -> str:
    """Text the reference checks read: the piece's own sections plus the
    latest imported text without its YAML front matter (emails and
    `bibliography:` lines there are not citations)."""
    t, _v = _writing_text(meta, slug)
    if t:
        t = _split_yaml_front(t)[1]
    return (body or "") + "\n" + t


@app.route("/api/writing/<writing_slug>/text", methods=["POST"])
def import_writing_text(writing_slug):
    """Import a finished piece's text (multipart `file`, or JSON {text, filename}).
    Saves a new version; earlier versions are kept. Never touches the source file."""
    fp, meta, body = _read_writing(writing_slug)
    if not fp:
        return jsonify({"error": "Writing piece not found"}), 404
    if request.files.get("file"):
        up = request.files["file"]
        src_name = up.filename or "text.md"
        raw = up.read(_WRITING_TEXT_MAX + 1)
    else:
        d = request.get_json(silent=True)
        if not isinstance(d, dict):
            return jsonify({"error": "Send a file or {text, filename}"}), 400
        src_name = str(d.get("filename") or "text.md")
        raw = str(d.get("text") or "").encode("utf-8")
    if len(raw) > _WRITING_TEXT_MAX:
        return jsonify({"error": "That file is over 2 MB; a finished piece should be well under that"}), 400
    src_name = Path(src_name).name
    if not src_name.lower().endswith(_WRITING_TEXT_EXT):
        return jsonify({"error": "Import a Markdown or text file (.md, .markdown, .txt)"}), 400
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return jsonify({"error": "The file isn't UTF-8 text"}), 400
    if not text.strip():
        return jsonify({"error": "The file is empty"}), 400
    slug = meta.get("slug") or fp.stem
    if not meta.get("text_dir"):
        meta["text_dir"] = re.sub(r"[^a-z0-9_\-]", "-", slug.lower()).strip("-")[:80] or "piece"
    folder = _writing_text_folder(meta, slug)
    if not folder:
        return jsonify({"error": "This piece's text folder name isn't valid"}), 400
    folder.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9_\-]+", "-", Path(src_name).stem).strip("-")[:60] or "text"
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")   # microseconds: names sort in import order
    vf = folder / f"{ts}__{stem}.md"
    n = 1
    while vf.exists():
        n += 1
        vf = folder / f"{ts}-{n}__{stem}.md"
    # identical to the latest version: keep one copy
    prev = _writing_versions(meta, slug)
    if prev and prev[-1].read_text(encoding="utf-8") == text:
        return jsonify({"status": "unchanged", "version": prev[-1].name,
                        "note": "Same text as the latest version; nothing new saved."})
    vf.write_text(text, encoding="utf-8")
    meta["text_source"] = src_name
    meta["text_imported"] = datetime.now(timezone.utc).isoformat()
    meta["text_versions"] = str(len(_writing_versions(meta, slug)))
    meta["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_writing(fp, meta, body)
    return jsonify({"status": "imported", "version": vf.name, "versions": int(meta["text_versions"])})


@app.route("/api/writing/<writing_slug>/text", methods=["GET"])
def get_writing_text(writing_slug):
    """The piece's text (latest or ?version=), outline, cited keys, linked
    notes and version list."""
    fp, meta, body = _read_writing(writing_slug)
    if not fp:
        return jsonify({"error": "Writing piece not found"}), 404
    slug = meta.get("slug") or fp.stem
    version = (request.args.get("version") or "").strip()
    text, vname = _writing_text(meta, slug, version)
    if version and not vname:
        return jsonify({"error": "No such version"}), 404
    refs = read_all_references()
    key_to_ref = {}
    for r in refs:
        for k in [r.get("export_key", ""), _export_cite_key(r)[0]] + _aliases(r):
            if k:
                key_to_ref.setdefault(k, r)
    cites, seen = [], set()
    for k in _CITE_AT_RE.findall(_split_yaml_front(text)[1] if text else ""):
        k = k.rstrip(".:")
        if k in seen:
            continue
        seen.add(k)
        r = key_to_ref.get(k)
        cites.append({"key": k, "filename": r.get("_filename", "") if r else "",
                      "title": r.get("title", "") if r else "", "year": r.get("year", "") if r else "",
                      "authors": r.get("authors", "") if r else ""})
    notes = []
    for nf in [x.strip() for x in (meta.get("notes") or "").split(";") if x.strip()]:
        p = NOTES_DIR / nf
        title = ""
        if re.fullmatch(r"[\w.\-]+\.md", nf) and p.exists():
            m = re.search(r"^title:\s*(.+)$", p.read_text(encoding="utf-8")[:2000], re.M)
            title = m.group(1).strip() if m else nf
        notes.append({"file": nf, "title": title, "missing": not title})
    vers = []
    for v in _writing_versions(meta, slug):
        m = re.match(r"^(\d{8}T\d{6})(?:\.\d{6})?Z(?:-\d+)?__(.+)\.md$", v.name)
        vers.append({"name": v.name, "imported": (m.group(1) + "Z") if m else "", "source": (m.group(2) if m else v.stem),
                     "bytes": v.stat().st_size})
    src = _read_writing(meta["reuse_of"])[1] if meta.get("reuse_of") else {}
    return jsonify({"slug": slug, "title": meta.get("title", slug), "project": meta.get("project", ""),
                    "target": meta.get("target", ""), "status": meta.get("status", ""), "archived": _is_archived(meta),
                    "reuse_of": meta.get("reuse_of", ""), "reuse_title": src.get("title", ""), "reuse_target": src.get("target", ""),
                    "text": text, "version": vname, "versions": vers,
                    "source": meta.get("text_source", ""), "imported": meta.get("text_imported", ""),
                    "outline": _writing_outline(text) if text else [],
                    "cites": cites, "notes": notes})


# ─── Archive, Reactivate, use for another target (v1.8.45) ───────────────────
# Archiving puts a project or a piece away: out of the pickers, nothing
# deleted and nothing disconnected. The date is its own line in the front
# matter, so a submitted piece is still a submitted one when it comes back.
# A piece sent somewhere else is a new piece that starts as a copy; what was
# sent stays as it was sent. seeds: archive
_FRONT_LOCK = threading.Lock()


def _front(fp) -> dict:
    """The front matter of a project or writing file."""
    parts = Path(fp).read_text(encoding="utf-8").split("---", 2)
    meta = {}
    for line in parts[1].strip().splitlines() if len(parts) == 3 else []:
        k, sep, v = line.partition(": ")
        if sep:
            meta[k.strip()] = v.strip()
    return meta


def _is_archived(meta: dict) -> bool:
    """Its own date, or the old "Archived" status, which was only a label."""
    return bool((meta.get("archived_at") or "").strip()) or (meta.get("status") or "").strip().lower() == "archived"


def _set_front(fp, changes: dict) -> bool:
    """Change only these front matter lines ("" removes one); every other line
    and the whole body stay byte for byte."""
    with _FRONT_LOCK:
        text = Path(fp).read_bytes().decode("utf-8")
        m = re.match(r"---[ \t]*\r?\n(.*?)(?=^---)", text, re.S | re.M)
        if not m:
            return False
        nl = "\r\n" if "\r\n" in m.group(0) else "\n"
        lines, left = [], {k: _clean_fm_value(v) for k, v in changes.items()}
        for line in m.group(1).splitlines(keepends=True):
            k = line.split(":", 1)[0].strip()
            if k in left:
                v = left.pop(k)
                if v:
                    lines.append(f"{k}: {v}{nl}")
            elif k not in changes:
                lines.append(line)
        lines += [f"{k}: {v}{nl}" for k, v in left.items() if v]
        _write_whole(fp, (text[:m.start(1)] + "".join(lines) + text[m.end():]).encode("utf-8"))
        return True


def _archive_front(meta: dict, on: bool, with_project: str = "") -> dict:
    if on:
        return {"archived_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "archived_with": with_project}
    ch = {"archived_at": "", "archived_with": ""}
    if (meta.get("status") or "").strip().lower() == "archived":
        ch["status"] = "drafting"   # the old label replaced the real status
    return ch


@app.route("/api/projects/<project_slug>/archive", methods=["POST"])
def archive_project(project_slug):
    """{archived: true, writing: [slugs]} puts a project away, with the pieces
    chosen. {archived: false} brings it back, with the pieces that went with it."""
    fp = PROJECTS_DIR / (project_slug + ".md")
    if not re.fullmatch(r"[\w\-]{1,80}", project_slug) or not fp.is_file():
        return jsonify({"error": "Project not found"}), 404
    d = request.get_json(silent=True)
    if not isinstance(d, dict) or not isinstance(d.get("archived"), bool):
        return jsonify({"error": "Send {archived: true} or {archived: false}"}), 400
    on, meta, moved, note = d["archived"], _front(fp), [], ""
    if on == _is_archived(meta):
        return jsonify({"status": "unchanged", "archived": on, "writing": []})
    if not _set_front(fp, _archive_front(meta, on)):
        return jsonify({"error": "This project file could not be read"}), 400
    pick = {str(x) for x in d["writing"]} if isinstance(d.get("writing"), list) else set()
    for wf in sorted(WRITING_DIR.glob("*.md")):
        wm = _read_writing(wf.stem)[1]
        if on and wm.get("project") == project_slug and wm.get("slug") in pick and not _is_archived(wm):
            ok = _set_front(wf, _archive_front(wm, True, project_slug))
        elif not on and wm.get("archived_with") == project_slug:
            ok = _set_front(wf, _archive_front(wm, False))
        else:
            continue
        if ok:
            moved.append({"slug": wm.get("slug"), "title": wm.get("title", wf.stem)})
    if on and (load_settings() or {}).get("default_project") == project_slug:
        update_settings({"default_project": ""})
        note = "It was your default project; there is none now. You can pick another in Settings."
    return jsonify({"status": "archived" if on else "reactivated", "archived": on, "writing": moved, "note": note})


@app.route("/api/writing/<writing_slug>/archive", methods=["POST"])
def archive_writing(writing_slug):
    """{archived: true|false} for one writing piece."""
    fp, meta, _b = _read_writing(writing_slug) if re.fullmatch(r"[\w\-]{1,120}", writing_slug) else (None, {}, "")
    if not fp:
        return jsonify({"error": "Writing piece not found"}), 404
    d = request.get_json(silent=True)
    if not isinstance(d, dict) or not isinstance(d.get("archived"), bool):
        return jsonify({"error": "Send {archived: true} or {archived: false}"}), 400
    on = d["archived"]
    if on == _is_archived(meta):
        return jsonify({"status": "unchanged", "archived": on})
    if not _set_front(fp, _archive_front(meta, on)):
        return jsonify({"error": "This file could not be read"}), 400
    ch = _read_writing(writing_slug)[1]
    return jsonify({"status": "archived" if on else "reactivated", "archived": on, "piece_status": ch.get("status", "")})


@app.route("/api/writing/<writing_slug>/reuse", methods=["POST"])
def reuse_writing(writing_slug):
    """A new piece for another target, started from this one: its sections,
    linked notes and latest text. This piece is not changed."""
    fp, meta, body = _read_writing(writing_slug) if re.fullmatch(r"[\w\-]{1,120}", writing_slug) else (None, {}, "")
    if not fp:
        return jsonify({"error": "Writing piece not found"}), 404
    d = request.get_json(silent=True)
    d = d if isinstance(d, dict) else {}
    title, target = _clean_fm_value(d.get("title"))[:300], _clean_fm_value(d.get("target"))[:200]
    if not title:
        return jsonify({"error": "The new piece needs a title"}), 400
    project = _clean_fm_value(d.get("project", meta.get("project", "")))
    if project and (not re.fullmatch(r"[\w\-]{1,80}", project) or not (PROJECTS_DIR / (project + ".md")).is_file()):
        return jsonify({"error": f"No project has the slug '{project}'"}), 400
    slug = normalise_slug_writing(str(d.get("slug") or "").strip())
    if not slug:   # the first one's name, with the target
        words = re.findall(r"[a-z0-9]+", (target or title).lower())
        slug = normalise_slug_writing("-".join([re.sub(r"[^a-z0-9\-]+", "-", (meta.get("slug") or fp.stem).lower()).strip("-")[:40]] + words[:4]))
        base, n = slug, 2
        while (WRITING_DIR / (slug + ".md")).exists() or (WRITING_TEXT_DIR / slug).exists():
            slug, n = f"{base}-{n}", n + 1
    if not slug or not _TEXT_DIR_RE.match(slug):
        return jsonify({"error": "That slug can't be used; try letters, numbers and dashes"}), 400
    dest = WRITING_DIR / (slug + ".md")
    if dest.exists() or (WRITING_TEXT_DIR / slug).exists():
        return jsonify({"error": f"The slug '{slug}' is already in use"}), 409
    now = datetime.now(timezone.utc)
    new = {"title": title, "slug": slug, "type": meta.get("type", "other"), "project": project, "status": "drafting", "target": target,
           "abstract": meta.get("abstract", ""), "notes": meta.get("notes", ""), "reuse_of": meta.get("slug") or fp.stem,
           "created_at": now.isoformat(), "updated_at": now.isoformat()}
    text, vname = _writing_text(meta, meta.get("slug") or fp.stem)
    if vname:
        folder = WRITING_TEXT_DIR / slug
        folder.mkdir(parents=True)
        stem = vname.split("__", 1)[-1]
        _write_whole(folder / f"{now.strftime('%Y%m%dT%H%M%S.%fZ')}__{stem}", text.encode("utf-8"))
        new.update(text_dir=slug, text_source=meta.get("text_source", "") or stem, text_imported=now.isoformat(), text_versions="1")
    _write_writing(dest, new, body)
    return jsonify({"status": "created", "slug": slug, "title": title, "text": bool(vname), "source_status": meta.get("status", "")})


def _para_diff(a: str, b: str) -> list:
    """What changed between two texts, by paragraph, and by word inside a
    paragraph that was reworked."""
    import difflib
    split = lambda t: [p.strip() for p in re.split(r"\r?\n[ \t]*\r?\n", _split_yaml_front(t)[1]) if p.strip()]
    pa, pb, out = split(a), split(b), []

    def words(x, y):
        wa, wb = re.findall(r"\s+|[^\s]+", x), re.findall(r"\s+|[^\s]+", y)
        if len(wa) > 3000 or len(wb) > 3000:
            return None
        sm = difflib.SequenceMatcher(None, wa, wb, autojunk=False)
        if sm.quick_ratio() < 0.4 or sm.ratio() < 0.4:
            return None
        parts = []
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal":
                parts.append(["", "".join(wa[i1:i2])])
            else:
                if i2 > i1:
                    parts.append(["-", "".join(wa[i1:i2])])
                if j2 > j1:
                    parts.append(["+", "".join(wb[j1:j2])])
        return parts

    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, pa, pb, autojunk=False).get_opcodes():
        if op == "equal":
            out.append({"t": "same", "n": i2 - i1})
            continue
        old, j = pa[i1:i2], j1
        for x in old:
            w = None
            for k in range(j, min(j2, j + 4)):   # the paragraph it became, if one is near
                w = words(x, pb[k])
                if w:
                    out += [{"t": "add", "text": p} for p in pb[j:k]]
                    out.append({"t": "changed", "parts": w})
                    j = k + 1
                    break
            if not w:
                out.append({"t": "cut", "text": x})
        out += [{"t": "add", "text": p} for p in pb[j:j2]]
    return out


@app.route("/api/writing/<writing_slug>/changes", methods=["GET"])
def writing_changes(writing_slug):
    """?from=&to= two of this piece's versions; by default the latest against
    the one before it, or against the copy it was started from. Reads only."""
    fp, meta, _b = _read_writing(writing_slug) if re.fullmatch(r"[\w\-]{1,120}", writing_slug) else (None, {}, "")
    if not fp:
        return jsonify({"error": "Writing piece not found"}), 404
    slug = meta.get("slug") or fp.stem
    vs = [v.name for v in _writing_versions(meta, slug)]
    if len(vs) < 2:
        return jsonify({"error": "There is one version so far. Import the reworked text to see what changed."}), 400
    a = request.args.get("from") or (vs[0] if meta.get("reuse_of") else vs[-2])
    b = request.args.get("to") or vs[-1]
    if a not in vs or b not in vs:
        return jsonify({"error": "No such version"}), 404
    ta, tb = _writing_text(meta, slug, a)[0], _writing_text(meta, slug, b)[0]
    if max(len(ta), len(tb)) > 400_000:
        return jsonify({"error": "These are too long to compare here"}), 400
    keys = lambda t: list(dict.fromkeys(k.rstrip(".:") for k in _CITE_AT_RE.findall(_split_yaml_front(t)[1])))
    ka, kb = keys(ta), keys(tb)
    count = lambda t: len(re.findall(r"\S+", _split_yaml_front(t)[1]))
    return jsonify({"from": a, "to": b, "words": [count(ta), count(tb)], "rows": _para_diff(ta, tb),
                    "cites_added": [k for k in kb if k not in ka], "cites_dropped": [k for k in ka if k not in kb]})


# ─── Project page (v1.8.34) ──────────────────────────────────────────────────
@app.route("/api/projects/<project_slug>/contents", methods=["GET"])
def project_contents(project_slug):
    """Everything that belongs to a project, for its page: writing pieces and
    notes with this project, references connected to it or cited in its
    writing, and sessions fired in it."""
    slug = (project_slug or "").strip()
    if not re.fullmatch(r"[\w\-]{1,80}", slug):
        return jsonify({"error": "Invalid project"}), 400
    if not (PROJECTS_DIR / (slug + ".md")).exists():
        return jsonify({"error": "Project not found"}), 404
    writing = []
    for fp in sorted(WRITING_DIR.glob("*.md")):
        _fp, meta, _b = _read_writing(fp.stem)
        if meta.get("project", "") == slug:
            writing.append({"slug": meta.get("slug", fp.stem), "title": meta.get("title", fp.stem),
                            "status": meta.get("status", ""), "type": meta.get("type", ""),
                            "archived": _is_archived(meta), "archived_with": meta.get("archived_with", ""), "target": meta.get("target", ""),
                            "text_imported": meta.get("text_imported", ""),
                            "text_versions": meta.get("text_versions", "")})
    notes = []
    for fp in sorted(NOTES_DIR.glob("*.md"), reverse=True):
        try:
            head = fp.read_text(encoding="utf-8")[:3000]
        except Exception:
            continue
        pm = re.search(r"^project:\s*(.*)$", head, re.M)
        if pm and pm.group(1).strip() == slug:
            tm = re.search(r"^title:\s*(.+)$", head, re.M)
            cm = re.search(r"^created_at:\s*(.+)$", head, re.M)
            notes.append({"file": fp.name, "title": tm.group(1).strip() if tm else fp.stem,
                          "created": cm.group(1).strip() if cm else ""})
    refs = read_all_references()
    cited = _cited_in_writing(slug, refs)
    out_refs = []
    for r in refs:
        fn = r.get("_filename", "")
        conn = any(slug == line.split("|")[0].strip() for line in (r.get("conn_list") or []))
        how = "both" if conn and fn in cited else ("connected" if conn else ("cited" if fn in cited else ""))
        if how:
            out_refs.append({"file": fn, "title": r.get("title", ""), "year": r.get("year", ""),
                             "authors": r.get("authors", ""), "how": how, "cited_in": cited.get(fn, []),
                             "key": _export_cite_key(r)[0]})
    out_refs.sort(key=lambda x: (x["how"] == "connected", (x["authors"] or "").lower()))
    sessions = []
    if SESSIONS_DIR.exists():
        for f in sorted(SESSIONS_DIR.glob("*.md"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                head = f.read_text(encoding="utf-8")[:4000]
            except Exception:
                continue
            fm = {}
            if head.startswith("---"):
                end = head.find("---", 3)
                for line in head[3:end if end > 0 else 0].splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        fm[k.strip()] = v.strip()
            if fm.get("project", "") != slug or fm.get("source_type") == "capture":
                continue
            sessions.append({"file": f.name, "title": fm.get("title") or fm.get("prompt", "")[:60] or f.stem,
                             "created": fm.get("created_at", ""), "hidden": fm.get("hidden", "") == "true"})
    return jsonify({"slug": slug, "writing": writing, "notes": notes, "refs": out_refs, "sessions": sessions})


# ─── Export for Zotero (v1.8.34) ─────────────────────────────────────────────
# collaborators may use Zotero; Marginalia stays the source of
# truth and files move by hand. A project's or a piece's references as BibTeX
# with the researcher's keys (Zotero maps BibTeX keys to its Citation Key field; it does
# not import CSL JSON citation-key).
def _scope_ref_files(scope: str, refs: list):
    """Filenames in an export scope ("project:<slug>" or "writing:<slug>"),
    None for the whole library, or a string error."""
    scope = (scope or "").strip()
    if not scope:
        return None
    kind, _, slug = scope.partition(":")
    if kind not in ("project", "writing") or not re.fullmatch(r"[\w\-]{1,80}", slug):
        return "Invalid scope"
    by_key = {}
    for r in refs:
        for k in [r.get("export_key", ""), _export_cite_key(r)[0]] + _aliases(r):
            if k:
                by_key.setdefault(k, r)
    files = set()
    if kind == "project":
        if not (PROJECTS_DIR / (slug + ".md")).exists():
            return "Project not found"
        for r in refs:
            if any(slug == line.split("|")[0].strip() for line in (r.get("conn_list") or [])):
                files.add(r.get("_filename", ""))
        files |= set(_cited_in_writing(slug, refs).keys())
    else:
        fp, meta, body = _read_writing(slug)
        if not fp:
            return "Writing piece not found"
        for k in _CITE_AT_RE.findall(_writing_cite_text(meta, meta.get("slug", slug), body)):
            r = by_key.get(k.rstrip(".:"))
            if r:
                files.add(r.get("_filename", ""))
    # the source actually read, behind any "as cited in" reference
    for r in refs:
        if r.get("_filename", "") in files and _is_secondary(r):
            via = by_key.get((r.get("cited_via") or "").strip().lstrip("@"))
            if via:
                files.add(via.get("_filename", ""))
    return files


@app.route("/api/export/zotero", methods=["POST"])
def export_zotero_save():
    """Write a scope's BibTeX next to the Zettlr library file (the Support
    folder): <slug>.bib. Same folder rules as the CSL file."""
    d = request.get_json(silent=True)
    scope = str(d.get("scope") or "") if isinstance(d, dict) else ""
    kind, _, slug = scope.partition(":")
    if kind not in ("project", "writing") or not re.fullmatch(r"[\w\-]{1,80}", slug):
        return jsonify({"error": "Invalid scope"}), 400
    st = load_settings() or {}
    dest_json, err = _csl_sync_target(st.get("csl_sync_path") or "")
    if not dest_json:
        return jsonify({"error": "Set the Zettlr file in Settings first; the .bib goes in the same folder"}), 400
    if not dest_json.parent.is_dir():
        return jsonify({"error": f"The Support folder isn't there: {dest_json.parent}"}), 400
    with app.test_request_context(f"/api/export/bibtex?scope={scope}"):
        resp = export_bibtex()
    if isinstance(resp, tuple):
        return resp
    data = resp.get_data()
    dest = dest_json.parent / f"{slug}.bib"
    if dest.exists() and (dest.is_symlink() or not dest.is_file()):
        return jsonify({"error": "That path is not a plain file"}), 400
    if dest.exists() and not dest.read_text(encoding="utf-8", errors="replace").lstrip().startswith("@comment{Marginalia export for Zotero"):
        return jsonify({"error": f"{dest.name} already exists there and wasn't written by Marginalia; not replaced"}), 400
    tmp = dest.parent / (".marginalia-bib-" + uuid.uuid4().hex[:8] + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, dest)
    return jsonify({"ok": True, "path": str(dest), "entries": data.decode("utf-8", "replace").count("\n@")})


@app.route("/api/projects/<project_name>/synthesis", methods=["POST"])
def save_project_synthesis(project_name):
    safe = project_name.replace("/","").replace("..","")
    filepath = PROJECTS_DIR / (safe + ".md")
    if not filepath.exists():
        return jsonify({"error": "Project not found"}), 404
    synthesis = (request.json or {}).get("synthesis", "")
    if not synthesis:
        return jsonify({"error": "No synthesis provided"}), 400
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    entry = f"\n### Library synthesis — {timestamp}\n\n{synthesis}\n"
    text  = filepath.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) >= 3:
        body = parts[2]
        if "## Syntheses" in body:
            body = body.replace("## Syntheses", "## Syntheses" + entry, 1)
        else:
            body = body.rstrip() + "\n\n## Syntheses" + entry
        meta_block = parts[1]
        import re
        meta_block = re.sub(r'updated_at:.*', f'updated_at: {datetime.now(timezone.utc).isoformat()}', meta_block)
        filepath.write_text(f"---{meta_block}---\n{body}", encoding="utf-8")
    return jsonify({"status": "saved"})


@app.route("/api/refs-chunk/concept-search", methods=["POST"])
def refs_chunk_concept_search():
    # Runs a lightweight local model pass to generate refined search terms
    # from a concept and its sentence context, then fires OpenAlex.
    # Fast and light -- single short prompt, not a council fire.
    data    = request.json or {}
    concept = data.get("concept", "").strip()
    context = data.get("context", "").strip()
    if not concept:
        return jsonify({"error": "concept required"}), 400

    # Generate refined search terms via local model
    search_terms = concept  # fallback
    try:
        prompt = f"""Given this concept and its context from a research session, suggest 2-3 precise academic search terms that would find the most relevant scholarly sources. Return the search terms only, comma-separated, nothing else.

Concept: {concept}
Context: {context or "(no context available)"}

Search terms:"""
        # Use Mistral for speed — fast enough to feel near-instant
        settings  = load_settings()
        local_cfg = settings.get("models", {}).get("local", {})
        model_tag = local_cfg.get("europe", "mistral:7b")
        _, result, _, _, _ = call_model("mistral", prompt)
        if result:
            # Clean up — take first line, strip any preamble
            raw = result.strip().split("\n")[0]
            # Remove any "Search terms:" prefix the model might add
            raw = raw.replace("Search terms:", "").strip().strip('"').strip()
            if raw:
                search_terms = raw
    except Exception:
        pass  # fall through to bare concept search

    # Fire search with refined terms using existing search_candidates
    results = []
    try:
        from utils.academic_sources import search_candidates
        hits = search_candidates(search_terms)
        # Normalize to simple format for the JS
        for h in (hits or [])[:4]:
            results.append({
                "title":   h.get("title", ""),
                "authors": h.get("authors", ""),
                "year":    h.get("year", ""),
                "doi":     h.get("doi", "") or h.get("url", ""),
            })
    except Exception:
        pass

    return jsonify({"search_terms": search_terms, "results": results})


_last_export = {}
_doi_search_log = {}


@app.route("/api/export/bibtex", methods=["GET"])
def export_bibtex():
    """Live BibTeX export with three-phase pipeline: parse, validate, serialize.

    Generates fresh from canonical files on every request.
    Point Zettlr at http://<server>:5001/api/export/bibtex as the citation library.
    Per-record errors are caught and logged in a comment header rather than
    silently dropping the record or crashing the whole export.
    """
    type_map = {
        "journal article": "article", "journal": "article",
        "book": "book", "chapter": "incollection",
        "conference paper": "inproceedings", "conference": "inproceedings",
        "conference presentation": "inproceedings",
        "thesis": "phdthesis", "preprint": "misc", "essay": "misc",
        "keynote": "inproceedings", "poster": "inproceedings", "talk": "inproceedings",
        "other": "misc", "web": "online", "report": "techreport",
        "dataset": "misc",
    }

    lines, errors = [], []
    all_refs = [_tidy(r) for r in read_all_references()]   # v1.8.57
    _apa_ctx = _apa_keep_context(all_refs)   # v1.8.31: APA titles, proper nouns braced
    _incl_secondary = _export_includes_secondary()
    _live = {_export_cite_key(r)[0] for r in all_refs}
    _acct = {"exported": 0, "aliases": 0, "secondary": [], "failed": []}
    # v1.8.34: ?scope=project:<slug> | writing:<slug> — Export for Zotero.
    # Same entries and keys as the library export, without the annote field
    # (model annotations and private notes don't go to collaborators).
    _scope = (request.args.get("scope") or "").strip()
    _only = _scope_ref_files(_scope, all_refs)
    if isinstance(_only, str):
        return jsonify({"error": _only}), 400
    for ref in all_refs:
        if _only is not None and ref.get("_filename", "") not in _only:
            continue
        if _is_secondary(ref) and not _incl_secondary:
            _acct["secondary"].append(ref.get("_filename", ""))
            continue   # v1.8.23: secondary citations not exported by default
        try:
            # Phase 1–2: cite key exactly as the ref card shows it (v1.8.22)
            slug, _src = _export_cite_key(ref)
            if not slug:
                errors.append(f"Skipped record with no cite key or filename")
                _acct["failed"].append({"file": ref.get("_filename", "?"), "title": ref.get("title", ""), "error": "no cite key or file name"})
                continue
            stype = (ref.get("source_type","") or "").lower()
            genre = (ref.get("genre","") or "").strip()
            entry_type = type_map.get(stype, "misc")
            if stype == "thesis":
                # v1.8.57: the kind as APA words it; none is made up when it isn't known
                entry_type = "mastersthesis" if "master" in genre.lower() else "phdthesis" if genre else "thesis"
                genre = _apa_genre(stype, genre)
            # Phase 3: serialize
            # Institutional authors keep their single brace pair inside the
            # braced field: author = {{University of Somewhere}}.
            # BibTeX name order with a suffix is "Last, Jr., First"; stored
            # "Allen, J. L., Jr." would otherwise read as First = "Jr.".
            authors_bib = " and ".join((lambda b, sx: (b.split(",", 1)[0] + ", " + sx + "," + b.split(",", 1)[1]) if sx else b)(*_split_suffix(t))
                                       for t in _export_author_tokens(ref.get("authors","") or ""))
            # v1.8.31: an edited book names its editors, not authors; the
            # title goes out in sentence case with proper nouns braced, because
            # Pandoc lowercases every unbraced word of a BibTeX title.
            _name_field = "editor" if str(ref.get("authors_are_editors") or "").strip().lower() == "true" else "author"
            fields = [f"  {_name_field:<9} = {{{authors_bib}}}",
                      f"  title     = {{{_apa_bib_title(_decode_entities(ref.get('title','')), _apa_ctx)}}}",
                      f"  year      = {{{ref.get('year','')}}}"]
            _eds_bib = " and ".join(_export_author_tokens(ref.get("editors","") or ""))
            if _eds_bib and _name_field != "editor":
                fields.append(f"  editor    = {{{_eds_bib}}}")
            _tr_bib = " and ".join(_export_author_tokens(ref.get("translator","") or ""))   # v1.8.52
            if _tr_bib:
                fields.append(f"  translator = {{{_tr_bib}}}")
            if _norm_oclc(ref.get("oclc")):
                fields.append(f"  oclc      = {{{_norm_oclc(ref['oclc'])}}}")
            if ref.get("url_doi"):
                raw = ref["url_doi"].strip()
                doi = _norm_doi(raw)
                if doi:
                    fields.append(f"  doi       = {{{doi}}}")
                else:
                    url = _clean_url(raw)   # output only; canonical untouched
                    if url:
                        fields.append(f"  url       = {{{url}}}")
            # Reports and theses name the issuer differently in BibTeX.
            pub_field = {"techreport": "institution", "mastersthesis": "school", "phdthesis": "school", "thesis": "school"}.get(entry_type, "publisher")
            # v1.8.31: a chapter's or a paper's container is a book title
            # (booktitle), not a journal; an article number prints as
            # "Article e0123" (Pandoc's BibTeX reader drops eid).
            _cont_field = "booktitle" if entry_type in ("incollection", "inproceedings") else "journal"
            for bib_field, ref_key in [(_cont_field,"journal"),("volume","volume"),("number","issue"),("pages","pages"),(pub_field,"publisher")]:
                val = _decode_entities((ref.get(ref_key,"") or "").strip())
                if bib_field == "booktitle" and val:
                    val = _apa_bib_title(val, _apa_ctx)
                if val and bib_field == "number" and stype in ("report", "thesis"):
                    val = _report_no(val)
                if val:
                    fields.append(f"  {bib_field:<9} = {{{val}}}")
            _edn, _chn = (ref.get("edition","") or "").strip(), (ref.get("chapter_number","") or "").strip()   # v1.8.52
            if _edn and _edn != "1" and entry_type in ("book", "incollection", "techreport", "misc"):
                fields.append(f"  edition   = {{{_edn}}}")
            if _chn and entry_type == "incollection" and not (ref.get("pages","") or "").strip():
                fields.append(f"  chapter   = {{Chapter {_chn}}}")
            if (ref.get("publisher_place","") or "").strip() and entry_type != "article":
                fields.append(f"  address   = {{{ref['publisher_place'].strip()}}}")
            _an = (ref.get("article_number","") or "").strip()
            if _an and entry_type == "article" and not (ref.get("pages","") or "").strip():
                fields.append(f"  pages     = {{Article {_an}}}")
            if entry_type == "inproceedings" and not (ref.get("journal","") or "").strip():
                # A presentation: conference name, place, dates, and the
                # bracketed description APA prints after the title.
                if (ref.get("event_title","") or "").strip():
                    fields.append(f"  eventtitle = {{{{{ref['event_title'].strip()}}}}}")
                if (ref.get("event_place","") or "").strip():
                    fields.append(f"  venue     = {{{ref['event_place'].strip()}}}")
                _ed = _norm_event_date(ref.get("event_date","") or "")
                if _ed:
                    fields.append(f"  date      = {{{_ed}}}")
                _desc = genre or {"keynote": "Keynote address", "poster": "Poster presentation"}.get(stype, "Paper presentation")
                fields.append(f"  type      = {{{_desc}}}")
            _oy = (ref.get("original_year","") or "").strip()
            if re.fullmatch(r"\d{3,4}", _oy):
                fields.append(f"  origdate  = {{{_oy}}}")
            if (ref.get("accessed") or "").strip():
                fields.append(f"  urldate   = {{{ref['accessed'].strip()}}}")
            if _isbn13(ref.get("isbn") or ""):
                fields.append(f"  isbn      = {{{_isbn13(ref['isbn'])}}}")   # v1.8.33: always the 13
            if (entry_type == "techreport" and (genre or ((ref.get("issue","") or "").strip() and not _eric_only(ref)))) or (genre and stype == "thesis"):
                fields.append(f"  type      = {{{genre or 'Report'}}}")
            if re.search(r"(?:^| and )(?:[a-z][\w'\u2019]*\s+)+[A-Z]", f"{authors_bib} and {_eds_bib} and {_tr_bib}"):
                fields.append("  options   = {useprefix=true}")   # van Manen, not Manen, M. van
            _ed = _eric_only(ref)   # v1.8.47: APA 7, a work only ERIC holds
            if _ed:
                fields = [f for f in fields if not re.match(r"\s*(number|publisher|institution|school|organization)\s*=", f)]
                fields += [f"  number    = {{{_ed}}}", f"  {'institution' if entry_type == 'techreport' else 'publisher'} = {{ERIC}}"]
                if not any(re.match(r"\s*url\s*=", f) for f in fields):
                    fields.append(f"  url       = {{{_eric_page(_ed)}}}")
            via = (ref.get("cited_via","") or "").strip()
            if str(ref.get("secondary_citation","")).strip().lower() == "true" and via:
                fields.append(f"  note      = {{as cited in {via}}}")
            if ref.get("keywords"):
                fields.append(f"  keywords  = {{{ref['keywords']}}}")
            elif ref.get("tags"):
                fields.append(f"  keywords  = {{{ref['tags']}}}")
            if ref.get("annotation") and _only is None:
                fields.append(f"  annote    = {{{ref['annotation'][:500]}}}")
            lines.append(f"@{entry_type}{{{slug},\n" + ",\n".join(fields) + "\n}")
            _acct["exported"] += 1
            # v1.8.26: keys of refs merged into this one keep resolving.
            for _al in _aliases(ref):
                if _al not in _live:
                    lines.append(f"@{entry_type}{{{_al},\n" + ",\n".join(fields) + "\n}")
                    _acct["aliases"] += 1
        except Exception as e:
            errors.append(f"{ref.get('_filename','?')}: {e}")
            _acct["failed"].append({"file": ref.get("_filename", "?"), "title": ref.get("title", ""), "error": str(e)[:200]})
    if _only is None:   # a scoped export doesn't replace the library export report
        _last_export["bibtex"] = dict(_acct, total=len(all_refs), at=datetime.now(timezone.utc).isoformat())
    # Build output with error header if needed
    header = ""
    if _only is not None:
        header = ("@comment{Marginalia export for Zotero: " + _scope.replace("}", "") + ", "
                  + datetime.now(timezone.utc).strftime("%Y-%m-%d") + ", " + str(_acct["exported"])
                  + " references. Keys are Marginalia's; keep them when importing.}\n\n")
    if errors:
        header += "% Marginalia BibTeX export errors:\n"
        for err in errors:
            header += f"%   {err}\n"
        header += f"% Exported {len(lines)} of {len(all_refs) if _only is None else len(_only)} references\n\n"
    bib_content = header + "\n\n".join(lines)
    from flask import Response
    _fname = (_scope.partition(":")[2] + ".bib") if _only is not None else "marginalia.bib"
    return Response(bib_content, mimetype="application/x-bibtex",
                    headers={"Content-Disposition": ("attachment" if _only is not None else "inline") + "; filename=" + _fname})


def _apa_genre(stype: str, genre: str) -> str:
    """APA 7: [Doctoral dissertation, University], [Master's thesis, University]."""
    if stype != "thesis":
        return genre
    return "Doctoral dissertation" if re.fullmatch(r"(?:ph\.?\s?d\.?|doctoral)(?:\s+(?:thesis|dissertation))?", genre, re.I) else "Master\u2019s thesis" if re.fullmatch(r"master(?:['\u2019]?s)?(?:\s+thesis)?", genre, re.I) else genre


def _report_no(n: str) -> str:
    """"12" -> "No. 12", as APA prints a report's number."""
    return n if re.match(r"(?:no|nr|number|report|publication)\b", n, re.I) else "No. " + n


def _csl_names(raw_names: str) -> list:
    """CSL name list from a stored authors/editors string (v1.8.31: shared)."""
    author_list = []
    for raw in _export_author_tokens(raw_names or ""):
        raw = raw.strip()
        if not raw:
            continue
        _base, _sfx = _split_suffix(raw)
        if _sfx:
            _fam, _giv = _base.split(",", 1)
            author_list.append({"family": _fam.strip(), "given": _giv.strip(), "suffix": _sfx})
            continue
        if _is_institution_token(raw):
            # {University of Somewhere} → one literal name, never
            # split into family/given (Dec 3 rendering bug).
            author_list.append({"literal": _institution_name(raw)})
        elif "," not in raw and _SURNAME_INITIALS_RE.match(raw):
            _m = _SURNAME_INITIALS_RE.match(raw)
            author_list.append({"family": _m.group(1), "given": ". ".join(_m.group(2)) + "."})
        elif "," in raw:
            family, given = raw.split(",", 1)
            author_list.append({"family": family.strip(), "given": given.strip()})
        else:
            parts = raw.rsplit(" ", 1)
            if len(parts) == 2:
                author_list.append({"family": parts[1], "given": parts[0]})
            else:
                author_list.append({"literal": raw})
    return author_list


@app.route("/api/export/csl-json", methods=["GET"])
def export_csl_json():
    """Live CSL JSON export with three-phase pipeline: parse, validate, serialize.

    Generates fresh from canonical files on every request.
    Zettlr: Settings -> Export -> Citation database -> enter URL or file path.
    Point Zettlr at http://<server>:5001/api/export/csl-json
    Per-record errors are caught and the record is skipped with a _errors entry
    at the top of the JSON array so toolchains that consume the array still work.
    """
    csl_type_map = {
        "journal article":           "article-journal",
        "journal":                   "article-journal",
        "book":                      "book",
        "chapter":                   "chapter",
        "conference paper":          "paper-conference",
        "conference":                "paper-conference",
        "conference presentation":   "speech",
        "thesis":                    "thesis",
        "preprint":                  "article",
        "essay":                     "article",
        "keynote":                   "speech",
        "poster":                    "speech",
        "talk":                      "speech",
        "web":                       "webpage",
        "other":                     "document",
        "report":                    "report",
        "dataset":                   "dataset",
    }
    items, errors = [], []
    all_refs = [_tidy(r) for r in read_all_references()]   # v1.8.57
    _apa_ctx = _apa_keep_context(all_refs)   # v1.8.31: sentence-case titles for APA
    _incl_secondary = _export_includes_secondary()
    _live = {_export_cite_key(r)[0] for r in all_refs}
    _acct = {"exported": 0, "aliases": 0, "secondary": [], "failed": []}
    for ref in all_refs:
        if _is_secondary(ref) and not _incl_secondary:
            _acct["secondary"].append(ref.get("_filename", ""))
            continue   # v1.8.23: secondary citations not exported by default
        try:
            # Phase 1–2: cite key exactly as the ref card shows it (v1.8.22)
            slug, _src = _export_cite_key(ref)
            if not slug:
                errors.append(f"Skipped record with no cite key or filename")
                _acct["failed"].append({"file": ref.get("_filename", "?"), "title": ref.get("title", ""), "error": "no cite key or file name"})
                continue
            csl_type = csl_type_map.get(ref.get("source_type","").lower(), "document")

            # Phase 3: serialize
            author_list = _csl_names(ref.get("authors","") or "")

            item = {"id": slug, "type": csl_type,
                    "title": _apa_title_out(_decode_entities(ref.get("title","")), _apa_ctx) or slug}
            if author_list:
                if str(ref.get("authors_are_editors") or "").strip().lower() == "true":
                    item["editor"] = author_list      # edited book: prints "Name (Ed.)."
                else:
                    item["author"] = author_list
            _eds = _csl_names(ref.get("editors","") or "")
            if _eds and "editor" not in item:
                item["editor"] = _eds
            _trs = _csl_names(ref.get("translator","") or "")   # v1.8.52
            if _trs:
                item["translator"] = _trs
            year = ref.get("year","").strip()
            if year and year.isdigit():
                item["issued"] = {"date-parts": [[int(year)]]}
            url_doi = (ref.get("url_doi","") or "").strip()
            if url_doi:
                _doi = _norm_doi(url_doi)
                if _doi:
                    item["DOI"] = _doi
                    item["url"] = "https://doi.org/" + _doi
                else:
                    _url = _clean_url(url_doi)   # output only; canonical untouched
                    if _url:
                        item["url"] = _url
            if _isbn13(ref.get("isbn") or ""):
                item["ISBN"] = _isbn13(ref["isbn"])   # v1.8.33: always the 13
            _stype = (ref.get("source_type","") or "").lower()
            csl_field_map = {
                "journal":   "container-title",
                "publisher": "publisher",
                "volume":    "volume",
                "issue":     "issue",
                "pages":     "page",
                "publisher_place": "publisher-place",
            }
            if (ref.get("edition","") or "").strip() not in ("", "1") and _stype not in ("journal", "journal article"):
                item["edition"] = ref["edition"].strip()   # v1.8.52
            if _stype == "chapter" and (ref.get("chapter_number","") or "").strip() and not (ref.get("pages","") or "").strip():
                item["chapter-number"] = "Chapter " + ref["chapter_number"].strip()
            if _stype == "chapter":
                csl_field_map.pop("issue")   # v1.8.57: a book has no issue
            if _stype in ("report", "thesis"):
                # A report number is not an issue ("Issues UCB/EECS-…", Dec 3).
                csl_field_map["issue"] = "number"
            for internal, csl_key in csl_field_map.items():
                val = _decode_entities((ref.get(internal,"") or "").strip())
                if val:
                    item[csl_key] = val
            _gen = _apa_genre(_stype, (ref.get("genre","") or "").strip())
            if _gen or (_stype == "report" and item.get("number")):
                item["genre"] = _gen or "Report"
            if _stype in ("report", "thesis") and item.get("number"):
                item["number"] = _report_no(item["number"])
            # v1.8.31: APA 7 elements
            if _stype == "chapter" and item.get("container-title"):
                item["container-title"] = _apa_title_out(item["container-title"], _apa_ctx)
            _an = (ref.get("article_number","") or "").strip()
            if _an and csl_type == "article-journal" and not item.get("page"):
                item["number"] = _an
            _presentation = csl_type == "speech" or (csl_type == "paper-conference" and not item.get("container-title"))
            if (ref.get("event_title","") or "").strip():
                item["event-title"] = ref["event_title"].strip()
            if (ref.get("event_place","") or "").strip():
                item["event-place"] = ref["event_place"].strip()
            _ed = _norm_event_date(ref.get("event_date","") or "")
            if _ed and _presentation:
                _dp = [[int(x) for x in d.split("-")] for d in _ed.split("/")]
                item["issued"] = {"date-parts": _dp}
            if _presentation and not item.get("genre"):
                item["genre"] = {"keynote": "Keynote address", "poster": "Poster presentation"}.get(_stype, "Paper presentation")
            _oy = (ref.get("original_year","") or "").strip()
            if re.fullmatch(r"\d{3,4}", _oy):
                item["original-date"] = {"date-parts": [[int(_oy)]]}
            _acc = _norm_date(ref.get("accessed","") or "")
            if _acc:
                item["accessed"] = {"date-parts": [[int(x) for x in _acc.split("-")]]}
            _ed = _eric_only(ref)   # v1.8.47
            if _ed:
                item.update(number=_ed, publisher="ERIC")
                item.setdefault("url", _eric_page(_ed))
            _via = (ref.get("cited_via","") or "").strip()
            if str(ref.get("secondary_citation","")).strip().lower() == "true" and _via:
                item["note"] = f"as cited in {_via}"
            kw = ref.get("keywords","").strip()
            if kw:
                item["keyword"] = kw
            _abs = _abstract_parts(ref.get("abstract"))[0]   # v1.8.37: not pasted model text
            if _abs:
                item["abstract"] = _abs
            items.append(item)
            _acct["exported"] += 1
            for _al in _aliases(ref):
                if _al not in _live:
                    _copy = dict(item); _copy["id"] = _al
                    items.append(_copy)
                    _acct["aliases"] += 1
        except Exception as e:
            errors.append(f"{ref.get('_filename','?')}: {e}")
            _acct["failed"].append({"file": ref.get("_filename", "?"), "title": ref.get("title", ""), "error": str(e)[:200]})
    # v1.8.26: errors are no longer inserted into the array. An object with
    # no "id" at the top of a CSL file can stop a citation processor from
    # loading the library at all. The report route and a header carry them.
    _last_export["csl"] = dict(_acct, total=len(all_refs), at=datetime.now(timezone.utc).isoformat())
    from flask import Response
    return Response(json.dumps(items, ensure_ascii=False, indent=2),
                    mimetype="application/json",
                    headers={
                        "Content-Disposition": "inline; filename=marginalia.json",
                        "Access-Control-Allow-Origin": "*",
                        "X-Marginalia-Export": f"exported={_acct['exported']}; failed={len(_acct['failed'])}; secondary={len(_acct['secondary'])}",
                    })


# ─── CSL JSON as a local file for Zettlr (v1.8.32) ───────────────────────────
# 
# The CSL JSON export is written to settings.csl_sync_path and rewritten
# automatically (checked every minute by the backup worker) whenever the
# references change. Output only: canonical is never touched. The file is
# written atomically (temp file + rename) so Zettlr never reads half a file,
# and only when its bytes would change, so iCloud does not re-upload
# identical copies.
#
# Security (v1.8.32 audit): the path comes from settings, which any browser
# on the tailnet can POST. It must be a .json file under the home folder,
# outside hidden folders and outside Marginalia's own folders, and an
# existing file is only replaced if it already holds a JSON list (a CSL
# library), so the setting cannot be used to overwrite an unrelated file.

_CSL_SYNC = {"sig": None, "at": None, "path": "", "error": "", "items": 0, "written": False}
_CSL_SYNC_LOCK = threading.Lock()


def _csl_sync_target(raw: str):
    """(Path, "") when the configured path is allowed, else (None, reason)."""
    raw = (raw or "").strip()
    if not raw:
        return None, "No sync file set. Set one in Settings."
    p = Path(raw).expanduser()
    if not p.is_absolute():
        return None, "Use a full path (starting with / or ~)."
    if p.suffix.lower() != ".json":
        return None, "The sync file must end in .json."
    try:
        home = Path.home().resolve()
        rp = p.parent.resolve() / p.name
        rel = rp.relative_to(home)
    except Exception:
        return None, "The sync file must be inside your home folder."
    # "Library/Mobile Documents" (iCloud Drive) is allowed; hidden folders are not.
    if any(part.startswith(".") for part in rel.parts):
        return None, "The sync file cannot be in a hidden folder."
    for own in (APP_ROOT, CANONICAL_DIR):
        try:
            rp.relative_to(Path(own).resolve())
            return None, "The sync file cannot be inside Marginalia's own folders."
        except Exception:
            pass
    if rp.exists():
        if not rp.is_file() or rp.is_symlink():
            return None, "That path is not a plain file."
        try:
            if rp.stat().st_size > 0 and not isinstance(json.loads(rp.read_text(encoding="utf-8")), list):
                return None, "A different file already exists there. Marginalia only replaces its own CSL JSON."
        except OSError:
            # v1.8.39: offloaded by iCloud, so it can't be read. Fine when it is
            # the file already in use; a new path has to be readable first.
            if raw != str((load_settings() or {}).get("csl_sync_path") or "").strip():
                return None, "A file already exists there and can't be opened (iCloud may have offloaded it). Open it once in Finder, then try again."
        except Exception:
            return None, "A different file already exists there. Marginalia only replaces its own CSL JSON."
    return rp, ""


def _csl_refs_signature(dest) -> tuple:
    """Changes when anything that shapes the export changes."""
    newest, count = 0, 0
    try:
        for f in REFERENCES_DIR.glob("*.md"):
            count += 1
            m = f.stat().st_mtime_ns
            if m > newest:
                newest = m
    except Exception:
        pass
    try:
        st = SETTINGS_PATH.stat().st_mtime_ns if SETTINGS_PATH.exists() else 0
    except Exception:
        st = 0
    return (count, newest, st, str(dest), dest.exists() if dest else False)


def _csl_sync_write(force: bool = False) -> dict:
    """Write the CSL JSON file if the library changed (or force). Never raises."""
    with _CSL_SYNC_LOCK:
        return _csl_sync_write_locked(force)


def _csl_sync_write_locked(force: bool) -> dict:
    import hashlib
    st = load_settings() or {}
    dest, err = _csl_sync_target(st.get("csl_sync_path") or "")
    if not dest:
        _CSL_SYNC.update({"error": err if (st.get("csl_sync_path") or "").strip() else "", "path": ""})
        return {"ok": False, "error": err}
    sig = _csl_refs_signature(dest)
    if not force and sig == _CSL_SYNC["sig"]:
        return {"ok": True, "skipped": True, "path": str(dest)}
    try:
        with app.test_request_context():
            data = export_csl_json().get_data()
        new_hash = hashlib.sha256(data).hexdigest()
        try:
            old_hash = hashlib.sha256(dest.read_bytes()).hexdigest() if dest.exists() else ""
        except OSError:
            old_hash = ""   # offloaded by iCloud: write it again
        written = False
        if new_hash != old_hash:
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.parent / (".marginalia-csl-" + uuid.uuid4().hex[:8] + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, dest)
            written = True
            _CSL_SYNC["at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        elif not _CSL_SYNC["at"]:
            _CSL_SYNC["at"] = datetime.fromtimestamp(dest.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        _CSL_SYNC.update({"sig": _csl_refs_signature(dest), "path": str(dest), "error": "",
                          "items": len(json.loads(data)), "written": written})
        return {"ok": True, "path": str(dest), "synced_at": _CSL_SYNC["at"], "written": written,
                "items": _CSL_SYNC["items"]}
    except Exception as e:
        _CSL_SYNC["error"] = str(e)[:200]
        return {"ok": False, "error": str(e)[:200]}


@app.route("/api/export/csl-json/sync", methods=["POST"])
def sync_csl_json():
    """Write the CSL JSON file now (the Sync now button). Also runs on its own."""
    res = _csl_sync_write(force=True)
    if not res.get("ok"):
        return jsonify({"error": res.get("error") or "Sync failed"}), 400
    return jsonify(res)


@app.route("/api/export/csl-json/sync-status", methods=["GET"])
def csl_sync_status():
    st = load_settings() or {}
    raw = (st.get("csl_sync_path") or "").strip()
    _dest, err = _csl_sync_target(raw) if raw else (None, "")
    return jsonify({"path": raw, "valid": bool(raw) and not err, "error": err or _CSL_SYNC["error"],
                    "synced_at": _CSL_SYNC["at"], "items": _CSL_SYNC["items"]})


@app.route("/api/export/bibtex/sync", methods=["POST"])
def sync_bibtex():
    """Write BibTeX library to exports/marginalia.bib — pull with bibsync alias."""
    try:
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        dest = EXPORTS_DIR / "marginalia.bib"
        from flask import current_app
        with current_app.test_request_context():
            resp = export_bibtex()
        dest.write_bytes(resp.get_data())
        return jsonify({"ok": True, "path": str(dest)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/export/incomplete-check", methods=["GET"])
def export_incomplete_check():
    """Pre-export check: which refs will export badly, and why.

    v1.8.21 rewrite. 1.8.20 reported "no DOI or failed CrossRef enrichment"
    but counted ANY audit critical/warning, computed a no-DOI count it never
    used, and listed three truncated titles with no way to open them.

    Returns counts by reason and the full list of flagged refs as
    {filename, title, reasons}. Reasons: "no identifier", "citation fields blank",
    "other" (any other critical/warning audit issue). "No keywords" is not
    counted here: keywords do not affect export.
    """
    refs = read_all_references()
    counts = {"no_doi": 0, "enrichment_failed": 0, "other": 0}
    flagged = []
    _incl_secondary = _export_includes_secondary()
    secondary_excluded = 0
    for ref in refs:
        if _is_secondary(ref) and not _incl_secondary:
            secondary_excluded += 1
            continue
        try:
            issues = json.loads(ref.get("audit_issues") or "[]")
        except Exception:
            issues = []
        reasons = []
        for i in issues:
            if i.get("severity") not in ("critical", "warning"):
                continue
            r = i.get("reason", "")
            if r == "no keywords" or "possible duplicate" in r:
                continue
            if r.startswith("no identifier"):
                key = "no_doi"
            elif r.startswith("citation fields blank"):
                key = "enrichment_failed"
            else:
                key = "other"
            reasons.append({"kind": key, "field": i.get("field", ""), "reason": r})
        if reasons:
            for k in {x["kind"] for x in reasons}:
                counts[k] += 1
            flagged.append({
                "filename": ref.get("_filename", ""),
                "title":    ref.get("title", ""),
                "reasons":  reasons,
            })
    return jsonify({
        "total":   len(refs),
        "flagged": len(flagged),
        "counts":  counts,
        "refs":    flagged,
        "ok":      len(flagged) == 0,
        "secondary_excluded": secondary_excluded,
        "export_secondary": _incl_secondary,
    })


@app.route("/api/keywords", methods=["GET"])
@app.route("/api/tags", methods=["GET"])
def get_all_keywords():
    keywords = set()
    for ref in read_all_references():
        for k in ref.get("keywords_list", []):
            if k:
                keywords.add(k.lower().strip())
    return jsonify(sorted(keywords))


@app.route("/api/connections", methods=["GET"])
def get_all_connections():
    conns = set()
    for ref in read_all_references():
        for line in ref.get("conn_list", []):
            name = line.split("|")[0].strip()
            if name:
                conns.add(name.lower().strip())
    return jsonify(sorted(conns))


@app.route("/api/references/library-synthesis", methods=["POST"])
def library_synthesis():
    data    = request.json or {}
    project = data.get("project", "").strip()
    writing = data.get("writing", "").strip()
    req_model = data.get("model", "").strip()

    all_refs = read_all_references()
    if not all_refs:
        return jsonify({"error": "No references found in library"}), 400

    # Filter by project or writing slug when set — match against conn_list
    if project:
        refs = [r for r in all_refs
                if any(project == line.split("|")[0].strip()
                       for line in (r.get("conn_list") or []))]
        if not refs:
            return jsonify({"error": f"No references connected to project '{project}'"}), 400
    elif writing:
        refs = [r for r in all_refs
                if any(writing == line.split("|")[0].strip()
                       for line in (r.get("conn_list") or []))]
        if not refs:
            return jsonify({"error": f"No references connected to writing piece '{writing}'"}), 400
    else:
        refs = all_refs

    # v1.8.36: what each source says, labelled by who wrote it. Until 1.8.36
    # the researcher's notes were cut at 200 characters, pasted model/web lines went as
    # his notes, and the AI annotation went as "the researcher's interpretive
    # reading". Now: his own words in full (within the budget), library
    # descriptions and imported notes labelled as such, the AI annotation
    # labelled as model text and dropped first when the budget is tight.
    library_text, trimmed = _library_text_for_synthesis(refs)
    settings  = load_settings()
    local_cfg = settings.get("models", {}).get("local", {})
    _model_map = {
        "deepseek": local_cfg.get("reasoning",  "deepseek-r1:8b"),
        "qwen":     local_cfg.get("asia",       "qwen2.5:14b"),
        "mistral":  local_cfg.get("europe",     "mistral:7b"),
        "cohere":   local_cfg.get("canadian",   "command-r7b:latest"),
        "gemma":    local_cfg.get("multimodal", "gemma4:latest"),
        "llama":    local_cfg.get("general",    "llama3.1:8b"),
    }
    model_str = _model_map.get(req_model, local_cfg.get("reasoning", "deepseek-r1:8b"))

    # Load project framing if scoped — inject so the model knows the research lens
    framing = ""
    if project:
        proj_file = PROJECTS_DIR / (project + ".md")
        if proj_file.exists():
            try:
                pt  = proj_file.read_text(encoding="utf-8")
                pp  = pt.split("---", 2)
                if len(pp) >= 3 and _section_span(pp[2], "Framing"):
                    raw = _extract_section_text(pp[2], "Framing")
                    if raw and not raw.startswith("<!--"):
                        framing = raw
            except Exception:
                pass

    framing_block = f"\nRESEARCH FRAMING:\n{framing}\n" if framing else ""
    scope = f"project '{project}'" if project else "full library"

    lens_prompt = f"""You are a research librarian helping a PhD researcher understand their own collection.
Read the following reference library ({scope}) and produce exactly five sections using these exact headers:

## RECURRING THEMES
What topics and concepts appear most frequently? Be specific — cite author names and years.

## TENSIONS
Which sources argue against each other, or represent competing frameworks? Cite directly.

## ABSENT VOICES
What perspectives, epistemological traditions, or communities are missing from this collection? Who is not in the room?

## CONVERSATIONS
Which sources should be read together and why? Surface unexpected connections.

## RESEARCH QUESTION FIT
How well does this collection serve the research framing? Where are the strongest supports and the weakest coverage?
{framing_block}
Use only the researcher's own curated material — do not introduce outside sources.

LIBRARY:
{library_text}"""

    lens_prompt = lens_prompt.replace("Use only the researcher's own curated material", _SOURCE_LABELS_RULE + "\nUse only the researcher's own curated material", 1)
    try:
        synthesis = call_ollama(model_str, lens_prompt, num_ctx=_ctx_for(lens_prompt))
        return jsonify({"synthesis": synthesis, "ref_count": len(refs), "project": project, "trimmed": trimmed})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


_SOURCE_LABELS_RULE = ("Each source lists what is known about it, labelled by who wrote it. \"Researcher's notes\" are the "
                       "researcher's own words and count most. \"AI annotation (model text)\" was written by a model: "
                       "never treat it as the researcher's view. \"Library description\" and \"Imported note\" came "
                       "from a catalogue or an import file. \"The source's own text\" is copied from the source: rely on it over memory.")
_SYNTH_BUDGET = 40000   # characters of library text (about 11k tokens)


_CTX_MAX_CHARS = int((16384 - 3000) * 3.2)   # the longest prompt _ctx_for can hold


def _ctx_for(prompt: str) -> int:
    """Context window for a long local prompt: the prompt plus room to answer.
    Ollama's default can be as low as 4,096 tokens, and Marginalia set none
    until v1.8.36 (library synthesis, notes lens) and v1.8.37 (every other
    local call), so long prompts could be cut without warning."""
    need = int(len(prompt) / 3.2) + 3000
    for size in (8192, 12288, 16384):
        if need <= size:
            return size
    return 16384


def _library_text_for_synthesis(refs: list, budget: int = _SYNTH_BUDGET) -> tuple:
    """(text, trimmed) for library synthesis. Sources with the researcher's own notes go
    first. Fits the budget by dropping AI annotations, then shortening
    imported/library text and keywords, then notes; sources past the budget
    are left out and counted (a whole library rarely fits a local model)."""
    def _rank(r):
        return (0 if _split_notes(r.get("user_notes") or "")["own"] else 1,
                0 if (r.get("abstract") or r.get("imported_notes")) else 1)
    refs = sorted([r for r in refs if r.get("title")], key=_rank)
    def build(ann_len, other_len, own_len, kw=True):
        out = []
        for ref in refs:
            e = f"[{ref.get('authors','Unknown')} {ref.get('year','')}] {ref.get('title','')} (@{_export_cite_key(ref)[0]})"
            if ref.get("keywords") and kw:
                e += f" — keywords: {ref.get('keywords')}"
            parts = _split_notes(ref.get("user_notes") or "")
            if parts["own"] and own_len:
                e += "\nResearcher's notes: " + parts["own"][:own_len]
            if ref.get("source_passages") and own_len:   # v1.8.38
                e += "\nThe source's own text: " + " / ".join((p["where"] + ": " if p["where"] else "") + p["text"] for p in ref["source_passages"])[:own_len]
            if (ref.get("argument_connection") or "").strip() and own_len:
                e += "\nOlder note field (may be imported): " + ref["argument_connection"].strip()[:other_len]
            if parts["library"] and other_len:
                e += "\nLibrary description: " + parts["library"][:other_len]
            if (ref.get("imported_notes") or "").strip() and other_len:
                e += "\nImported note: " + re.sub(r"^\[from [^\]]*\]\s*", "", ref["imported_notes"].strip())[:other_len]
            if (ref.get("annotation") or "").strip() and ann_len:
                e += "\nAI annotation (model text): " + ref["annotation"].strip()[:ann_len]
            out.append(e)
        return out
    for i, (a, o, n, k) in enumerate(((300, 400, 1500, True), (0, 300, 1500, True), (0, 150, 1200, True), (0, 0, 800, False))):
        parts = build(a, o, n, k)
        if sum(len(x) + 2 for x in parts) <= budget:
            return "\n\n".join(parts), (f"shortened to fit ({len(parts)} sources)" if i else "")
    text, used = "", 0
    for x in parts:
        if len(text) + len(x) + 2 > budget:
            break
        text += x + "\n\n"
        used += 1
    return text.strip(), f"{used} of {len(parts)} sources fit (those with your notes first)"


@app.route("/api/intelligence/notes-lens", methods=["POST"])
def notes_lens():
    """v1.8.36 "Your notes" lens. Reads only the researcher's own words: Your Notes on references (pasted model
    and web lines left out) and his Notes files in scope. Reports where the
    notes agree, where they pull against each other, and words used two ways,
    each naming its sources. Writes nothing."""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    project = str(data.get("project") or "").strip()
    writing = str(data.get("writing") or "").strip()
    req_model = str(data.get("model") or "").strip()
    for v in (project, writing):
        if v and not re.fullmatch(r"[\w\-]{1,80}", v):
            return jsonify({"error": "Invalid scope"}), 400
    refs = read_all_references()
    if project or writing:
        files = _scope_ref_files(("project:" + project) if project else ("writing:" + writing), refs)
        if isinstance(files, str):
            return jsonify({"error": files}), 404
        scoped = [r for r in refs if r.get("_filename") in files]
    else:
        scoped = refs
    blocks = []
    for r in scoped:
        own = _split_notes(r.get("user_notes") or "")["own"].strip()
        if own:
            blocks.append(f"[@{_export_cite_key(r)[0]} — {_ref_label(r)}: {_decode_entities(r.get('title') or '')[:90]}]\n{own[:1500]}")
    ref_count = len(blocks)
    note_count = 0
    if NOTES_DIR.exists():
        _texts = {}
        for nf in NOTES_DIR.glob("*.md"):
            try:
                _texts[nf] = nf.read_text(encoding="utf-8")
            except Exception:
                pass
        # a note that has a cleaned version is read through that version
        _superseded = {m.group(1).strip() for t in _texts.values() for m in [re.search(r"^cleaned_from:\s*(.+)$", t[:3000], re.M)] if m}
        for nf in sorted(_texts, key=lambda f: f.stat().st_mtime, reverse=True):
            if nf.name in _superseded:
                continue
            txt = _texts[nf]
            head, body = (txt.split("---", 2)[1], txt.split("---", 2)[2]) if txt.startswith("---") and txt.count("---") >= 2 else ("", txt)
            pm = re.search(r"^project:\s*(.*)$", head, re.M)
            wm = re.search(r"^writing:\s*(.*)$", head, re.M)
            if project and not (pm and pm.group(1).strip() == project):
                continue
            if writing and not (wm and wm.group(1).strip() == writing):
                continue
            body = re.sub(r"(?s)\n## Cleanup record.*$", "", body)
            own = _split_notes(body)["own"].strip()
            if len(own) < 40:
                continue
            tm = re.search(r"^title:\s*(.+)$", head, re.M)
            blocks.append(f"[Note: {tm.group(1).strip() if tm else nf.stem}]\n{own[:1500]}")
            note_count += 1
            if note_count >= 40:
                break
    if len(blocks) < 2:
        return jsonify({"error": "Fewer than two of your notes in this scope (Your Notes on references, or Notes). "
                                 "The lens compares notes, so it needs at least two."}), 400
    text, budget = "", _SYNTH_BUDGET
    for b in blocks:
        if len(text) + len(b) + 2 > budget:
            break
        text += b + "\n\n"
    scope = f"project '{project}'" if project else (f"writing piece '{writing}'" if writing else "the whole library")
    prompt = f"""You are reading a PhD researcher's own working notes ({scope}). They are raw thinking in progress, not finished claims.
Do not summarise the sources, do not add outside sources, and do not grade the notes or their writing.
Produce exactly these sections, with these headers:

## WHERE YOUR NOTES AGREE
Ideas that recur across notes. Name each source by its @key and quote a few of the researcher's own words.

## WHERE THEY PULL AGAINST EACH OTHER
Places where two or more notes point in different directions (for example, one treats a condition as an obstacle and another as a requirement). Name the @keys, quote briefly, and say what the tension is. Do not resolve it.

## WORDS USED TWO WAYS
Terms the notes use with different meanings in different places. Give the word, the @keys, and the two senses.

If a section has nothing, write "Nothing clear." Keep each point to two or three sentences.

THE NOTES:
{text}"""
    settings = load_settings()
    local_cfg = settings.get("models", {}).get("local", {})
    _model_map = {
        "deepseek": local_cfg.get("reasoning",  "deepseek-r1:8b"),
        "qwen":     local_cfg.get("asia",       "qwen2.5:14b"),
        "mistral":  local_cfg.get("europe",     "mistral:7b"),
        "cohere":   local_cfg.get("canadian",   "command-r7b:latest"),
        "gemma":    local_cfg.get("multimodal", "gemma4:latest"),
        "llama":    local_cfg.get("general",    "llama3.1:8b"),
    }
    model_str = _model_map.get(req_model, local_cfg.get("reasoning", "deepseek-r1:8b"))
    try:
        out = call_ollama(model_str, prompt, num_ctx=_ctx_for(prompt))
        out = re.sub(r"<think>.*?</think>", "", out, flags=re.DOTALL).strip()
        return jsonify({"synthesis": out, "ref_count": ref_count, "note_count": note_count,
                        "used": min(len(blocks), text.count("\n\n[") + 1), "available": len(blocks)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/keywords/too-broad", methods=["GET", "POST"])
def keywords_too_broad():
    """the researcher's list of keywords too broad to tell sources apart (v1.8.36). They
    come unticked in Fix and are ignored by the library check."""
    st = load_settings() or {}
    if request.method == "POST":
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or "words" not in body:
            return jsonify({"error": "Send {words: ...}"}), 400   # never wipe the list on a bad request
        raw = body.get("words", "")
        items = raw if isinstance(raw, list) else re.split(r"[\n,;]+", str(raw))
        clean = []
        for w in items:
            w = re.sub(r"\s+", " ", str(w)).strip().lower()[:60]
            if w and re.fullmatch(r"[\wÀ-ÖØ-öø-ÿĀ-ž'’\-\. ]+", w) and w not in clean:
                clean.append(w)
        st = update_settings({"keywords_too_broad": clean[:300]})
        _KW_BREADTH["data"] = None
    words = st.get("keywords_too_broad")
    counts, n = _kw_breadth()
    common = sorted(((t, c) for t, c in counts.items() if n >= 30 and c * 3 > n), key=lambda x: -x[1])[:20]
    return jsonify({"words": words if isinstance(words, list) else _TOO_BROAD_SEED,
                    "starter": not isinstance(words, list),
                    "common": [{"keyword": t, "count": c} for t, c in common], "refs_with_keywords": n})


@app.route("/api/sessions/list", methods=["GET"])
def sessions_list():
    """
    Return session metadata for Intelligence session list and related-sessions strip.
    Optional ?project=slug filter, ?show_hidden=true to include hidden sessions.
    Optional ?limit=N to control how many sessions are returned (default 20, max 200).
    Hidden sessions (hidden: true in frontmatter) are excluded by default.
    Sessions are never deleted — hide is the only removal gesture.
    """
    project_filter = request.args.get("project", "").strip()
    show_hidden    = request.args.get("show_hidden", "false").lower() == "true"
    limit          = min(int(request.args.get("limit", 20)), 200)
    sessions = []
    if SESSIONS_DIR.exists():
        for f in sorted(SESSIONS_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            if not f.name.endswith(".md"):
                continue
            try:
                text = f.read_text(encoding="utf-8")
                fm = {}
                if text.startswith("---"):
                    end = text.find("---", 3)
                    if end > 0:
                        for line in text[3:end].splitlines():
                            if ":" in line:
                                k, v = line.split(":", 1)
                                fm[k.strip()] = v.strip()
                if fm.get("source_type") == "capture":
                    continue
                is_hidden = fm.get("hidden", "false").lower() == "true"
                if is_hidden and not show_hidden:
                    continue
                proj = fm.get("project", "")
                if project_filter and proj != project_filter:
                    continue
                sessions.append({
                    "filename": f.name,
                    "title":    fm.get("title") or fm.get("prompt", "")[:60] or f.stem,
                    "project":  proj,
                    "writing":  fm.get("writing", ""),
                    "tags":     fm.get("tags", ""),
                    "created":  fm.get("created_at", ""),
                    "hidden":   is_hidden,
                })
                if len(sessions) >= limit:
                    break
            except Exception:
                continue
    return jsonify({"sessions": sessions})


@app.route("/api/sessions/<session_filename>", methods=["PATCH"])
def patch_session(session_filename):
    """
    Retroactive tagging — update project, writing, and hidden fields on a saved session.
    The canonical session body is never touched.
    hidden: true removes the session from default Intelligence scope without deleting it.
    Sessions are never deleted — hide is the only removal gesture.
    """
    if "/" in session_filename or "\\" in session_filename or ".." in session_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (SESSIONS_DIR / session_filename).resolve()
    if not filepath.exists():
        return jsonify({"error": "Session not found"}), 404

    data = request.json or {}
    text = filepath.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return jsonify({"error": "Invalid session format"}), 400

    parts = text.split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "Invalid session format"}), 400

    meta = {}
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()

    if "project" in data:
        meta["project"] = _clean_fm_value(data["project"])   # v1.8.34 audit: one line only
    if "writing" in data:
        meta["writing"] = _clean_fm_value(data["writing"])
    if "hidden" in data:
        meta["hidden"] = "true" if data["hidden"] else "false"
    if "tags" in data:
        meta["tags"] = _clean_fm_value(data["tags"])
    if "title" in data:
        meta["title"] = _clean_fm_value(data["title"])

    fm_lines = "\n".join(f"{k}: {v}" for k, v in meta.items())
    filepath.write_text(f"---\n{fm_lines}\n---\n{_body_start(parts[2])}", encoding="utf-8")
    return jsonify({"status": "updated", "filename": session_filename})


@app.route("/api/sessions/<session_filename>/raw", methods=["GET"])
def get_session_raw(session_filename):
    """
    Returns the raw markdown content of a session file for read-only viewing.
    Used by the Intelligence session list expand panel.
    The canonical file is never modified by this route.
    """
    if "/" in session_filename or "\\" in session_filename or ".." in session_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (SESSIONS_DIR / session_filename).resolve()
    if not filepath.exists():
        return jsonify({"error": "Session not found"}), 404
    return jsonify({"content": filepath.read_text(encoding="utf-8"), "filename": session_filename})



# ─── Coming back to the prompt (v1.8.43) ──────────────────────────────────────
# The unsent prompt with everything ticked and set around it, so a reload or
# another machine picks it up; and past sessions reopened with the same parts.
# Private: canonical/profile. seeds: coming-back
_DRAFT_KEYS = {"prompt", "project", "writing", "models", "length", "disposition", "rag", "parent", "line", "lib"}
_DRAFT_LOCK = threading.Lock()


def _draft_clean(d) -> dict:
    d = {k: v for k, v in d.items() if k in _DRAFT_KEYS} if isinstance(d, dict) else {}
    return d if isinstance(d.get("prompt"), str) else {}


@app.route("/api/prompt-draft", methods=["GET", "POST"])
def prompt_draft():
    """GET: the unsent prompt, or null. POST: keep this one; an empty one with
    nothing set aside removes the file."""
    fp = PROFILE_DIR / "prompt_draft.json"
    if request.method == "GET":
        try:
            return jsonify({"draft": json.loads(fp.read_text(encoding="utf-8")) if fp.is_file() else None})
        except ValueError:
            return jsonify({"draft": None})
    if (request.content_length or 0) > 1_000_000:
        return jsonify({"error": "The prompt is too long to keep"}), 413
    data = request.get_json(silent=True)
    d = _draft_clean(data)
    if not d:
        return jsonify({"error": "Nothing to keep"}), 400
    aside = []
    for a in (data.get("aside") if isinstance(data.get("aside"), list) else [])[:5]:
        c = _draft_clean(a)
        if c and c["prompt"].strip():
            aside.append({**c, "at": str(a.get("at") or "")[:40]})
    with _DRAFT_LOCK:
        if not d["prompt"].strip() and not aside:
            fp.unlink(missing_ok=True)
            return jsonify({"status": "empty"})
        d.update(aside=aside, at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        _write_whole(fp, json.dumps(d, ensure_ascii=False).encode("utf-8"))
    return jsonify({"status": "kept", "at": d["at"]})


_SESSION_HEADS = ("Why I ran this", "Researcher context sent", "PhDuffins", "Library context supplied",
                  "Library context declined", "Responses")


def _session_part(body: str, head: str) -> str:
    """A section of a session, up to the next heading Marginalia writes: a
    prompt can have headings of its own."""
    m = re.search(r"(?m)^## " + re.escape(head) + r"[ \t]*\n", body)
    if not m:
        return ""
    end = re.search(r"(?m)^## (?:" + "|".join(map(re.escape, _SESSION_HEADS)) + r")[ \t]*$", body[m.end():])
    return body[m.end():m.end() + end.start()].strip() if end else body[m.end():].strip()


@app.route("/api/sessions/<session_filename>/reopen", methods=["GET"])
def reopen_session(session_filename):
    """What a past session was fired with, and what has changed since. Reads
    only; the page fills the prompt with it."""
    if "/" in session_filename or "\\" in session_filename or ".." in session_filename or not session_filename.endswith(".md"):
        return jsonify({"error": "Invalid filename"}), 400
    fp = SESSIONS_DIR / session_filename
    if not fp.is_file():
        return jsonify({"error": "Session not found"}), 404
    parts = fp.read_text(encoding="utf-8").split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "This session file could not be read"}), 400
    fm = {}
    for ln in parts[1].strip().splitlines():
        k, c, v = ln.partition(":")
        if c:
            fm[k.strip()] = v.strip()
    if fm.get("horse_check"):
        return jsonify({"error": "This was a horse check. Open the PhDuffin to run it again."}), 400
    body = parts[2]
    prompt = _session_part(body, "Prompt")
    if not prompt:
        return jsonify({"error": "This session has no prompt in it"}), 400
    models = re.findall(r"['\"]([^'\"]{1,80})['\"]", fm.get("models", ""))
    when = fm.get("created_at", "")
    refs = {r["_filename"]: r for r in read_all_references()}
    by_key = _key_files(list(refs.values()))
    def rows(head):
        out = []
        for ln in _session_part(body, head).splitlines():
            m = re.match(r"- @(\S+)(?: \(ticked by (you|the library check)[^)]*\))?", ln.strip())
            if not m:
                continue
            r = refs.get(by_key.get(m.group(1), ""))
            ed = re.search(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d", (r or {}).get("last_edit") or "")
            out.append({"key": m.group(1), "by": m.group(2) or "", "file": r["_filename"] if r else "", "label": _ref_label(r) if r else "",
                        "edited": bool(ed and when and ed.group(0).replace(" ", "T") > when[:16])})
        return out
    phs, all_ph = [], {d["id"]: d for d in _ph_all(True)}
    for x in filter(None, (t.strip() for t in fm.get("phduffins", "").split(";"))):
        pid, _a, v = x.partition("@")
        d = all_ph.get(pid)
        then = _ph_as_of(d, v) if d else None
        phs.append({"id": pid, "name": d["name"] if d else pid, "gone": not d or d["status"] == "retired", "then": v,
                    "then_text": then["definition"] if then else "", "found": bool(then),
                    "now": (f"v{d['version']}" if d["definition"] else "undefined") if d else "",
                    "since": bool(d and d["updated_at"][:16] > when[:16])})
    sent, now = _unesc_heads(_session_part(body, "Researcher context sent")), _researcher_context(fm.get("project", ""), fm.get("writing", ""))[0]
    return jsonify({"file": session_filename, "title": fm.get("title", ""), "at": when, "prompt": prompt, "project": fm.get("project", ""),
                    "writing": fm.get("writing", ""), "models": models, "disposition": fm.get("disposition", ""),
                    "length": int(fm["length"]) if re.fullmatch(r"-?\d{1,4}", fm.get("length", "")) else 75 if fm.get("sounding") == "true" else None,
                    "line": {"form": fm.get("line", ""), "a": fm.get("line_from", ""), "b": fm.get("line_to", ""), "verb": fm.get("line_verb", ""), "sure": fm.get("line_sure", "")},
                    "why": _session_part(body, "Why I ran this"), "refs": rows("Library context supplied"), "declined": rows("Library context declined"),
                    "phduffins": phs, "phduffins_declined": [p.strip() for p in fm.get("phduffins_declined", "").split(";") if p.strip()],
                    "context_changed": bool(sent) and re.sub(r"\s+", " ", sent) != re.sub(r"\s+", " ", now or "").strip()})


@app.route("/api/synthesise", methods=["POST"])
def synthesise():
    # General-purpose synthesis endpoint. Accepts prompt + model responses and
    # runs run_synthesis() with the requested mode. Used by Prompt Pressure Test
    # (synth_mode=prompt_pressure) which fires before or without model responses,
    # and by any other caller that needs synthesis outside the session/prompt flow.
    data      = request.json or {}
    prompt    = data.get("prompt", "").strip()
    responses = data.get("responses", {})
    synth_model = data.get("synthesis_model", "deepseek").strip()
    synth_mode  = data.get("synth_mode", "survey").strip()

    if not prompt:
        return jsonify({"error": "prompt is required"}), 400

    try:
        result = run_synthesis(prompt, responses, synthesis_model=synth_model, synth_mode=synth_mode)
        # v1.8.38: a re-synthesis can lose "the researcher connects" too
        files = [f for f in (data.get("library_refs") or []) if isinstance(f, str) and _pen_path(f)]
        flags = []
        if files and synth_mode != "prompt_pressure":
            _t, _k, meta = _grounding_block(files, False, prompt, "", _passage_choice(dict(data, library_around=[]), files)[0])
            said = dict({m: str(t) for m, t in responses.items() if t}, synthesis=result)
            flags = _ph_credit_check(said, _ph_pick(data.get("phduffins")), meta) + _link_check(said, meta)
        return jsonify({"synthesis": result, "link_flags": flags})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/sessions/synthesis", methods=["POST"])
def sessions_synthesis():
    """Intelligence → Sessions: reads up to 20 recent sessions in scope (a
    project or a writing piece) and reports recurring questions, evolution,
    loose ends, momentum and absent voices. Writes nothing."""
    data    = request.json or {}
    project = data.get("project", "").strip()
    writing = data.get("writing", "").strip()
    req_model = data.get("model", "").strip()

    session_files = sorted(SESSIONS_DIR.glob("session_*.md"), reverse=True)
    if not session_files:
        return jsonify({"error": "No sessions found"}), 400

    summaries = []
    matched   = 0
    for filepath in session_files:
        try:
            text  = filepath.read_text(encoding="utf-8")
            parts = text.split("---", 2)
            if len(parts) < 3:
                continue
            # Parse frontmatter
            meta = {}
            for line in parts[1].strip().splitlines():
                if ": " in line:
                    k, v = line.split(": ", 1)
                    meta[k.strip()] = v.strip()
            body = parts[2]

            # Filter logic: frontmatter project/writing field first, text match fallback
            if project:
                fm_project = meta.get("project", "").strip()
                if fm_project:
                    if fm_project != project:
                        continue
                else:
                    if project.lower() not in body.lower():
                        continue
            elif writing:
                fm_writing = meta.get("writing", "").strip()
                if fm_writing:
                    if fm_writing != writing:
                        continue
                else:
                    if writing.lower() not in body.lower():
                        continue

            # Extract prompt
            prompt_text = ""
            if "## Prompt" in body:
                prompt_text = body.split("## Prompt")[1].split("\n## ")[0].strip()[:300]

            # Extract synthesis if present
            synth_text = ""
            if "## Synthesis" in body:
                raw = body.split("## Synthesis")[1].split("\n## ")[0].strip()
                if raw and not raw.startswith("<!--"):
                    synth_text = raw[:300]

            # Extract notes if present
            notes_text = ""
            if "## Notes" in body:
                raw = body.split("## Notes")[1].split("\n## ")[0].strip()
                if raw and not raw.startswith("<!--"):
                    notes_text = raw[:150]

            label    = meta.get("prompt_label", "") or prompt_text[:80]
            created  = meta.get("created_at", "")[:16].replace("T", " ")
            models   = meta.get("models", "")
            entry    = f"[{created}] {label}\nModels: {models}"
            if synth_text:
                entry += f"\nSynthesis: {synth_text}"
            elif prompt_text:
                entry += f"\nPrompt: {prompt_text}"
            if notes_text:
                entry += f"\nNotes: {notes_text}"
            summaries.append(entry)
            matched += 1
            if matched >= 20:  # cap at 20 sessions to avoid context overflow
                break
        except Exception:
            continue

    if not summaries:
        return jsonify({"error": f"No sessions found{' for project ' + project if project else ''}"}), 400

    settings  = load_settings()
    local_cfg = settings.get("models", {}).get("local", {})
    _model_map = {
        "deepseek": local_cfg.get("reasoning",  "deepseek-r1:8b"),
        "qwen":     local_cfg.get("asia",       "qwen2.5:14b"),
        "mistral":  local_cfg.get("europe",     "mistral:7b"),
        "cohere":   local_cfg.get("canadian",   "command-r7b:latest"),
        "gemma":    local_cfg.get("multimodal", "gemma4:latest"),
        "llama":    local_cfg.get("general",    "llama3.1:8b"),
    }
    model_str = _model_map.get(req_model, local_cfg.get("reasoning", "deepseek-r1:8b"))

    # Load project framing if scoped
    framing = ""
    if project:
        proj_file = PROJECTS_DIR / (project + ".md")
        if proj_file.exists():
            try:
                pt  = proj_file.read_text(encoding="utf-8")
                pp  = pt.split("---", 2)
                if len(pp) >= 3 and _section_span(pp[2], "Framing"):
                    raw = _extract_section_text(pp[2], "Framing")
                    if raw and not raw.startswith("<!--"):
                        framing = raw
            except Exception:
                pass

    framing_block = f"\nRESEARCH FRAMING:\n{framing}\n" if framing else ""
    scope        = f"project '{project}'" if project else "all projects"
    session_text = "\n\n---\n\n".join(summaries)

    lens_prompt = f"""You are a research assistant helping a PhD researcher understand their own thinking over time.
Read the following research session log ({scope}) and produce exactly five sections using these exact headers:

## RECURRING QUESTIONS
What questions or problems keep coming up across sessions? Reference specific dates.

## EVOLUTION
How has the thinking shifted across sessions? What changed and when?

## UNRESOLVED
What threads were raised but never followed up? What was left hanging?

## MOMENTUM
Where is the research moving? What seems to be building toward something?

## ABSENT VOICES
What important questions haven't been asked yet? What is conspicuously absent from the inquiry?
{framing_block}
Be specific — reference session dates and prompts. This is the researcher's own work.

SESSIONS:
{session_text}"""

    try:
        synthesis = call_ollama(model_str, lens_prompt)
        return jsonify({"synthesis": synthesis, "session_count": matched, "project": project})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/sessions/predict", methods=["POST"])
def sessions_predict():
    """
    v0.9.3 — What am I missing?
    Predictive gap analysis: reads sessions and references for a project,
    surfaces argument weaknesses, unasked questions, missing perspectives.
    The instrument auditing its own gaps.
    """
    data      = request.json or {}
    project   = data.get("project", "").strip()
    req_model = data.get("model", "").strip()

    # Load sessions — same logic as sessions_synthesis
    session_files = sorted(SESSIONS_DIR.glob("session_*.md"), reverse=True)
    summaries = []
    matched   = 0
    for filepath in session_files:
        try:
            text  = filepath.read_text(encoding="utf-8")
            parts = text.split("---", 2)
            if len(parts) < 3:
                continue
            meta = {}
            for line in parts[1].strip().splitlines():
                if ": " in line:
                    k, v = line.split(": ", 1)
                    meta[k.strip()] = v.strip()
            body = parts[2]
            if project:
                fm_project = meta.get("project", "").strip()
                if fm_project:
                    if fm_project != project:
                        continue
                else:
                    if project.lower() not in body.lower():
                        continue
            prompt_text = ""
            if "## Prompt" in body:
                prompt_text = body.split("## Prompt")[1].split("\n## ")[0].strip()[:400]
            synth_text = ""
            if "## Synthesis" in body:
                raw = body.split("## Synthesis")[1].split("\n## ")[0].strip()
                if raw and not raw.startswith("<!--"):
                    synth_text = raw[:300]
            label   = meta.get("prompt_label", "") or prompt_text[:80]
            created = meta.get("created_at", "")[:16].replace("T", " ")
            entry   = f"[{created}] {label}"
            if synth_text:
                entry += f"\nSynthesis: {synth_text}"
            elif prompt_text:
                entry += f"\nPrompt: {prompt_text}"
            summaries.append(entry)
            matched += 1
            if matched >= 20:
                break
        except Exception:
            continue

    if not summaries:
        return jsonify({"error": f"No sessions found{' for project ' + project if project else ''}"}), 400

    # Also pull connected reference titles for context
    ref_context = ""
    if project:
        all_refs = read_all_references()
        connected = [r for r in all_refs
                     if any(project == line.split("|")[0].strip()
                            for line in (r.get("conn_list") or []))]
        if connected:
            ref_context = "\n\nCONNECTED REFERENCES:\n" + "\n".join(
                f"- {r.get('authors','')} ({r.get('year','')}) {r.get('title','')}"
                for r in connected[:20]
            )

    # Load project framing
    framing = ""
    if project:
        proj_file = PROJECTS_DIR / (project + ".md")
        if proj_file.exists():
            try:
                pt  = proj_file.read_text(encoding="utf-8")
                pp  = pt.split("---", 2)
                if len(pp) >= 3 and _section_span(pp[2], "Framing"):
                    raw = _extract_section_text(pp[2], "Framing")
                    if raw and not raw.startswith("<!--"):
                        framing = raw
            except Exception:
                pass

    framing_block = f"\nRESEARCH FRAMING:\n{framing}\n" if framing else ""
    scope        = f"project '{project}'" if project else "all sessions"
    session_text = "\n\n---\n\n".join(summaries)

    settings  = load_settings()
    local_cfg = settings.get("models", {}).get("local", {})
    _model_map = {
        "deepseek": local_cfg.get("reasoning",  "deepseek-r1:8b"),
        "qwen":     local_cfg.get("asia",       "qwen2.5:14b"),
        "mistral":  local_cfg.get("europe",     "mistral:7b"),
        "cohere":   local_cfg.get("canadian",   "command-r7b:latest"),
        "gemma":    local_cfg.get("multimodal", "gemma4:latest"),
        "llama":    local_cfg.get("general",    "llama3.1:8b"),
    }
    model_str = _model_map.get(req_model, local_cfg.get("reasoning", "deepseek-r1:8b"))

    lens_prompt = f"""You are a critical research supervisor reviewing a PhD researcher's work in progress.
Your job is NOT to summarise what is there — it is to find what is missing, what is weak, and what the researcher has not yet asked.
Be direct. Be specific. This is the most useful thing you can do.

Scope: {scope}
{framing_block}
Produce exactly five sections using these exact headers:

## UNASKED QUESTIONS
What important questions has this researcher not yet asked? What should they be investigating that they aren't?

## ARGUMENT WEAKNESSES
Where is the reasoning soft? What claims are made without sufficient support in the sessions?

## MISSING PERSPECTIVES
What disciplinary lenses, theoretical frameworks, or communities of practice are entirely absent from this inquiry?

## EXAMINER CHALLENGES
What would a skeptical dissertation examiner ask that this researcher has not yet addressed?

## NEXT MOVES
What are the three most important things this researcher should do next to strengthen their work?
{framing_block}
SESSIONS:
{session_text}{ref_context}"""

    try:
        synthesis = call_ollama(model_str, lens_prompt)
        return jsonify({"synthesis": synthesis, "session_count": matched, "project": project})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/sessions/stack-analysis", methods=["POST"])
def sessions_stack_analysis():
    """
    +++ Stack mode — dissects prompt stacking patterns across recent sessions.
    Shows layer count, weight distribution, context collapse risk, and what
    the researcher is actually asking stripped of context layers.
    """
    data      = request.json or {}
    project   = data.get("project", "").strip()
    writing   = data.get("writing", "").strip()
    req_model = data.get("model", "deepseek").strip()

    sessions_data = []
    if SESSIONS_DIR.exists():
        files = sorted(SESSIONS_DIR.glob("*.md"), key=lambda f: f.stat().st_mtime, reverse=True)
        for f in files[:40]:
            try:
                text  = f.read_text(encoding="utf-8")
                parts = text.split("---", 2)
                if len(parts) < 3: continue
                meta  = {}
                for line in parts[1].strip().splitlines():
                    if ": " in line:
                        k, v = line.split(": ", 1); meta[k.strip()] = v.strip()
                if project and meta.get("project", "").strip() != project: continue
                if writing and meta.get("writing", "").strip() != writing: continue
                body = parts[2]
                prompt_text = ""
                if "## Prompt" in body:
                    prompt_text = body.split("## Prompt")[1].split("\n## ")[0].strip()
                if not prompt_text: continue
                layers = [l.strip() for l in prompt_text.split("+++") if l.strip()]
                layer_tokens = [len(l.split()) for l in layers]
                total_tokens = sum(layer_tokens)
                final_pct = round(layer_tokens[-1] / total_tokens * 100) if total_tokens > 0 else 100
                sessions_data.append({
                    "title":        meta.get("title", f.stem),
                    "created":      meta.get("created_at", "")[:10],
                    "layer_count":  len(layers),
                    "layer_tokens": layer_tokens,
                    "total_tokens": total_tokens,
                    "final_pct":    final_pct,
                    "final_block":  layers[-1][:150] if layers else "",
                    "at_risk":      final_pct < 25 and len(layers) > 1,
                })
                if len(sessions_data) >= 20: break
            except Exception: continue

    if not sessions_data:
        return jsonify({"error": "No sessions with +++ stacking found"}), 400

    at_risk = [s["title"] for s in sessions_data if s["at_risk"]]
    stack_summary = []
    for s in sessions_data:
        entry = f"[{s['created']}] {s['title']}\n"
        if s["layer_count"] > 1:
            entry += f"  {s['layer_count']} layers, ~{s['total_tokens']} words total. "
            entry += f"Final question: {s['layer_tokens'][-1]}w ({s['final_pct']}% of stack)\n"
            if s["at_risk"]: entry += f"  ⚠ CONTEXT COLLAPSE RISK\n"
            entry += f"  Final: {s['final_block'][:100]}...\n"
        else:
            entry += f"  Single-layer prompt (~{s['total_tokens']} words)\n"
        stack_summary.append(entry)

    synthesis_prompt = f"""Analyse the +++ prompt stacking patterns across {len(sessions_data)} research sessions.

SESSIONS:
{"".join(stack_summary)}

{"CONTEXT COLLAPSE RISK in: " + ", ".join(at_risk) if at_risk else "No immediate context collapse risks detected."}

Analyse: (1) What is the researcher actually asking across sessions, stripped of context layers? (2) Where did context stacking help vs overwhelm? (3) What does the stacking pattern reveal about how this researcher builds inquiry? (4) What question hasn't been asked yet that the pattern suggests they're circling?

Be specific. Name the sessions. This is a structural reading."""

    try:
        _, synthesis, _, _, _ = call_model(req_model, synthesis_prompt)
        return jsonify({"synthesis": synthesis or "No synthesis generated", "session_count": len(sessions_data)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/references/<ref_filename>/annotate", methods=["POST"])
def annotate_reference(ref_filename):
    data   = request.json or {}
    models = data.get("models", ["deepseek"])

    if "/" in ref_filename or "\\" in ref_filename or ".." in ref_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (REFERENCES_DIR / ref_filename).resolve()
    if REFERENCES_DIR.resolve() not in filepath.parents:
        return jsonify({"error": "Invalid path"}), 400
    if not filepath.exists():
        return jsonify({"error": f"Reference file not found: {ref_filename}"}), 404

    text  = filepath.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "Invalid canonical file format"}), 400

    meta = {}
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()

    title   = meta.get("title", "Unknown")
    authors = meta.get("authors", "Unknown")
    year    = meta.get("year", "")
    themes  = meta.get("keywords", "") or meta.get("themes", "")

    # Gate: refuse to annotate references still at 'surfaced' status.
    # Surfaced means the researcher hasn't yet confirmed this reference is
    # real -- annotating it anyway is the highest-confabulation-risk case
    # there is, a model reasoning confidently about something nobody has
    # verified exists. Enforced server-side so every annotate path (modal
    # Generate button, card-level quick-annotate, batch annotation once
    # built) is covered by one rule rather than relying on each UI surface
    # to remember to check. See seeds.md, "A concrete confabulation, caught."
    verification_status = meta.get("verification_status", "surfaced")
    if verification_status == "surfaced":
        return jsonify({
            "error": "Reference is still 'Surfaced' -- mark it Located or "
                     "Verified before annotating, so a model isn't reasoning "
                     "about something nobody has confirmed is real. Try "
                     "'Enrich from Index' first if you want real grounding."
        }), 400

    existing_body = parts[2]
    existing_annotation = _extract_section_text(existing_body, "Annotation")

    # Annotated bibliography style: citation + 3-5 sentences covering argument,
    # methodology/approach, and significance to the researcher's work.
    # Output must be plain prose — no headers, no bullet points, no bold labels.
    # "AI draft — edit before relying on this" label is added by the frontend.
    abstract_block = ""
    raw_abstract = _abstract_parts(_extract_section_text(existing_body, "Abstract"))[0]
    if raw_abstract:
        abstract_block = f"\nAbstract: {strip_jats(raw_abstract)[:800]}"

    # v1.8.42: the researcher's topic was written into this prompt, and so into
    # public code. It now comes from the project the reference belongs to.
    ann_context = next((c for c in (_project_context(p) for p in re.split(r"[;,\s]+", str(meta.get("connections") or "").strip("\"'[]"))) if c), "") or _general_context()
    why_it_matters = "why it matters to this researcher's work, as given in RESEARCHER CONTEXT" if ann_context else "what it contributes to its field"

    annotation_prompt = f"""Write an annotated bibliography entry for the following academic source. The annotation must be 3-5 sentences of plain prose — no headers, no bullet points, no bold labels, no preamble.

The annotation should cover: (1) what the source argues or demonstrates, (2) its theoretical or methodological approach, (3) {why_it_matters}.

Source:
{authors} ({year}). {title}.
Themes: {themes}{abstract_block}

Output the annotation only. Plain prose, 3-5 sentences. No label, no preamble, no \"This source argues\" opener if it can be avoided — begin with the substance."""

    results = {}
    for model in models:
        try:
            _, result, error, _, _ = call_model(model, annotation_prompt, -1, ann_context)
            if result:
                results[model] = result.strip()
        except Exception as e:
            results[model] = f"Error: {e}"

    if not results:
        return jsonify({"error": "No models returned annotations"}), 500

    # Single model: use output directly. Two models: pick the longer/richer one
    # rather than running synthesis (which produces headers and structure inappropriate
    # for an annotation field). Synthesis-style output in the annotation field was the bug.
    if len(results) == 1:
        synthesis = list(results.values())[0]
    else:
        # Pick the result with more substantive content (longer, no error prefix)
        valid = {m: r for m, r in results.items() if not r.startswith("Error:")}
        synthesis = max(valid.values(), key=len) if valid else list(results.values())[0]

    date_stamp = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    models_label = ", ".join(results.keys())
    new_annotation = f"<!-- AI draft ({models_label}, {date_stamp}) — edit before relying on this -->\n\n{synthesis}"

    # model output may not open a section of the file
    new_body = _set_section(existing_body, "Annotation", re.sub(r"(?m)^\s*#{1,6}\s+", "", new_annotation))

    new_file = "---" + parts[1] + "---\n" + new_body
    filepath.write_text(new_file, encoding="utf-8")

    return jsonify({"status": "annotated", "filename": ref_filename, "models_used": list(results.keys()), "synthesis": synthesis})


# ── Academic Sources — Semantic Scholar, OpenAlex, Crossref ───────────────────
# Thin abstraction layer over academic indices.
# Source is always stamped on returned data. Failover is automatic.
# On total failure: return empty/None, never fabricate.

@app.route("/api/academic/health", methods=["GET"])
def academic_health():
    """
    Lightweight health check for all three academic APIs.
    Called on References tab open. Results drive the status indicator in the UI.
    Runs sequentially — fast enough for on-demand use.
    """
    from utils.academic_sources import check_all_sources
    return jsonify(check_all_sources())


@app.route("/api/academic/fetch", methods=["POST"])
def academic_fetch():
    """
    Fetch paper metadata (abstract, authors, DOI) from Semantic Scholar or OpenAlex.

    Body:
      query            str  — keyword/title search (use if no DOI)
      doi              str  — DOI preferred; resolves more precisely
      preferred_source str  — "semantic_scholar" (default) or "openalex"

    Returns normalized paper record with source stamp.
    The abstract becomes the TLDR machine layer in the canonical reference file.
    Source stamp tells the researcher exactly where it came from.
    """
    from utils.academic_sources import fetch_paper, build_tldr_section
    data   = request.json or {}
    query  = data.get("query", "").strip()
    doi    = data.get("doi", "").strip()
    source = data.get("preferred_source", "semantic_scholar")

    if not query and not doi:
        return jsonify({"error": "Provide query or doi"}), 400

    result = fetch_paper(query=query, doi=doi, preferred_source=source)
    if not result:
        return jsonify({"error": "No results from either index — both may be unreachable or the paper is not indexed"}), 404

    # Build the formatted TLDR section ready to write into canonical
    result["tldr_section"] = build_tldr_section(result.get("abstract", ""), result.get("tldr_source", ""))
    return jsonify(result)


@app.route("/api/academic/save-to-references", methods=["POST"])
def academic_save_to_references():
    """
    Save a fetched paper record directly to canonical/references/.
    Writes the abstract into the ## TLDR section with source stamp.
    Human annotation layer (## Your Notes, ## Argument Connection) stays blank.

    Body: the normalized paper record returned by /api/academic/fetch,
    plus any researcher-added fields (tags, themes, project connection).
    """
    from utils.academic_sources import build_tldr_section
    data = request.json or {}

    if not data.get("title"):
        return jsonify({"error": "Title required"}), 400

    # Build TLDR section with source stamp
    abstract     = data.get("abstract", "")
    tldr_source  = data.get("tldr_source", "Academic index")
    tldr_section = build_tldr_section(abstract, tldr_source)

    # Map to canonical reference shape
    ref_data = {
        "title":               data.get("title", ""),
        "authors":             data.get("authors", ""),
        "year":                data.get("year", ""),
        "url_doi":             data.get("url_doi", ""),
        "source_type":         data.get("source_type", "journal"),
        "verification_status": "surfaced",
        "tags":                data.get("tags", ""),
        "keywords":            data.get("keywords", "") or data.get("themes", ""),
        "annotation":          tldr_section,   # machine layer: abstract from index
        "user_notes":          "",             # human layer: waiting
        "argument_connection": "",
        "connections":         data.get("connections", ""),
        # Internal provenance — visible in canonical frontmatter
        "abstract_source":     data.get("tldr_source", ""),
        "ss_paper_id":         data.get("ss_paper_id", ""),
    }

    filepath = write_canonical_reference(ref_data)
    return jsonify({"status": "saved", "file": filepath.name, "tldr_source": tldr_source})


@app.route("/api/academic/leads", methods=["POST"])
def academic_leads():
    """
    Fetch citation leads for a reference via Crossref.
    Returns the paper's reference list with open access flags.

    These are signals, not instructions. The researcher decides what to chase.
    Leads already in the canonical library are flagged already_in_library=True.

    Body:
      doi  str  — DOI of the source paper
    """
    from utils.academic_sources import fetch_crossref_leads
    data = request.json or {}
    doi  = data.get("doi", "").strip()

    if not doi:
        return jsonify({"error": "DOI required for leads"}), 400

    # Collect existing DOIs from canonical library to flag already-held leads
    all_refs     = read_all_references()
    existing_dois = {r.get("url_doi", "").strip() for r in all_refs if r.get("url_doi")}
    # Also add raw DOI forms (without https://doi.org/ prefix)
    for r in all_refs:
        raw = r.get("url_doi", "").replace("https://doi.org/", "").strip()
        if raw:
            existing_dois.add(raw)

    result = fetch_crossref_leads(doi=doi, existing_dois=existing_dois)
    return jsonify(result)


@app.route("/api/references/<ref_filename>/doi/search", methods=["POST"])
def doi_search(ref_filename):
    """Find DOI candidates for a ref on CrossRef. Writes nothing (v1.8.22 patch).

    Uses CrossRef's bibliographic query (title + first author + year). The
    researcher picks a candidate; the client then saves it through the normal
    edit route (DOI normalised, history logged) and runs Re-fetch from DOI.
    Same human gate as Enrich from Index: a top hit can be the wrong work.

    Body: query  str  optional override.
    """
    if "/" in ref_filename or "\\" in ref_filename or ".." in ref_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (REFERENCES_DIR / ref_filename).resolve()
    if REFERENCES_DIR.resolve() not in filepath.parents or not filepath.exists():
        return jsonify({"error": "Reference not found"}), 404
    ref = next((r for r in read_all_references() if r.get("_filename") == ref_filename), None)
    if ref is None:
        return jsonify({"error": "Reference not found"}), 404
    data = request.json or {}
    query = (data.get("query") or "").strip()
    if not query:
        query = " ".join(x for x in (_decode_entities(ref.get("title", "")), _first_surname(ref.get("authors", "")),
                                    str(ref.get("year") or "")) if x)
    import urllib.request as _ur, urllib.parse as _up
    params = {"query.bibliographic": query[:300], "rows": "6", "mailto": "research@marginalia.local",
              "select": "DOI,title,author,issued,container-title,type,score,publisher"}
    checked, src_errors, items = [], [], []
    try:
        req = _ur.Request("https://api.crossref.org/works?" + _up.urlencode(params),
                          headers={"User-Agent": f"Marginalia/{APP_VERSION} (mailto:research@marginalia.local)"})
        with _ur.urlopen(req, timeout=12) as r:
            items = json.loads(r.read()).get("message", {}).get("items", [])
        checked.append("CrossRef")
    except Exception as e:
        src_errors.append(f"CrossRef: {e}")
    lib_dois = {_norm_doi(r.get("url_doi") or ""): r.get("_filename") for r in read_all_references()}
    lib_dois.pop("", None)
    cands = []
    for it in items:
        doi = _norm_doi(it.get("DOI", ""))
        if not doi:
            continue
        yr = ""
        try:
            yr = str(it.get("issued", {}).get("date-parts", [[None]])[0][0] or "")
        except Exception:
            pass
        auths = "; ".join(f"{a.get('family','')}, {a.get('given','')}".strip(", ")
                          for a in (it.get("author") or [])[:4])
        cands.append({
            "doi": doi,
            "title": _decode_entities((it.get("title") or [""])[0]),
            "authors": auths + ("; …" if len(it.get("author") or []) > 4 else ""),
            "year": yr,
            "container": _decode_entities((it.get("container-title") or [""])[0]),
            "type": it.get("type", ""),
            "score": round(float(it.get("score") or 0), 1),
            "in_library": lib_dois.get(doi, "") if lib_dois.get(doi) != ref_filename else "",
            "source": "CrossRef",
        })
    # v1.8.26: OpenAlex and Semantic Scholar too. They hold DOIs CrossRef's
    # search misses (DataCite and others), and records with no DOI at all
    # whose journal/volume/pages can still fill the ref.
    title_q = " ".join(x for x in (_decode_entities(ref.get("title", "")), _first_surname(ref.get("authors", ""))) if x)
    records = []
    for name, fn in (("OpenAlex", _search_openalex), ("Semantic Scholar", _search_s2)):
        try:
            for c in fn(title_q or query):
                if c["doi"]:
                    if not any(x["doi"] == c["doi"] for x in cands):
                        c["in_library"] = lib_dois.get(c["doi"], "") if lib_dois.get(c["doi"]) != ref_filename else ""
                        c["score"] = ""
                        cands.append(c)
                elif c["container"] or c["volume"] or c["pages"]:
                    records.append(c)
            checked.append(name)
        except Exception as e:
            src_errors.append(f"{name}: {e}")
    if not checked:
        return jsonify({"error": "Search failed: " + "; ".join(src_errors), "query_used": query}), 502
    _doi_search_log[ref_filename] = {"sources": checked, "at": datetime.now(timezone.utc)}
    return jsonify({"query_used": query, "candidates": cands, "records": records,
                    "checked": checked, "source_errors": src_errors})


@app.route("/api/references/<ref_filename>/enrich/search", methods=["POST"])
def enrich_search(ref_filename):
    """
    Step 1 of the Enrich flow: search the academic index, return CANDIDATES,
    write nothing. The researcher picks which (if any) is correct before
    anything touches the file.

    Built June 30 2026 to replace the old single-shot enrich, which
    auto-selected the top search hit and wrote it directly. That approach
    produced a confirmed real failure: an OpenAlex top hit for the Ken Bain
    reference turned out to be a Portuguese-language review of the book,
    not the book itself -- a genuine abstract, wrong paper, written
    silently. See seeds.md, "Enrich's false-success bug, and what it
    revealed." Source selection must be a human gate, not automatic --
    this route exists specifically to make that true.

    Body:
      query  str  optional override search query. If omitted, built from
                  the reference's own title + first author.
    """
    if "/" in ref_filename or "\\" in ref_filename or ".." in ref_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (REFERENCES_DIR / ref_filename).resolve()
    if REFERENCES_DIR.resolve() not in filepath.parents:
        return jsonify({"error": "Invalid path"}), 400
    if not filepath.exists():
        return jsonify({"error": "Reference not found"}), 404

    from utils.academic_sources import search_candidates

    text = filepath.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "Invalid canonical format"}), 400

    meta = {}
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()

    title   = meta.get("title", "")
    authors = meta.get("authors", "")

    data = request.json or {}
    query = data.get("query", "").strip()
    if not query:
        query = f"{title} {authors.split(';')[0].strip()}" if authors else title

    if not query:
        return jsonify({"error": "No title or query to search with"}), 400

    candidates = search_candidates(query)

    return jsonify({
        "candidates": candidates,
        "query_used": query,
        "reference_title": title,
        "count": len(candidates),
    })


@app.route("/api/references/<ref_filename>/enrich/confirm", methods=["POST"])
def enrich_confirm(ref_filename):
    """
    Step 2 of the Enrich flow: the researcher has picked a specific
    candidate from the search step. Write it into the Abstract field,
    cleanly replacing any prior content there (and ONLY there -- the
    Annotation field, with Generate's interpretation, is untouched).

    Built June 30 2026. The old single-shot enrich also had a section-
    replace bug: it could leave stale fragments from a previous Generate
    run sitting below the newly-written content, because the split logic
    only looked for the next "\\n## " boundary rather than properly
    bounding the whole section being replaced. Confirmed in the wild on
    the Ken Bain reference -- old DEEPSEEK/COHERE synthesis fragments
    survived underneath a freshly-written (and wrong) abstract. This
    route writes to a dedicated Abstract section, separate from
    Annotation, so the two can never collide or leave cross-contaminated
    fragments in each other's space.

    Body:
      candidate  dict  one of the candidates returned by enrich/search,
                       passed back exactly as received
    """
    if "/" in ref_filename or "\\" in ref_filename or ".." in ref_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (REFERENCES_DIR / ref_filename).resolve()
    if REFERENCES_DIR.resolve() not in filepath.parents:
        return jsonify({"error": "Invalid path"}), 400
    if not filepath.exists():
        return jsonify({"error": "Reference not found"}), 404

    from utils.academic_sources import build_tldr_section

    data = request.json or {}
    candidate = data.get("candidate")
    if not candidate or not candidate.get("abstract"):
        return jsonify({"error": "No candidate with an abstract provided"}), 400

    text = filepath.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "Invalid canonical format"}), 400

    meta = {}
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()

    abstract_section = build_tldr_section(_decode_entities(strip_jats(candidate["abstract"])), candidate.get("tldr_source", ""))

    # Cleanly replace JUST the Abstract section. Properly bounded this time:
    # find the Abstract marker, find the NEXT "## " heading after it
    # (whatever it is -- Annotation, Argument Connection, etc.), and
    # replace everything between the two. This is the same general
    # approach as before but applied to a section that's never shared
    # with Generate's output, so there's no cross-contamination risk
    # even if the boundary-finding has an edge case.
    body = parts[2]
    if _section_span(body, "Abstract") or not _section_span(body, "Connections"):
        new_body = _set_section(body, "Abstract", abstract_section)
    else:   # no Abstract yet (older reference): right after Connections
        at = _section_span(body, "Connections")[2]
        new_body = body[:at].rstrip() + "\n\n## Abstract\n" + abstract_section + "\n\n" + body[at:]

    meta["updated_at"] = datetime.now(timezone.utc).isoformat()
    new_meta_block = "\n".join(f"{k}: {v}" for k, v in meta.items())
    new_text = f"---\n{new_meta_block}\n---{new_body}"
    filepath.write_text(new_text, encoding="utf-8")

    return jsonify({
        "status": "enriched",
        "file": filepath.name,
        "matched_title": candidate.get("title", ""),
        "tldr_source": candidate.get("tldr_source", ""),
        "abstract_preview": candidate["abstract"][:200],
    })


@app.route("/api/references/<ref_filename>/enrich/doi-refetch", methods=["POST"])
def enrich_doi_refetch(ref_filename):
    """Re-fetch citation metadata from CrossRef using the ref's existing DOI.

    Backfills missing or corrects wrong fields: year, journal, volume, issue,
    pages, publisher, keywords.  Only overwrites a field if the existing value
    is empty/blank -- never clobbers human edits.  A year that differs,
    even by one, comes back as a question (v1.8.53; see _year_off).

    No human gate needed -- the DOI is already confirmed on file.
    """
    if "/" in ref_filename or "\\" in ref_filename or ".." in ref_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (REFERENCES_DIR / ref_filename).resolve()
    if REFERENCES_DIR.resolve() not in filepath.parents:
        return jsonify({"error": "Invalid path"}), 400
    if not filepath.exists():
        return jsonify({"error": "Reference not found"}), 404

    text = filepath.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "Invalid canonical format"}), 400

    meta = {}
    meta_keys = []
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()
            meta_keys.append(k.strip())

    doi = meta.get("url_doi", "").strip()
    if not doi:
        return jsonify({"error": "No DOI on this reference"}), 400

    data = request.json or {}
    force = data.get("force", False)

    result = lookup_doi(doi)
    if result.get("_error"):
        return jsonify({"error": f"DOI lookup failed: {result['_error']}"}), 502

    result = _record_for(meta, result)
    # v1.8.44: whose DOI is it? Nothing is written until that is settled.
    _nd = _norm_doi(doi)
    if _nd:
        _doi_remember({_nd: result})
        if not _doi_is_ok(meta, _nd):
            _ref = _ref_by_file(ref_filename) or dict(meta)
            _near = [] if force or _doi_why(_ref, result) else _small_why(_ref, result)   # v1.8.53, title v1.8.56
            if _near or _doi_why(_ref, result):
                if data.get("confirm") is not True:
                    return jsonify({"status": "mismatch", **_doi_payload(_ref, result, _nd), **({"why": _near, "near": True} if _near else {})}), 409
                meta["doi_ok"] = _nd
                if "doi_ok" not in meta_keys:
                    meta_keys.append("doi_ok")
                filepath.write_text("---\n" + "\n".join(f"{k}: {meta[k]}" for k in meta_keys if k in meta) + "\n---"
                                    + _append_edit_history(parts[2], [f"doi_ok: \"\" \u2192 {_fm_value(_nd)} (researcher: the same work)"]), encoding="utf-8")
                parts = filepath.read_text(encoding="utf-8").split("---", 2)

    updated_fields = []

    # Fields that update on force OR when blank
    refetch_fields = {
        "title": _decode_entities(_full_title(result)),
        "authors": result.get("authors", ""),
        "year": result.get("year", ""),
        "journal": _decode_entities(result.get("journal", "") or ""),
        "volume": result.get("volume", ""),
        "issue": result.get("issue", ""),
        "pages": result.get("pages", ""),
        "publisher": _decode_entities(result.get("publisher", "") or ""),
        "isbn": result.get("isbn", ""),
        "author_orcids": result.get("author_orcids", ""),
        # v1.8.31: APA elements, blanks only like the rest
        "editors": _normalise_author_tokens(result.get("editors", "") or ""),
        "article_number": result.get("article_number", "") or "",
        "event_title": result.get("event_title", "") or "",
        "event_place": result.get("event_place", "") or "",
        "event_date": result.get("event_date", "") or "",
    }
    history_entries = []
    for field_name, new_val in refetch_fields.items():
        if not new_val:
            continue
        existing = meta.get(field_name, "").strip()
        if force or not existing:
            if new_val != existing:
                history_entries.append(f"{field_name}: {_fm_value(existing)} → {_fm_value(new_val)} ({result.get('_source', 'CrossRef')} re-fetch)")
                meta[field_name] = new_val
                if field_name not in meta_keys:
                    meta_keys.append(field_name)
                updated_fields.append(field_name)

    if str(result.get("authors_are_editors") or "") == "true" and ("authors" in updated_fields or _only_editors(meta, result)):
        history_entries.append(f"authors_are_editors: {_fm_value(meta.get('authors_are_editors', ''))} \u2192 \"true\" ({result.get('_source', 'CrossRef')} re-fetch)")
        meta["authors_are_editors"] = "true"
        if "authors_are_editors" not in meta_keys:
            meta_keys.append("authors_are_editors")
        updated_fields.append("edited book")

    # v1.8.46: the type too (Raj). Blank or "other" is filled; a different kind
    # (chapter / journal / book / conference) is corrected, since it's the same
    # work by now and the type decides how it prints.
    _rt, _ot = str(result.get("source_type") or ""), _one_type(meta.get("source_type", ""))
    if _rt not in ("", "other", _ot) and (force or _ot.lower() in ("", "other") or _doi_type_note({"source_type": _ot}, result)):
        history_entries.append(f"source_type: {_fm_value(_ot)} → {_fm_value(_rt)} ({result.get('_source', 'CrossRef')} re-fetch)")
        meta["source_type"] = _rt
        if "source_type" not in meta_keys:
            meta_keys.append("source_type")
        updated_fields.append("type")

    # v1.8.54: abstract and keywords, the same way for every Enrich
    new_body = parts[2]
    _words = _abstract_and_keywords(dict(meta, abstract=_extract_section_text(new_body, "Abstract")), result, _nd, replace=("abstract", "keywords") if force else ())

    # Fix url_doi if it was blank or mangled
    if result.get("url_doi") and (force or not meta.get("url_doi", "").strip()):
        if result["url_doi"] != meta.get("url_doi", "").strip():
            history_entries.append(f"url_doi: {_fm_value(meta.get('url_doi',''))} → {_fm_value(result['url_doi'])} ({result.get('_source', 'CrossRef')} re-fetch)")
            meta["url_doi"] = result["url_doi"]
            updated_fields.append("url_doi")

    _kept = (f"Your year stays {meta.get('year')}; the record says {result.get('year')}." if _year_off(meta, result) else "")   # v1.8.53: never silently
    _kept += ((" " if _kept else "") + f"Your title stays; the record says \u201c{_full_title(result)[:200]}\u201d.") if _title_off(meta, result) else ""
    _diff = [] if force else _differs_note(meta, result)
    if "isbn" in _diff:
        _diff.remove("isbn")
        _kept += (" " if _kept else "") + f"Your ISBN stays; the record lists {_isbn13(result['isbn']) or result['isbn']}. Print and ebook each have their own, so both can be right."
    _say = {"kept": _kept, "differs": _diff, "notes": _words["notes"], "offers": _words["offers"]}
    if not updated_fields and not _words["save"]:
        return jsonify({"status": "no_changes", "file": filepath.name, "message": "All fields already populated", **_say})

    meta["updated_at"] = datetime.now(timezone.utc).isoformat()
    if "updated_at" not in meta_keys:
        meta_keys.append("updated_at")

    new_meta_block = "\n".join(f"{k}: {meta[k]}" for k in meta_keys if k in meta)
    if updated_fields:
        new_text = f"---\n{new_meta_block}\n---{_append_edit_history(new_body, history_entries)}"
        filepath.write_text(new_text, encoding="utf-8")
    bad = _save_words(ref_filename, _words)
    if bad:
        return bad
    updated_fields += _words["done"]

    return jsonify({
        **_say, "status": "refetched",
        "file": filepath.name,
        "updated_fields": updated_fields,
        "crossref_title": result.get("title", ""),
    })


@app.route("/api/ingest/scan-pdf-folder", methods=["POST"])
def scan_pdf_folder():
    """
    Scan ~/Documents/Research/PDFs/ for PDF files.
    For each file matching AuthorLastname_Year_ShortTitle.pdf naming convention,
    attempt text extraction via pdfplumber first.
    If extraction returns nothing (scanned/image PDF), flag for Gemma OCR.
    Creates reference stubs from filename + any extracted metadata.
    """
    import re
    pdf_dir = RESEARCH_PDF_DIR
    _body = request.get_json(silent=True)
    custom_path = str((_body or {}).get("path", "") if isinstance(_body, dict) else "")
    if custom_path:
        pdf_dir = Path(custom_path).expanduser()
        # v1.8.32 audit: only folders inside the home folder, not hidden ones
        # (this route reads every PDF in the folder into the library)
        _ok = False
        for _root in (Path.home().resolve(), Path("/Volumes")):   # home or an external drive
            try:
                _rel = pdf_dir.resolve().relative_to(_root)
                _ok = not any(part.startswith(".") for part in _rel.parts)
                break
            except Exception:
                continue
        if not _ok:
            return jsonify({"error": "Choose a folder in your home folder or on an external drive (not a hidden one).", "path": str(pdf_dir)}), 400

    if not pdf_dir.exists():
        return jsonify({"error": f"PDF folder not found: {pdf_dir}", "path": str(pdf_dir)}), 404

    results = {"scanned": 0, "imported": 0, "skipped": 0, "ocr_needed": [], "errors": []}
    existing_refs = {r.get("_filename", "") for r in read_all_references()}

    for pdf_path in sorted(pdf_dir.glob("*.pdf")):
        results["scanned"] += 1
        stem = pdf_path.stem  # AuthorLastname_Year_ShortTitle

        # Parse filename convention: Author_Year_Title
        parts = stem.split("_", 2)
        author = parts[0].strip() if len(parts) > 0 else ""
        year   = parts[1].strip() if len(parts) > 1 else ""
        title  = parts[2].replace("-", " ").replace("_", " ").strip() if len(parts) > 2 else stem

        # Validate year looks like a year
        if not re.match(r'^\d{4}$', year):
            year, title = "", stem  # filename doesn't follow convention — use whole stem as title

        # Skip if already in library (loose match on author+year)
        already_exists = any(
            author.lower() in fn.lower() and year in fn
            for fn in existing_refs
        )
        if already_exists:
            results["skipped"] += 1
            continue

        # Attempt text extraction
        text_extracted = ""
        needs_ocr = False
        try:
            import pdfplumber
            with pdfplumber.open(str(pdf_path)) as pdf:
                pages_text = []
                for page in pdf.pages[:3]:  # first 3 pages for metadata
                    t = page.extract_text()
                    if t:
                        pages_text.append(t)
                text_extracted = "\n".join(pages_text).strip()
        except Exception as e:
            results["errors"].append(f"{pdf_path.name}: pdfplumber error — {e}")

        if text_extracted and _text_is_junk(text_extracted):
            # v1.8.23: scanner-embedded junk OCR is not text; send to OCR.
            text_extracted = ""
        if not text_extracted:
            needs_ocr = True
            results["ocr_needed"].append(pdf_path.name)

        # Build reference stub
        rec = {
            "title":             title,
            "authors":           author,
            "year":              year,
            "source_type":       "other",
            "url_doi":           "",
            "verification_status": "surfaced",
            "physical_holding":  "none",
            "annotation":        text_extracted[:500] if text_extracted else "<!-- Scanned PDF — run Gemma OCR to extract content -->",
            "tags":              "pdf-import",
        }

        try:
            write_canonical_reference(rec)
            results["imported"] += 1
        except Exception as e:
            results["errors"].append(f"{pdf_path.name}: {e}")

    return jsonify({
        **results,
        "path": str(pdf_dir),
        "message": _scan_summary(results)
    })


def _scan_summary(r):
    parts = []
    if r["imported"]:   parts.append(f"{r['imported']} imported")
    if r["skipped"]:    parts.append(f"{r['skipped']} already in library")
    if r["ocr_needed"]: parts.append(f"{len(r['ocr_needed'])} need Gemma OCR")
    if r["errors"]:     parts.append(f"{len(r['errors'])} errors")
    return " · ".join(parts) if parts else "Nothing new found"


@app.route("/api/ingest/ocr", methods=["POST"])
def ocr_capture():
    """
    Run Gemma 4 OCR on an uploaded image or scanned PDF.
    Returns extracted text as a capture record.
    Saves to canonical/sessions/ as a capture file.
    """
    import base64

    file        = request.files.get("file")
    source_note = request.form.get("note", "")   # optional context from researcher
    mode        = request.form.get("mode", "typed")  # "typed" or "handwritten"
    if not file:
        return jsonify({"error": "No file uploaded"}), 400

    filename  = file.filename.lower()
    file_data = file.read()
    # v1.8.23: keep the original so the transcript can be checked against it.
    original_name, original_sha = _save_attachment(file_data, file.filename)
    is_pdf    = filename.endswith(".pdf")
    is_image  = any(filename.endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".webp", ".gif"])

    if not is_pdf and not is_image:
        return jsonify({"error": "Unsupported file type — use PDF, JPG, PNG, or WEBP"}), 400

    # For PDFs in typed mode: try pdfplumber text extraction first
    # In handwritten mode: skip pdfplumber entirely — go straight to Gemma
    if is_pdf and mode != "handwritten":
        try:
            import pdfplumber, io
            with pdfplumber.open(io.BytesIO(file_data)) as pdf:
                pages_text = []
                for page in pdf.pages:
                    t = page.extract_text()
                    if t:
                        pages_text.append(t)
                extracted = "\n".join(pages_text).strip()
            if extracted and not _text_is_junk(extracted):
                # Typed PDF (v1.8.23: a junk scanner text layer falls through to OCR) — no OCR needed
                capture = _write_capture(extracted, file.filename, source_note, method="pdfplumber", original=original_name, original_sha=original_sha)
                return jsonify({
                    "status":   "extracted",
                    "method":   "pdfplumber",
                    "message":  f"Text extracted — {len(pdf.pages)} pages",
                    "text":     extracted[:1000],
                    "capture":  capture,
                    "original": original_name,
                })
        except Exception:
            pass  # fall through to Gemma

    # Image or scanned PDF — send to Gemma 4 via Ollama multimodal
    try:
        import urllib.request as _ur
        settings  = load_settings()
        local_cfg = settings.get("models", {}).get("local", {})
        model_str = local_cfg.get("multimodal", "gemma4:latest")

        ocr_prompt = "Please transcribe all text visible in this image exactly as written. Preserve line breaks where meaningful. If handwritten, do your best — note any words you are uncertain about with [?]."
        if source_note:
            ocr_prompt += f"\n\nContext from researcher: {source_note}"

        def _gemma_ocr_image(image_b64):
            """Send a single image to Gemma and return transcribed text."""
            payload = json.dumps({
                "model":      model_str,
                "prompt":     ocr_prompt,
                "images":     [image_b64],
                "stream":     False,
                "keep_alive": 0
            }).encode()
            req = _ur.Request(
                f"{OLLAMA_BASE}/api/generate",
                data=payload,
                headers={"Content-Type": "application/json"}
            )
            with _ur.urlopen(req, timeout=120) as r:
                return json.loads(r.read()).get("response", "").strip()

        # Multi-page handwritten PDF — rasterize each page and OCR individually
        if is_pdf and mode == "handwritten":
            try:
                from pdf2image import convert_from_bytes
                import io as _io
                # poppler may not be on Flask's PATH (launchd strips Homebrew)
                # pass the explicit path so pdf2image can find pdftoppm
                import shutil, os
                poppler_path = shutil.which("pdftoppm") or "/opt/homebrew/bin"
                if poppler_path and poppler_path.endswith("pdftoppm"):
                    poppler_path = os.path.dirname(poppler_path)
                pages = convert_from_bytes(file_data, dpi=200, poppler_path=poppler_path)
                page_texts = []
                for i, page_img in enumerate(pages):
                    buf = _io.BytesIO()
                    page_img.save(buf, format="PNG")
                    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
                    text = _gemma_ocr_image(b64)
                    page_texts.append(f"--- Page {i+1} ---\n{text}")
                ocr_text = "\n\n".join(page_texts)
                page_count = len(pages)
                method_label = f"gemma-ocr-{page_count}p"
            except ImportError:
                return jsonify({"error": "pdf2image not installed — run: pip install pdf2image and brew install poppler"}), 500
        else:
            # Single image or single-page PDF
            b64 = base64.b64encode(file_data).decode("utf-8")
            ocr_text = _gemma_ocr_image(b64)
            method_label = "gemma-ocr"
            page_count = 1

        capture = _write_capture(ocr_text, file.filename, source_note, method=method_label, original=original_name, original_sha=original_sha)
        return jsonify({
            "status":  "ocr_complete",
            "method":  method_label,
            "message": f"Gemma OCR complete — {page_count} page(s)",
            "text":    ocr_text[:1000],
            "full_text": ocr_text,
            "capture": capture,
            "original": original_name,
        })

    except Exception as e:
        import traceback
        return jsonify({"error": f"Gemma OCR failed: {e}", "detail": traceback.format_exc()}), 500


def _write_capture(text: str, source_filename: str, note: str, method: str, original: str = "", original_sha: str = "") -> str:
    """Write a capture canonical file and return its filename."""
    capture_id = str(uuid.uuid4())
    timestamp  = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M")
    filename   = f"capture_{timestamp}.md"
    canonical  = f"""---
id: {capture_id}
created_at: {datetime.now(timezone.utc).isoformat()}
source_type: capture
capture_method: {method}
source_file: {source_filename}
original: {original}
original_sha256: {original_sha}
status: raw-capture
---

## Source Note
{note or "<!-- Add context: where was this from, who wrote it, what situation? -->"}

## Extracted Text
{text}

## Your Annotation
<!-- What does this capture mean for your research? -->
"""
    filepath = SESSIONS_DIR / filename
    filepath.write_text(canonical, encoding="utf-8")
    return filename


@app.route("/api/notes", methods=["GET"])
def get_notes():
    notes = []
    for filepath in sorted(NOTES_DIR.glob("*.md"), reverse=True):
        try:
            text  = filepath.read_text(encoding="utf-8")
            parts = text.split("---", 2)
            if len(parts) >= 3:
                meta = {}
                for line in parts[1].strip().splitlines():
                    if ": " in line:
                        k, v = line.split(": ", 1)
                        meta[k.strip()] = v.strip()
                meta["_filename"] = filepath.name
                body = parts[2]
                def extract_note_section(body, heading):
                    if "## " + heading in body:
                        raw = body.split("## " + heading)[1].split("\n## ")[0].strip()
                        if raw and not raw.startswith("<!--"):
                            return raw
                    return ""
                meta["body"]        = extract_note_section(body, "What I'm sitting with")
                meta["questions"]   = extract_note_section(body, "Questions it raised")
                meta["connections"] = extract_note_section(body, "Connections I'm noticing")
                notes.append(meta)
        except Exception:
            pass
    return jsonify(notes)


@app.route("/api/notes", methods=["POST"])
def create_note():
    data     = request.json or {}
    title    = data.get("title", "").strip()
    if not title:
        return jsonify({"error": "Title required"}), 400
    note_id  = str(uuid.uuid4())
    slug     = "-".join(title.lower().split()[:5])
    slug     = "".join(c for c in slug if c.isalnum() or c == "-")
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M")
    filename  = f"note_{timestamp}_{slug[:30]}.md"
    body      = data.get("body", "") or "<!-- What are you sitting with? -->"
    canonical = f"""---
id: {note_id}
title: {title}
source: {data.get("source", "")}
project: {data.get("project", "")}
writing: {data.get("writing", "")}
{("original: " + data["original"].strip() + chr(10)) if _attachment_path(str(data.get("original") or "").strip()) else ""}status: active
created_at: {datetime.now(timezone.utc).isoformat()}
updated_at: {datetime.now(timezone.utc).isoformat()}
---

## What I'm sitting with
{body}

## Questions it raised
<!-- Questions this reading or thought provoked -->

## Connections I'm noticing
<!-- Links to other ideas, sources, or threads -->
"""
    filepath = NOTES_DIR / filename
    filepath.write_text(canonical, encoding="utf-8")
    return jsonify({"status": "created", "filename": filename, "slug": slug})


@app.route("/api/notes/<note_filename>", methods=["PUT"])
def update_note(note_filename):
    if "/" in note_filename or "\\" in note_filename or ".." in note_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (NOTES_DIR / note_filename).resolve()
    if not filepath.exists():
        return jsonify({"error": "Note not found"}), 404
    data  = request.json or {}
    text  = filepath.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "Invalid format"}), 400
    meta = {}
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()
    for field in ["title", "source", "project", "writing", "status"]:
        if field in data:
            meta[field] = _clean_fm_value(data[field])   # v1.8.34 audit: no frontmatter forging
    meta["updated_at"] = datetime.now(timezone.utc).isoformat()
    body = parts[2]
    def replace_note_section(body, heading, new_content):
        if not new_content:
            return body
        marker = "## " + heading
        if marker in body:
            before = body.split(marker)[0]
            rest   = body.split(marker)[1]
            after  = ("\n## " + rest.split("\n## ", 1)[1]) if "\n## " in rest else ""
            return before + marker + "\n" + new_content + "\n" + after
        return body.rstrip() + "\n\n" + marker + "\n" + new_content + "\n"
    if "body" in data:
        body = replace_note_section(body, "What I'm sitting with", data["body"])
    if "questions" in data:
        body = replace_note_section(body, "Questions it raised", data["questions"])
    if "connections" in data:
        body = replace_note_section(body, "Connections I'm noticing", data["connections"])
    fm_lines = "\n".join(f"{k}: {v}" for k, v in meta.items() if v is not None)
    filepath.write_text(f"---\n{fm_lines}\n---\n{_body_start(body)}", encoding="utf-8")
    return jsonify({"status": "updated"})


@app.route("/api/notes/<note_filename>", methods=["DELETE"])
def delete_note(note_filename):
    if "/" in note_filename or "\\" in note_filename or ".." in note_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (NOTES_DIR / note_filename).resolve()
    if filepath.parent != NOTES_DIR.resolve():
        return jsonify({"error": "Invalid path"}), 400
    if not filepath.exists():
        return jsonify({"error": "Note not found"}), 404
    # v1.8.22: move to trash instead of unlinking.
    trash_name = _move_to_trash(filepath, "notes")
    return jsonify({"status": "deleted", "trashed": True, "trash_name": trash_name})


# ─── Backups: server-side delta + live mirror (v1.8.23) ──────────────────────
# Up to 1.8.22 the browser drove backups (a 30-minute timer in an open,
# visible tab) and each delta copied everything changed since the last
# snapshot of that page load — a full library copy every 30 minutes until
# the first Save & Take a Break. Now the server keeps a marker of its last
# backup and runs on its own: a delta of files changed since the marker
# every 30 minutes, and a live, unzipped mirror of canonical/ every 10.

_BACKUP_MARKER = ".last_backup"
_MIRROR_DIR_NAME = "live"
_backup_state = {"mirror_at": None, "delta_at": None, "mirror_files": 0, "marker": None, "skipped": 0,
                 "errors": {}, "tries": {}}
_MIRROR_LOCK = threading.Lock()


def _mirror_copy(src, dst):
    """Copy to a new file, then put it in the old one's place. v1.8.39: iCloud
    can remove the local copy of a mirror file to save space, and a program
    started by launchd can't open such a file ("Resource deadlock avoided").
    Replacing it never opens it."""
    import shutil
    tmp = dst.parent / f".{uuid.uuid4().hex[:10]}.tmp"
    try:
        shutil.copy2(src, tmp)
        try:
            os.replace(tmp, dst)
        except OSError:
            dst.unlink()
            os.replace(tmp, dst)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _backup_folders() -> list:
    return [REFERENCES_DIR, SESSIONS_DIR, NOTES_DIR, PROJECTS_DIR, WRITING_DIR,
            HISTORY_DIR, TRASH_DIR, CAPTURES_DIR, ATTACH_DIR, PEN_DIR, PHDUFFINS_DIR, PROFILE_DIR]


def _get_backup_marker():
    """When the last backup ran. iCloud may have removed the marker's local
    copy; its date is still readable then (v1.8.39)."""
    p = BACKUP_DIR / _BACKUP_MARKER
    try:
        return datetime.fromisoformat(p.read_text().strip())
    except Exception:
        pass
    if _backup_state.get("marker"):
        return _backup_state["marker"]
    try:
        return datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
    except Exception:
        return None


def _set_backup_marker(dt):
    _backup_state["marker"] = dt
    try:
        _write_whole(BACKUP_DIR / _BACKUP_MARKER, dt.isoformat().encode())
    except Exception:
        pass


def _write_delta() -> dict:
    """Zip files changed since the last backup marker; move the marker on."""
    import zipfile
    now = datetime.now(timezone.utc)
    since = _get_backup_marker()
    changed = []
    for folder in _backup_folders():
        if folder.exists():
            for f in folder.rglob("*"):
                if f.is_file() and (since is None or
                                    datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc) > since):
                    changed.append(f)
    seeds = CANONICAL_DIR / "marginalia-seeds.md"
    if seeds.exists() and (since is None or datetime.fromtimestamp(seeds.stat().st_mtime, tz=timezone.utc) > since):
        changed.append(seeds)
    if not changed:
        _set_backup_marker(now)
        return {"ok": True, "message": "No changes since last backup", "files": 0}
    zipname = f"marginalia-delta-{now.strftime('%Y%m%d-%H%M')}.zip"
    zippath = BACKUP_DIR / zipname
    try:
        with zipfile.ZipFile(zippath, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in changed:
                zf.write(f, f.relative_to(CANONICAL_DIR))
    except Exception:
        zippath.unlink(missing_ok=True)   # a half-written zip is not a backup
        raise
    _set_backup_marker(now)
    _backup_state["delta_at"] = now.isoformat()
    return {"ok": True, "message": f"Delta saved: {zipname} ({len(changed)} files)",
            "files": len(changed), "path": str(zippath), "saved_at": now.isoformat()}


_MIRROR_README = """This folder is a LIVE MIRROR of Marginalia's canonical/ folder.

It is rewritten automatically every few minutes. Do not edit, add, move
or rename anything here: changes are overwritten or deleted on the next
sync, and edits from another device make iCloud create conflict copies.

To go back in time, use the marginalia-snapshot / marginalia-delta zips
in the folder above. This mirror only ever shows the current state.
"""


def _mirror_sync() -> int:
    """One-way sync canonical/ → BACKUP_DIR/live. Returns files copied.

    Copies files whose size or mtime differ; deletes mirror files whose
    source is gone, so the mirror matches canonical exactly.
    """
    with _MIRROR_LOCK:
        return _mirror_sync_locked()


def _mirror_sync_locked() -> int:
    mirror = BACKUP_DIR / _MIRROR_DIR_NAME
    mirror.mkdir(parents=True, exist_ok=True)
    readme = mirror / "README.txt"
    if not readme.exists():
        _write_whole(readme, _MIRROR_README.encode("utf-8"))
    wanted = set()
    copied, failed = 0, []
    sources = []
    for folder in _backup_folders():
        if folder.exists():
            sources.extend(f for f in folder.rglob("*") if f.is_file())
    seeds = CANONICAL_DIR / "marginalia-seeds.md"
    if seeds.exists():
        sources.append(seeds)
    for f in sources:
        rel = f.relative_to(CANONICAL_DIR)
        dst = mirror / rel
        wanted.add(str(rel))
        try:   # v1.8.39: one file that can't be copied no longer stops the rest
            st = f.stat()
            if dst.exists():
                dt = dst.stat()
                if dt.st_size == st.st_size and int(dt.st_mtime) == int(st.st_mtime):
                    continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            _mirror_copy(f, dst)
            copied += 1
        except FileNotFoundError:
            continue   # deleted or renamed while the mirror ran; next time
        except OSError as e:
            failed.append(f"{rel}: {e.strerror or e}")
    for d in list(mirror.rglob("*")):
        if d.is_file() and d.name != "README.txt":
            rel = str(d.relative_to(mirror))
            if rel not in wanted:
                try:
                    d.unlink()
                except OSError as e:
                    failed.append(f"{rel}: {e.strerror or e}")
    for d in sorted((x for x in mirror.rglob("*") if x.is_dir()), key=lambda x: len(str(x)), reverse=True):
        try:
            d.rmdir()   # only succeeds when empty
        except OSError:
            pass
    _backup_state["skipped"] = len(failed)
    if failed and len(failed) >= max(1, len(wanted)):
        raise OSError(failed[0])   # nothing got through
    _backup_state["mirror_at"] = datetime.now(timezone.utc).isoformat()
    _backup_state["mirror_files"] = len(wanted)
    if failed:
        raise OSError(f"{len(failed)} file{'s' if len(failed) != 1 else ''} not copied; first: {failed[0]}")
    return copied


def _backup_job(name: str, fn) -> bool:
    """Run one backup job and remember how it went. Its error stays until that
    same job works again (v1.8.39: any quiet minute used to clear it)."""
    try:
        fn()
        _backup_state["errors"].pop(name, None)
        _backup_state["tries"][name] = 0
        return True
    except Exception as e:
        _backup_state["errors"][name] = str(e)[:300]
        _backup_state["tries"][name] = _backup_state["tries"].get(name, 0) + 1
        return False


def _backup_tick(tick: int, due: dict):
    """One minute of the backup loop: mirror every 10, delta zip every 30, and
    a job that failed again the next minute. Each stands alone: a failing
    mirror used to stop the zips too."""
    if tick >= due["mirror"]:
        ok = _backup_job("mirror", _mirror_sync)
        tries = _backup_state["tries"].get("mirror", 0)
        due["mirror"] = tick + (10 if ok or tries > 3 else 1)
    _backup_job("zettlr", _csl_sync_write)   # v1.8.32: Zettlr's local file, when the library changed
    if tick >= due["delta"]:
        ok = _backup_job("zip", _write_delta)
        tries = _backup_state["tries"].get("zip", 0)
        due["delta"] = tick + (30 if ok or tries > 3 else 1)


def _backup_worker():
    """Background loop, one tick a minute."""
    import time
    tick, due = 0, {"mirror": 0, "delta": 30}
    while True:
        _backup_tick(tick, due)
        tick += 1
        time.sleep(60)


@app.route("/api/backup/status", methods=["GET"])
def backup_status():
    m = _get_backup_marker()
    return jsonify({
        "backup_dir": str(BACKUP_DIR),
        "mirror_at": _backup_state["mirror_at"],
        "delta_at": _backup_state["delta_at"],
        "mirror_files": _backup_state["mirror_files"],
        "last_backup_marker": m.isoformat() if m else None,
        # v1.8.39: a first failure right after a restart is still "starting"
        "starting": not _backup_state["mirror_at"] and max(_backup_state["tries"].values(), default=0) < 2,
        "last_error": "; ".join(f"{k}: {v}" for k, v in dict(_backup_state["errors"]).items()),
    })


# ─── Attachments (v1.8.23) ────────────────────────────────────────────────────

def _save_attachment(data: bytes, original_filename: str) -> tuple:
    """Store an uploaded original; return (stored_name, sha256)."""
    import hashlib
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", original_filename or "upload")[-80:]
    name = f"{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}_{str(uuid.uuid4())[:6]}_{safe}"
    (ATTACH_DIR / name).write_bytes(data)
    return name, hashlib.sha256(data).hexdigest()


def _attachment_path(name: str):
    if not name or "/" in name or "\\" in name or ".." in name:
        return None
    base = ATTACH_DIR.resolve()
    p = (base / name).resolve()
    return p if p.parent == base and p.is_file() else None


@app.route("/api/attachments/<att_name>", methods=["GET"])
def get_attachment(att_name):
    """Serve a stored original (PDF opens in the browser; #page=N works)."""
    p = _attachment_path(att_name)
    if p is None:
        return jsonify({"error": "Not found"}), 404
    from flask import send_file
    return send_file(p, as_attachment=False)


@app.route("/api/notes/<note_filename>/original", methods=["POST"])
def attach_note_original(note_filename):
    """Attach an original (scan/photo) to an existing note, e.g. one made
    from an OCR capture before 1.8.23 kept originals."""
    if "/" in note_filename or "\\" in note_filename or ".." in note_filename:
        return jsonify({"error": "Invalid filename"}), 400
    filepath = (NOTES_DIR / note_filename).resolve()
    if filepath.parent != NOTES_DIR.resolve() or not filepath.exists():
        return jsonify({"error": "Note not found"}), 404
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "No file uploaded"}), 400
    name, sha = _save_attachment(f.read(), f.filename)
    text = filepath.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return jsonify({"error": "Invalid note format"}), 400
    lines = [l for l in parts[1].strip().splitlines() if not l.startswith(("original:", "original_sha256:"))]
    lines += [f"original: {name}", f"original_sha256: {sha}"]
    filepath.write_text("---\n" + "\n".join(lines) + "\n---" + parts[2], encoding="utf-8")
    return jsonify({"status": "attached", "original": name})


def _text_is_junk(text: str) -> bool:
    """True when extracted PDF text is mostly not words (v1.8.23).

    Scanner apps embed their own failed OCR (strings such as ~c.-,,,, -N-~~).
    Such a PDF must go to OCR, not be imported as typed text.
    """
    toks = (text or "").split()
    if len(toks) < 20:
        return False
    wordish = sum(1 for t in toks if re.match(r"^[A-Za-zÀ-ÿ'\-]{2,}[.,;:!?)]?$", t))
    return wordish / len(toks) < 0.5


# ─── Fix: fixers + holding pen (v1.8.24) ─────────────────────────────────────
# Every fixer returns PROPOSALS; the
# researcher ticks what to apply in the Fix panel, and accepted changes go
# through update_reference (normal validation, edit history with the source).
# Source data and rule cleanups arrive ticked; guesses arrive unticked; a
# choice between candidates waits for a pick. Rejected proposals are
# remembered per ref so a batch never offers the same change again.
#
# Proposal: {id, field, kind, current, proposed, source, ticked, note,
#            candidates, keywords_source}
#   kind "set"    write `proposed` into `field`
#   kind "choose" keywords chips; the ticked candidates are joined
#   kind "pick"   one of `candidates` (genre)
#   kind "action" a button in the panel (find_doi, find_isbn, doi_none)
#   kind "info"   something to do by hand; never written

PEN_DIR = CANONICAL_DIR / "pen"
PEN_DIR.mkdir(parents=True, exist_ok=True)
_OL_HEADERS = {"User-Agent": f"Marginalia/{APP_VERSION} (research tool; mailto:research@marginalia.local)"}
_OL_WORK_RE = re.compile(r"^OL\d{1,12}W$")


def _ol_get(path: str, params: dict = None, timeout: int = 12) -> dict:
    """GET an Open Library JSON path (redirects followed). Raises on failure."""
    import urllib.request as _ur, urllib.parse as _up
    url = "https://openlibrary.org" + path + ("?" + _up.urlencode(params) if params else "")
    with _ur.urlopen(_ur.Request(url, headers=_OL_HEADERS), timeout=timeout) as r:
        return json.loads(r.read())


_OL_JUNK_SUBJ = re.compile(
    r"^(accessible book|protected daisy|in library|lending library|internet archive wishlist|"
    r"reference|essays?|nonfiction|non-fiction|fiction|large type books|textbooks?|e-?books?|"
    r"overdrive|open library staff picks|general|history and criticism|juvenile literature|"
    r"long now manual for civilization|new york times (reviewed|bestseller).*)$", re.IGNORECASE)
_OL_FOREIGN = re.compile(
    r"[àâäçéèêëîïôöùûüÿßœæ]|\b(und|der|die|das|et|les|des|het|en|van|onderwijs|pedagogiek|"
    r"erziehung|unterricht|pädagogik|denken)\b|\w{4,}ung\b|isches\b|ische[rn]?\b|isme\b|schaft\b",
    re.IGNORECASE)


def _ol_subjects_clean(subjects) -> list:
    """Catalogue subject strings filtered by rules (no model).

    Drops call numbers ("Lc196 .h66 1994", "370.11/5"), catch-alls
    ("Reference", "Accessible book"), other-language duplicates, and
    plural/singular repeats. LC subdivisions ("Critical thinking--Study and
    teaching") are kept; keywords normalisation turns them into one term.
    """
    out, seen = [], set()
    for s in subjects or []:
        s = re.sub(r"\s+", " ", str(s.get("name") if isinstance(s, dict) else s)).strip().strip(".")
        if not s or len(s) > 80 or _OL_JUNK_SUBJ.match(s):
            continue
        if re.search(r"\d{2,}[./]\d|\b[A-Z][a-z]?\d{2,}\b|^\d", s):
            continue
        if _OL_FOREIGN.search(s):
            continue
        key = re.sub(r"[^a-z]", "", s.lower()).rstrip("s")
        if key in seen:
            continue
        seen.add(key)
        out.append(s.replace("--", " — "))
    return out[:30]


def _ol_book_subjects(isbn: str, oclc: str = "") -> dict:
    """{subjects, level, work, error} for an ISBN.

    Edition record first: its subjects usually come from the library
    catalogue record for that printing (the clean LC set). Work level is
    the fallback: subjects merged from every edition and language.
    """
    d = _norm_isbn(isbn)
    if not d and not oclc:
        return {"subjects": [], "level": "", "work": "", "error": "no valid ISBN"}
    try:
        ed = _ol_get(f"/isbn/{d}.json" if d else f"/oclc/{oclc}.json")
    except Exception as e:
        return {"subjects": [], "level": "", "work": "", "error": f"Open Library: {e}"}
    works = [w.get("key", "") for w in (ed.get("works") or []) if isinstance(w, dict)]
    wk = works[0] if works else ""
    pubs = [str(x).strip() for x in (ed.get("publishers") or []) if str(x).strip()]   # v1.8.32
    edition = _ol_edition_fields(ed)   # v1.8.35: Enrich from ISBN
    edition["_raw"] = ed
    subj = _ol_subjects_clean(ed.get("subjects"))
    if subj:
        return {"subjects": subj, "level": "edition", "work": wk, "error": "", "publishers": pubs, "edition": edition}
    if re.match(r"^/works/OL\d{1,12}W$", wk):
        try:
            w = _ol_get(wk + ".json")
            return {"subjects": _ol_subjects_clean(w.get("subjects")), "level": "work", "work": wk, "error": "",
                    "publishers": pubs, "edition": edition}
        except Exception as e:
            return {"subjects": [], "level": "", "work": wk, "error": f"Open Library: {e}", "publishers": pubs,
                    "edition": edition}
    return {"subjects": [], "level": "", "work": wk, "error": "", "publishers": pubs, "edition": edition}


def _ol_edition_fields(ed: dict) -> dict:
    """v1.8.35: book fields from an Open Library edition record.
    {title, year, editors, editors_raw}. Editors come from contributors with an
    editor role, else from a by_statement "edited by …"; names are turned to
    "Surname, Given" by taking the last word as the surname, so they are only
    ever proposed unticked."""
    if not isinstance(ed, dict):
        return {}
    title = re.sub(r"\s+", " ", str(ed.get("title") or "")).strip()
    sub = re.sub(r"\s+", " ", str(ed.get("subtitle") or "")).strip()
    if title and sub:
        title = title.rstrip(" :") + ": " + sub
    m = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", str(ed.get("publish_date") or ""))
    raw = []
    for c in ed.get("contributors") or []:
        if isinstance(c, dict) and re.search(r"edit", str(c.get("role") or ""), re.I) and str(c.get("name") or "").strip():
            raw.append(str(c["name"]).strip())
    if not raw:
        bm = re.search(r"\bed(?:ited)?\.?\s+by\s+(.+)$", str(ed.get("by_statement") or ""), re.I)
        if bm:
            raw = [x.strip(" .;") for x in re.split(r"\s*(?:,|;|\band\b|&)\s*", bm.group(1)) if x.strip(" .;")]
    def _sg(n):
        n = re.sub(r"\s+", " ", n).strip()
        if "," in n:
            return n
        parts = n.split(" ")
        return parts[-1] + ", " + " ".join(parts[:-1]) if len(parts) > 1 else n
    return {"title": title, "year": m.group(1) if m else "",
            "editors": "; ".join(_sg(x) for x in raw[:6]), "editors_raw": "; ".join(raw[:6])}


def _title_same(a: str, b: str) -> bool:
    """Same title ignoring case, punctuation and spacing."""
    f = lambda t: re.sub(r"[^a-z0-9]+", " ", _decode_entities(str(t or "")).lower()).strip()
    return f(a) == f(b)


@app.route("/api/references/<ref_filename>/isbn/search", methods=["POST"])
def isbn_search(ref_filename):
    """Find ISBN, step 1: Open Library works matching title + first author.

    Writes nothing. Search returns works (no ISBNs); the researcher picks
    the work, then the edition (step 2), because the ISBN should be the
    edition actually read (page numbers).
    """
    if "/" in ref_filename or "\\" in ref_filename or ".." in ref_filename:
        return jsonify({"error": "Invalid filename"}), 400
    ref = next((r for r in read_all_references() if r.get("_filename") == ref_filename), None)
    if ref is None:
        return jsonify({"error": "Reference not found"}), 404
    data = request.json or {}
    title = (data.get("title") or _decode_entities(ref.get("title", "")) or "").strip()[:200]
    author = (data.get("author") if "author" in data else _first_surname(ref.get("authors", ""))) or ""
    params = {"title": title, "limit": "8",
              "fields": "key,title,author_name,first_publish_year,edition_count"}
    if str(author).strip() and str(author).strip() != "Unknown":
        params["author"] = str(author).strip()[:100]
    try:
        docs = _ol_get("/search.json", params).get("docs", [])
    except Exception as e:
        return jsonify({"error": f"Open Library search failed: {e}", "query_used": params}), 502
    cands = []
    for d in docs:
        wid = str(d.get("key", "")).rsplit("/", 1)[-1]
        if not _OL_WORK_RE.match(wid):
            continue
        cands.append({"work": wid, "title": d.get("title", ""),
                      "authors": "; ".join((d.get("author_name") or [])[:4]),
                      "year": str(d.get("first_publish_year") or ""),
                      "editions": d.get("edition_count") or 0})
    return jsonify({"query_used": {"title": title, "author": params.get("author", "")}, "works": cands})


@app.route("/api/openlibrary/editions/<work_id>", methods=["GET"])
def openlibrary_editions(work_id):
    """Find ISBN, step 2: editions of one work with their ISBNs. Writes nothing."""
    if not _OL_WORK_RE.match(work_id or ""):
        return jsonify({"error": "Invalid work id"}), 400
    try:
        entries = _ol_get(f"/works/{work_id}/editions.json", {"limit": "60"}).get("entries", [])
    except Exception as e:
        return jsonify({"error": f"Open Library failed: {e}"}), 502
    eds = []
    for e in entries:
        isbn = next((i for i in (_norm_isbn(x) for x in (e.get("isbn_13") or []) + (e.get("isbn_10") or [])) if i), "")
        isbn = _isbn13(isbn) or isbn   # v1.8.33: one edition, both forms shown
        langs = [str(l.get("key", "")).rsplit("/", 1)[-1] for l in (e.get("languages") or []) if isinstance(l, dict)]
        eds.append({"isbn": isbn, "isbn10": _isbn10(isbn), "title": e.get("title", ""), "publishers": "; ".join(e.get("publishers") or []),
                    "date": str(e.get("publish_date") or ""), "languages": ", ".join(langs),
                    "format": str(e.get("physical_format") or ""), "pages": e.get("number_of_pages") or "",
                    "subjects": len(e.get("subjects") or [])})
    # v1.8.33: say when an edition's ISBN is already on a reference
    try:
        _lib = {}
        for r in read_all_references():
            k = _isbn13(r.get("isbn") or "")
            if k:
                _lib.setdefault(k, r.get("_filename", ""))
        for e in eds:
            e["in_library"] = _lib.get(_isbn13(e["isbn"]), "") if e["isbn"] else ""
    except Exception:
        pass
    # English editions with an ISBN first, then the rest; newest last.
    eds.sort(key=lambda x: (not x["isbn"], "eng" not in x["languages"], x["date"][-4:]))
    return jsonify({"work": work_id, "editions": eds})


def _ol_publishers(ref: dict) -> dict:
    """v1.8.59: who published this book in the year on the reference, from the
    editions Open Library lists for that title and author. {"year": [names],
    "other": ["1990 Name"], "error": ""}. Another year's publisher is only named,
    never offered as this edition's."""
    title, year = _decode_entities(str(ref.get("title") or "")).strip(), str(ref.get("year") or "")[:4]
    who = _first_surname(ref.get("authors", "") or ref.get("editors", ""))
    out = {"year": [], "other": [], "error": ""}
    if not title or not year.isdigit() or not who:
        return out
    short = re.split(r"[:?]\s", title)[0].strip()
    works = []
    try:
        for t in dict.fromkeys((title[:200], short[:200])):
            for d in _ol_get("/search.json", {"title": t, "author": who[:100], "limit": "8", "fields": "key,title,subtitle,author_name,edition_count"}).get("docs") or []:
                wid = str(d.get("key", "")).rsplit("/", 1)[-1]
                names = " ".join(_plain_words(" ".join(str(x) for x in d.get("author_name") or [])))
                full = str(d.get("title") or "") + (": " + str(d["subtitle"]) if d.get("subtitle") else "")
                if _OL_WORK_RE.match(wid) and " ".join(_plain_words(who)) in names and _same_work_title(title, full) and wid not in [w for w, _ in works]:
                    works.append((wid, d.get("edition_count") or 0))
            if works:
                break
        eds = []
        for wid, _n in sorted(works, key=lambda w: -w[1])[:2]:
            eds += _ol_get(f"/works/{wid}/editions.json", {"limit": "200"}).get("entries") or []
    except Exception as e:
        out["error"] = str(e)[:120]
        return out
    key = lambda n: re.sub(r"\b(?:the|inc|incorporated|ltd|limited|llc|co|company|corp|publishers?|publishing|publications|pub|books|group)\b|[^\w]+", " ", n.lower()).strip() or n.lower()
    same, other = {}, {}
    for e in eds:
        y = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", str(e.get("publish_date") or ""))
        for n in (e.get("publishers") or [])[:2]:
            n = re.sub(r",?\s*(?:Inc|Ltd|LLC|Co)\.?$", "", re.sub(r"\s+", " ", str(n)).strip(" .,;[]"))
            if not n or not y or re.search(r"audio|blackstone|tantor|print on demand|createspace|^s\.?n\.?$", n, re.I):
                continue
            (same if y.group(1) == year else other).setdefault(" ".join(key(n).split()), (y.group(1), n))
    out["year"] = [n for _y, n in same.values()][:6]
    out["other"] = [f"{y} {n}" for y, n in sorted(other.values())][:4]
    return out


# ── Fixers ───────────────────────────────────────────────────────────────────

_PASTED_CITE_RE = re.compile(r"^(?P<auth>.{2,120}?)\s*\((?P<year>\d{4}[a-z]?)\)\.?\s*(?P<title>.+?)(?:\.\s+(?P<rest>[^.]{2,120}?))?\.?\s*$")
_PREAMBLE_RE = re.compile(r"^\s*(okay|ok|sure|certainly|here is|here's|below is)\b[^\n]{0,160}?(:\s*|\n+)(#+[^\n]*\n+)?", re.IGNORECASE)


def _library_vocab() -> set:
    vocab = set()
    for r in _read_refs_light():
        kw = (r.get("keywords") or "").strip()
        if kw and not _keywords_junk(kw):
            vocab.update(t.strip() for t in normalise_keywords(kw).split(",") if t.strip())
    return vocab


def _given_first_to_surname(tok: str) -> str:
    """"R. Kelty" -> "Kelty, R."; "B. A. Bunten" -> "Bunten, B. A."."""
    words = tok.split()
    if len(words) >= 2 and all(re.match(r"^[A-Z]\.?$|^[A-Z]\.[A-Z]\.?$", w) for w in words[:-1]):
        return f"{words[-1]}, {' '.join(w if w.endswith('.') else w + '.' for w in words[:-1])}"
    return tok


# ─── Keyword detune (v1.8.36) ─────────────────────────────────────────────────
# A proposed keyword that is already on more than a third of
# the library, or on the researcher's own "too broad" list, arrives unticked with a note.
# Stored keywords are never changed. The library check ignores the list.
_TOO_BROAD_SEED = ["education", "teaching", "learning", "higher education"]
_KW_BREADTH = {"at": 0.0, "data": None}


def _too_broad_words() -> set:
    st = load_settings() or {}
    words = st.get("keywords_too_broad")
    if not isinstance(words, list):
        words = _TOO_BROAD_SEED
    return {normalise_keywords(str(w)).strip() for w in words if str(w).strip()}


def _kw_breadth() -> tuple:
    """(counts by normalised keyword, number of refs with keywords); cached 60 s."""
    import time as _t
    if _KW_BREADTH["data"] is None or _t.time() - _KW_BREADTH["at"] > 60:
        counts, n = {}, 0
        for r in _read_refs_light():
            kw = r.get("keywords") or ""
            if not kw.strip() or _keywords_junk(kw):
                continue
            n += 1
            for t in {x.strip() for x in normalise_keywords(kw).split(",") if x.strip()}:
                counts[t] = counts.get(t, 0) + 1
        _KW_BREADTH.update(at=_t.time(), data=(counts, n))
    return _KW_BREADTH["data"]


def _kw_broad_note(term: str, broad: set = None) -> str:
    """Why a keyword adds little, or ""."""
    t = normalise_keywords(str(term or "")).strip()
    if not t:
        return ""
    if t in (broad if broad is not None else _too_broad_words()):
        return "on your too-broad list"
    counts, n = _kw_breadth()
    c = counts.get(t, 0)
    if n >= 30 and c * 3 > n:
        return f"on {c} of {n} references with keywords: adds little for telling this one apart"
    return ""


def _kw_candidates(values, vocab: set, base_tick) -> list:
    """Keyword chips with the detune applied. base_tick(value, in_library) -> bool."""
    broad = _too_broad_words()
    out = []
    for v in values:
        v = str(v).strip()
        if not v:
            continue
        in_lib = normalise_keywords(v) in vocab
        why = _kw_broad_note(v, broad)
        out.append({"value": v, "ticked": bool(base_tick(v, in_lib)) and not why, "in_library": in_lib, "broad": why})
    return out


def _run_fixers(ref: dict, vocab: set = None, network: bool = True) -> list:
    """Proposals for one ref. Reads the ref; never writes anything."""
    props = []
    def add(field, kind, proposed="", source="rule", ticked=False, note="", candidates=None, keywords_source="", group="",
            abstract_source="", also=None):
        props.append({"id": f"{field}:{len(props)}", "field": field, "kind": kind, "group": group,
                      "current": str(ref.get(field, "") or "") if field and not field.startswith("_") else "",
                      "proposed": proposed, "source": source, "ticked": bool(ticked), "note": note,
                      "candidates": candidates or [], "keywords_source": keywords_source,
                      "abstract_source": abstract_source, "also": also or {}})
    def real(ps):
        """v1.8.47: a change that changes nothing would never "stick"."""
        return [p for p in ps if not (p["kind"] == "set" and str(p["proposed"]).strip() == str(p["current"]).strip() and not p.get("also") and not p.get("append") and not p.get("clear"))]
    _doi_cache = {}
    def _doi(d):
        if d not in _doi_cache:
            _doi_cache[d] = lookup_doi(d)
        return _doi_cache[d]

    _ol_cache = {}
    def _ol_isbn(i):
        if i not in _ol_cache:
            _ol_cache[i] = _ol_book_subjects(i)
        return _ol_cache[i]

    issues = ref.get("audit_issues") or []
    if isinstance(issues, str):
        try:
            issues = json.loads(issues)
        except Exception:
            issues = []
    try:   # the audit leaves out what the export repairs; Fix can still tidy the stored text
        issues = list(issues) + [i for i in _audit_ref(ref) if i not in issues]
    except Exception:
        pass
    reasons = [(i.get("field", ""), i.get("reason", "")) for i in issues if isinstance(i, dict)]
    def has(sub, field=None):
        return [r for f, r in reasons if sub in r and (field is None or f == field)]

    stype = (ref.get("source_type") or "").strip().lower()
    doi = _norm_doi(ref.get("url_doi") or "")
    isbn = _norm_isbn(ref.get("isbn") or "")
    book = stype in ("book", "chapter")
    kw = (ref.get("keywords") or "").strip()
    junk = _keywords_junk(kw)

    # v1.8.44: nothing is proposed from a DOI that is for another work.
    if doi and network and not _doi_is_ok(ref, doi):
        _r = _doi(doi)
        if not _r.get("_error") and _doi_why(ref, _r):
            add("url_doi", "action", "doi_check",
                note="This DOI may be for another work: " + _doi_theirs(_r) + ". Nothing is suggested from it until you decide.")
            doi = ""
        elif not _r.get("_error") and _doi_type_note(ref, _r):
            add("source_type", "set", _doi_type_note(ref, _r), _r.get("_source", "CrossRef"), False,
                f"The DOI's record says {_doi_type_note(ref, _r)}. The type decides how it prints.")

    # v1.8.33: a stored ISBN-10 gets its ISBN-13 form proposed (same edition;
    # exports and the duplicate check already use the 13).
    if len(isbn) == 10 and _isbn13(isbn):
        add("isbn", "set", _isbn13(isbn), "rule: ISBN-13 form", True,
            "Same edition, 13-digit form (978 + the first nine digits, new check digit).")

    # ── Keywords ────────────────────────────────────────────────────────────
    blank_kw = not kw or junk.startswith("placeholder")
    if junk.startswith("keywords stored as list text"):
        items = re.findall(r"'([^']+)'|\"([^\"]+)\"", kw)
        items = [a or b for a, b in items] or [x.strip(" []'\"") for x in kw.split(",")]
        clean = ", ".join(x.strip() for x in items if x.strip())
        if clean:
            add("keywords", "set", clean, "rule: list text to commas", True,
                "Same keywords, written as a comma list.", keywords_source=ref.get("keywords_source") or "file")
    elif junk.startswith("keywords separated by ;"):
        add("keywords", "set", ", ".join(x.strip() for x in kw.split(";") if x.strip()), "rule: ; to commas", True,
            "Same keywords, commas instead of semicolons.", keywords_source=ref.get("keywords_source") or "file")
    elif junk.startswith("a keyword longer than 60"):
        add("keywords", "info", note="A keyword over 60 characters looks like a note. Move it by hand (Edit) so nothing you wrote is lost.")
    if blank_kw:
        filled = False
        if doi and network:
            oa = _fetch_openalex_keywords(doi)
            if oa:
                vocab = vocab if vocab is not None else _library_vocab()
                # v1.8.36: one chip per keyword so broad ones can come unticked
                add("keywords", "choose", "", "OpenAlex", True,
                    "OpenAlex keywords for this DOI (fixed vocabulary, matched to title and abstract). "
                    "Dashed chips add little here; tick them if you want them.",
                    candidates=_kw_candidates([x for x in oa.split(",")], vocab, lambda v, il: True),
                    keywords_source="openalex")
                filled = True
        if not filled and _ref_eric(ref) and network:   # v1.8.47
            _er = lookup_eric(_ref_eric(ref))
            if _er.get("keywords"):
                vocab = vocab if vocab is not None else _library_vocab()
                add("keywords", "choose", "", "ERIC", True,
                    "ERIC's subject terms for this record, given by its indexers. Dashed chips add little here; tick them if you want them.",
                    candidates=_kw_candidates([x.strip() for x in _er["keywords"].split(",")], vocab, lambda v, il: True), keywords_source="eric")
                filled = True
            elif _er.get("_error"):
                add("keywords", "info", note=_er["_error"])
        if not filled and book and isbn and network:
            res = _ol_isbn(isbn)
            if res["subjects"]:
                vocab = vocab if vocab is not None else _library_vocab()
                # v1.8.35 chapters unticked; v1.8.36 broad terms unticked
                cands = _kw_candidates(res["subjects"], vocab,
                                       lambda v, il: (res["level"] == "edition" or il) and stype != "chapter")
                add("keywords", "choose", "", f"Open Library ({res['level']})", True,
                    ("Subject headings for the whole book this chapter is in: none ticked; keep the ones that fit the chapter."
                     if stype == "chapter" else
                     "Library catalogue subject headings for this edition." if res["level"] == "edition" else
                     "Subjects merged from every edition (noisier): only terms already in your library are ticked."),
                    candidates=cands, keywords_source="openlibrary")
                filled = True
            elif res["error"]:
                add("keywords", "info", note=f"Book subjects not fetched: {res['error']}")
        if not filled:
            if book and not isbn:
                add("isbn", "action", "find_isbn", note="Find the ISBN of the edition you read; book subjects can then be fetched.")
            elif not doi and stype != "web":
                add("url_doi", "action", "find_doi", note="No DOI to fetch keywords from. Find a DOI, or type keywords in Edit.")
            elif not doi:
                add("keywords", "info", note="Web page: no DOI or catalogue to fetch keywords from. Type your own in Edit.")
            elif junk.startswith("placeholder"):
                add("keywords", "set", "", "rule: clear placeholder", True, f"\"{kw}\" is not a keyword.")
            else:
                add("keywords", "info", note="No keywords found at OpenAlex or Open Library. Type your own in Edit.")
        _basis = _abstract_parts(ref.get("abstract"))[0] or (ref.get("annotation") or "").strip()
        if not filled and len(_basis) >= 150:
            add("keywords", "action", "suggest_keywords",
                note="Ask a local model for 3 to 6 keywords from the title and abstract (prefers terms already in your library; nothing ticked).")

    # ── DOI / citation fields ──────────────────────────────────────────────
    # v1.8.31: also when an APA element is missing (a journal name, volume,
    # pages, editors, article number), not only when all four are blank.
    try:
        _apa_ctx = _apa_keep_context()
        _apa_issues = _apa_check(ref, _apa_ctx)
    except Exception:
        _apa_ctx, _apa_issues = None, []
    _apa_missing = [i for i in _apa_issues if i["cls"] == "missing"]
    if (has("citation fields blank") or _apa_missing) and doi and network:
        res = _doi(doi)
        if res.get("_error"):
            add("url_doi", "info", note=f"DOI lookup failed: {res['_error']}")
        else:
            for f in ("journal", "volume", "issue", "pages", "publisher", "isbn",
                      "editors", "article_number", "event_title", "event_place", "event_date"):
                new = str(res.get(f) or "").strip()
                if new and not str(ref.get(f) or "").strip():
                    add(f, "set", _decode_entities(new), res.get("_source", "CrossRef"), True,
                        "APA 7 element from the DOI record." if f in ("editors", "article_number") or f.startswith("event_") else "")

    # ── APA 7 (v1.8.31) ─────────────────────────────────────────────────────
    _t = (ref.get("title") or "").strip()
    # v1.8.44: the publisher typed after the title
    _tp = _TITLE_PUB_RE.match(_t) if not has("pasted citation") else None
    if _tp:
        add("title", "set", _tp.group("t").strip(), "rule: publisher out of the title", False, "Check that the name after the title is the publisher.")
        if not (ref.get("publisher") or "").strip():
            add("publisher", "set", _tp.group("p").strip(), "rule: publisher out of the title", False, "Check it against the book.")
    _jn = (ref.get("journal") or "").strip()
    if len(_t) > 12 and _jn.casefold().startswith(_t.rstrip(".").casefold()) and len(_jn) > len(_t) + 4:
        _rest = _jn[len(_t.rstrip(".")):]
        _j2 = re.sub(r"^[\s.,:;\u2014\u2013-]+", "", _rest)
        if _j2 and re.match(r"\s*[.:;\u2014\u2013]", _rest):   # "Teaching" is not in front of "Teaching Sociology"
            add("journal", "set", _j2, "rule: title out of the journal name", True, "The article's title was in front of the journal's name.")
    # v1.8.57: no proposal for a title's capitals. The export sets them.
    _u = (ref.get("url_doi") or "").strip()
    _m = re.search(r"doi-org\.[\w.-]*(?:cyber\.[\w-]+\.ca|proxy[\w.-]*)/(10\.\d{4,9}/\S+)", _u, re.I)
    if _m:
        add("url_doi", "set", _m.group(1), "rule: proxy link to DOI", True,
            "Library proxy link; readers outside the U of S cannot open it. The DOI inside it is kept.")
    else:
        _m = re.search(r"hdl-handle-net\.[\w.-]+/(\S+)", _u, re.I)
        if _m:
            add("url_doi", "set", "https://hdl.handle.net/" + _m.group(1), "rule: proxy link to Handle", True,
                "Library proxy link; this is the same Handle, open to everyone.")
        elif _u and _APA_PROXY_RE.search(_u):
            add("url_doi", "info", note="Readers cannot open this link (proxy, login or file host). Find the DOI, "
                "or a public page for the work, and paste it in Edit.")
    _pub = (ref.get("publisher") or "").strip()
    _m = re.match(r"^(.*Press)(Oxford|New York|Cambridge|London)$", _pub)
    if _m:
        add("publisher", "set", _m.group(1), "rule: CrossRef publisher", True,
            f"CrossRef joined the city to the name (\"{_pub}\").")
    if re.search(r"\(eds?\.?\)", ref.get("authors") or "", re.I):
        add("authors", "set", re.sub(r"\s*\(eds?\.?\)", "", ref.get("authors") or "", flags=re.I).strip(), "rule: editor marker", False,
            "\"(Ed.)\" in the author field prints as \"(Ed. ).\". Remove it here, then in Edit move the name to Editors and leave Authors blank.")
    # v1.8.32: a book with an ISBN and no publisher gets the edition's
    # publisher from Open Library (148 books had none on Dec 12).
    _pub_proposed = False
    if book and isbn and network and not (ref.get("publisher") or "").strip() \
            and not any(p["field"] == "publisher" and p["kind"] == "set" for p in props):
        _olr = _ol_isbn(isbn)
        _pubs = _olr.get("publishers") or []
        if _pubs:
            add("publisher", "set", _pubs[0], "Open Library (edition)", True,
                "Publisher of the edition with this ISBN."
                + (" Open Library also lists: " + "; ".join(_pubs[1:4]) + "." if len(_pubs) > 1 else ""))
            _pub_proposed = True
    # v1.8.35: Enrich from ISBN. Blank book fields from the
    # edition record; a filled field that differs is shown, unticked. A
    # chapter's ISBN is the whole book: book title (journal field), editors,
    # year, never the chapter title or pages.
    if book and isbn and network:
        _ed = (_ol_isbn(isbn).get("edition") or {})
        _taken = {p["field"] for p in props if p["kind"] == "set"}
        _tf = "journal" if stype == "chapter" else "title"
        _tlabel = "Book title" if stype == "chapter" else "Title"
        if _ed.get("title") and _tf not in _taken:
            _cur = (ref.get(_tf) or "").strip()
            if not _cur:
                add(_tf, "set", _ed["title"], "Open Library (edition)", True,
                    f"{_tlabel} of the edition with this ISBN (as Open Library writes it; APA uses sentence case).")
            elif not _title_same(_cur, _ed["title"]):
                add(_tf, "set", _ed["title"], "Open Library (edition)", False,
                    f"Differs from yours. Yours: \"{_cur}\". Open Library: \"{_ed['title']}\". Check the title page of your copy; leave unticked to keep yours.")
        if _ed.get("year") and "year" not in _taken:
            _cy = (ref.get("year") or "").strip()
            if not _cy:
                add("year", "set", _ed["year"], "Open Library (edition)", True,
                    "Year of the edition with this ISBN (the edition you read).")
            elif re.fullmatch(r"\d{4}", _cy[:4]) and _cy[:4] < _ed["year"] and not str(ref.get("original_year") or "").strip():
                # v1.8.39
                add("year", "set", _ed["year"], "Open Library (edition)", False,
                    f"Reprint? The edition with this ISBN is from {_ed['year']}. Ticking sets Year to {_ed['year']} and Original year to {_cy[:4]}: "
                    f"({_cy[:4]}/{_ed['year']}) in the text. Go by the copyright page of your copy; the cite key does not change.",
                    group="year_mismatch", also={"original_year": _cy[:4]})
            elif _cy[:4] != _ed["year"] and _cy[:4] != "":
                add("year", "info", note=f"Open Library dates this edition {_ed['year']}; your record says {_cy}. "
                    "A reprint keeps the year of the edition you read; the first publication year goes in Original year.")
        if _ed.get("editors") and "editors" not in _taken and not (ref.get("editors") or "").strip() \
                and (stype == "chapter" or str(ref.get("authors_are_editors") or "").lower() == "true"
                     or not (ref.get("authors") or "").strip()):
            add("editors", "set", _ed["editors"], "Open Library (edition)", False,
                f"Open Library lists the editor{'s' if ';' in _ed['editors'] else ''} as \"{_ed['editors_raw']}\". "
                "Name order is a guess (last word as surname); check it before ticking.")
    _pub_note = ""
    if network and book and not isbn and not _pub_proposed and any(i["field"] == "publisher" for i in _apa_missing) and not any(p["field"] == "publisher" for p in props):
        _op = _ol_publishers(ref)
        if len(_op["year"]) == 1:
            add("publisher", "set", _op["year"][0], "Open Library (title, author, year)", True, f"The only publisher Open Library lists for {str(ref.get('year'))[:4]}.")
        elif _op["year"]:
            add("publisher", "pick", "", "Open Library (title, author, year)", False, f"More than one publisher in {str(ref.get('year'))[:4]}. Which one is yours?", candidates=_op["year"])
        else:
            _pub_note = (" Open Library didn't answer; try again later." if _op["error"] else
                         f" Open Library has no {str(ref.get('year'))[:4]} edition. It lists " + "; ".join(_op["other"]) + "." if _op["other"] else " Open Library doesn't have it.")
    for i in _apa_missing:
        if i["field"] == "publisher" and _pub_proposed or any(p["field"] == i["field"] and p["kind"] in ("set", "pick") for p in props):
            continue
        add("_apa", "action", "apa_none", note="Missing: " + i["reason"] + "."
            + (_pub_note + " Find ISBN can fill it from the edition you read." if i["field"] == "publisher" and book and not isbn
               else " CrossRef, OpenAlex and Open Library don't have it." if doi or isbn else " Add it in Edit."))
        props[-1]["apa_field"] = i["field"]
    _in = _doi_in_link(ref.get("url_doi"))
    if _in and not doi:
        add("url_doi", "set", _in, "rule: the DOI in the link", True, "The publisher's link contains the DOI.")
    elif has("no identifier", "url_doi") and str(ref.get("doi_none") or "") != "true":
        add("url_doi", "action", "find_doi", note="Nothing identifies this work yet. " + (
            "For a chapter the book's ISBN is enough: add it in Edit. Or search for a DOI, or mark that it has none." if str(ref.get("source_type") or "") == "chapter"
            else "Search for its DOI, or mark that it has none."))
    for r in has("not a clean URL — suggested:"):
        m = re.search(r'suggested: (\S+)', r)
        if m:
            add("url_doi", "set", m.group(1), "rule: URL cleaned", True)
    if has("placeholder \"other\""):
        add("url_doi", "set", "", "rule: clear placeholder", True, "\"other\" is not a DOI or URL.")
    raw_url = (ref.get("url_doi") or "").strip()
    _hk, _hv = _norm_handle(raw_url)
    if _hk and _hv != raw_url:
        add("url_doi", "set", _hv, "rule: Handle / DOI form", True,
            "A Handle (persistent repository link) in its standard form." if _hk == "hdl" else "This Handle is a DOI; stored as the DOI.")
    if raw_url and not doi and not _hk and not raw_url.startswith("http") and re.match(r"^[\w.-]+\.[a-z]{2,}(/\S*)?$", raw_url, re.I):
        add("url_doi", "set", "https://" + raw_url, "rule: add https://", True)
    if has("web source with no URL"):
        # v1.8.24 patch. APA
        # needs the URL for a web source. No index covers blogs, talks or
        # institutional pages, so: URLs already in the ref's own text are
        # offered as a pick, and the panel has search + paste-and-save.
        _txt = " ".join(str(ref.get(k) or "") for k in ("annotation", "user_notes", "abstract", "argument_connection"))
        _urls = []
        for u in re.findall(r"https?://[^\s)\]>\"'<]+", _txt):
            u = u.rstrip(".,;:")
            if u not in _urls:
                _urls.append(u)
        if _urls:
            add("url_doi", "pick", "", "your notes", False,
                "Addresses found in this reference's own notes. Pick the page it cites.", candidates=_urls[:6])
        add("url_doi", "action", "find_url",
            note="Web source with no URL. Search for the page, then paste its address here.")
    if has("site root"):
        add("url_doi", "info", note="The URL is a site's home page, not the document. Paste the document's address in Edit.")

    # ── Text cleanup ───────────────────────────────────────────────────────
    for f in ("title", "journal", "publisher", "authors"):
        v = str(ref.get(f) or "")
        if re.search(r"&(amp|lt|gt|quot|apos|#\d+|#x[0-9a-f]+);", v, re.I):
            add(f, "set", _decode_entities(v), "rule: decode &amp;", True)
    title = (ref.get("title") or "").strip()
    if has("pasted citation"):
        m = _PASTED_CITE_RE.match(title)
        if m and m.group("title"):
            _t, rest = m.group("title").strip(), (m.group("rest") or "").strip()
            if not rest and ". " in _t:
                _head, _tail = _t.rsplit(". ", 1)
                if re.match(r"^[\w.-]+\.[a-z]{2,}(/\S*)?$", _tail.strip(), re.I):
                    _t, rest = _head, _tail.strip()
            add("title", "set", _t, "rule: split pasted citation", False,
                "Guessed from the pattern Author (Year). Title. Publisher. Check it.")
            if rest and re.match(r"^[\w.-]+\.[a-z]{2,}(/\S*)?$", rest, re.I) and not raw_url:
                add("url_doi", "set", "https://" + rest.lstrip("/"), "rule: split pasted citation", False)
            elif rest and not (ref.get("publisher") or "").strip():
                add("publisher", "set", rest, "rule: split pasted citation", False)

    # ── Authors ────────────────────────────────────────────────────────────
    authors = (ref.get("authors") or "").strip()
    toks = _split_authors(authors)
    if authors and (authors.rstrip().endswith(";") or any(not t.strip() for t in authors.split(";"))):
        add("authors", "set", "; ".join(t for t in toks if t.strip()), "rule: drop empty author", True)
    if any(re.sub(r"[^a-z ]", "", t.lower()).strip() in {"others", "et al", "etal"} for t in toks):
        add("authors", "set", _drop_non_authors(authors), "rule: remove \"others\"", True)
    for t in toks:
        if not t.startswith("{") and "," not in t and _INSTITUTION_WORDS.search(t) and has("looks institutional"):
            add("authors", "set", "; ".join(("{" + x + "}") if x == t else x for x in toks),
                "rule: institution in braces", True, "Braces keep an institution from being read as a person.")
            break
    probs = [(t, "" if (_INSTITUTION_WORDS.search(t) and "," not in t) else _author_list_problem(t)) for t in toks]
    if any(p.startswith("several authors in one entry") or p.startswith("\"and\" inside") for _, p in probs):
        fixed = []
        for t, p in probs:
            if p and _split_name_list(t):   # v1.8.44
                fixed.extend(_split_name_list(t))
                continue
            if p.startswith("\"and\" inside") and not _is_institution_token(t):
                t = re.sub(r"\s+and\s+", ", ", t, flags=re.IGNORECASE)
            fixed.extend(_export_author_tokens(t))
        add("authors", "set", "; ".join(fixed), "rule: split author list", False, "Check the names before applying.")
    if any(p.startswith("two given-name-first") for _, p in probs):
        fixed = []
        for t, p in probs:
            fixed.extend([_given_first_to_surname(x.strip()) for x in t.split(",")] if p.startswith("two given-name-first") else [t])
        add("authors", "set", "; ".join(fixed), "rule: Surname, Initials", False, "Check the names before applying.")
    if any(p.endswith("probably split from the previous name") for _, p in probs):
        # v1.8.44: "Hart; T." is one person
        fixed = []
        for t in toks:
            if fixed and _ONLY_INITIALS_RE.match(t) and "," not in fixed[-1] and not fixed[-1].startswith("{") and len(fixed[-1].split()) <= 3:
                fixed[-1] += ", " + t
            else:
                fixed.append(t)
        if fixed != toks:
            add("authors", "set", "; ".join(fixed), "rule: initials belong to the name before", False, "Check the names before applying.")
        else:
            add("authors", "info", note="An author entry is only initials; join it to the name before it in Edit.")

    # ── Annotation (machine text) ─────────────────────────────────────────
    ann = (ref.get("annotation") or "").strip()
    _ent = re.compile(r"&(amp|lt|gt|quot|apos|#\d+|#x[0-9a-f]+);", re.I)
    if "<jats:" in ann or _ent.search(ann):
        add("annotation", "set", _decode_entities(strip_jats(ann) if "<jats:" in ann else ann), "rule: remove JATS tags / decode &amp;", True,
            "Same text without the publisher's XML tags and with &amp; written as &.")
    abs_ = (ref.get("abstract") or "").strip()
    if "<jats:" in abs_ or _ent.search(abs_):
        add("abstract", "set", _decode_entities(strip_jats(abs_) if "<jats:" in abs_ else abs_), "rule: remove JATS tags / decode &amp;", True)
    if ann and "<jats:" not in ann and _PREAMBLE_RE.match(ann):
        add("annotation", "set", _PREAMBLE_RE.sub("", ann, count=1).strip(), "rule: remove model preamble", False,
            "Removes the opening line the model wrote to you (\"Okay, here is…\").")

    # ── Other things the audit lists ───────────────────────────────────────
    for r in has("characters Pandoc/Zettlr cannot read"):
        m = re.search(r'suggested: "([^"]+)"', r)
        if m:
            add("cite_key", "set", m.group(1), "rule: legal cite key", False,
                "Renaming a key breaks documents that cite the old one. Change it in Zettlr first, then apply.")
    for r in has("year mismatch"):
        m = re.search(r"cite key says (\d{4}), the record says (\d{4})", r)
        if m:
            add("year", "set", m.group(1), "rule: year from cite key", False, group="year_mismatch", note=
                f"Tick this if {m.group(1)} is the right year (the record is wrong). Online-first and print years often differ by one.")
            add("key_year_ok", "set", "true", "researcher", False, group="year_mismatch", note=
                f"Tick this instead if {m.group(2)} is right: the key keeps its year (renaming breaks documents) and this warning stops. Tick one only.")
            _nk = _rekey(ref, {})
            if _nk:
                add("cite_key", "set", _nk, "rule: key from the record", False, group="year_mismatch", also={"keep_old_key": True}, note=
                    f"Tick this instead if {m.group(2)} is right and the key should say so. The old key goes on working in Zettlr.")
        break
    if has("thesis has no genre"):
        add("genre", "pick", "", "rule", False, "Which kind of thesis?", candidates=["Master's thesis", "PhD thesis"])
    # v1.8.44: compared now. The stored audit flags never held duplicates, so
    # the merge was never offered here.
    _me = _dupe_features(ref)
    for r2 in read_all_references():
        if r2["_filename"] != ref.get("_filename"):
            _res = _dupe_compare(_me, _dupe_features(r2))
            if _res and "wrong DOI" in _res[1]:
                add("url_doi", "action", "doi_check", note=f"{_ref_label(r2)}, @{_export_cite_key(r2)[0]}, has the same DOI and a different title. One of the two is wrong.")
            elif _res:
                add("_library", "action", "merge", candidates=[r2["_filename"]],
                    note=f"May be the same work as {_ref_label(r2)}, @{_export_cite_key(r2)[0]} ({_res[1]}).")
    if has("secondary citation with no cited_via"):
        add("cited_via", "info", note="Secondary citation with no Cited via: set it in Edit, or untick Secondary if you read this source yourself.")
    for r in has("is not a valid ISBN"):
        add("isbn", "info", note=r)
    if book and not isbn and not blank_kw:
        add("isbn", "action", "find_isbn", note="No ISBN yet: find the edition you read (used for duplicate checks and book subjects).")

    # ── Abstract (v1.8.30) ───────────────────────────────────────────────────
    # The library check grounds the council on abstracts and your own notes.
    # Older DOI imports stored the publisher's abstract in the AI annotation
    # section, where grounding never looks. Source text is ticked when it
    # matches the publisher; anything that might be model text is not.
    abstract = (ref.get("abstract") or "").strip()
    ann = (ref.get("annotation") or "").strip()
    if not abstract:
        fetched, fsrc = "", ""
        if doi and network:
            res = _doi(doi)
            if not res.get("_error") and (res.get("abstract") or "").strip():
                fetched = res["abstract"].strip()
                fsrc = res.get("abstract_source") or res.get("_source") or "CrossRef"
            if not fetched:
                fetched = _fetch_openalex_abstract(doi)
                fsrc = "OpenAlex" if fetched else ""
            if not fetched:   # v1.8.54
                fetched = _fetch_s2_abstract(doi)
                fsrc = "Semantic Scholar" if fetched else ""
        if ann and not _ai_like(ann):
            if fetched and _text_similarity(ann, fetched) >= 0.8:
                add("abstract", "set", ann, f"rule: {fsrc} abstract stored as AI annotation", True,
                    f"This text matches the abstract at {fsrc}. An older import stored it in the AI annotation "
                    "section, where the library check never looks. Copying it to Abstract lets the council use it "
                    "(the annotation stays as it is).", abstract_source=fsrc)
            elif fetched:
                add("abstract", "set", fetched, fsrc, True,
                    f"Abstract from {fsrc}. (The AI annotation on this ref does not match it, so it is left alone.)",
                    abstract_source=fsrc)
            else:
                add("abstract", "set", ann, "rule: annotation might be the publisher abstract", False,
                    "Check first: is this the publisher's abstract, or a model's annotation? Tick only if it is the "
                    "abstract; it will be labelled as copied from the annotation.", abstract_source="copied from annotation")
        elif fetched:
            add("abstract", "set", fetched, fsrc, True, f"Abstract from {fsrc}.", abstract_source=fsrc)
        if not fetched and doi and network:
            tldr = _fetch_s2_tldr(doi)
            if tldr:
                add("abstract", "set", tldr, "Semantic Scholar TLDR (model-generated)", False,
                    "No publisher abstract found. Semantic Scholar's TLDR is a one-sentence summary written by a "
                    "model, not by the authors: if you tick it, it is labelled as model text.",
                    abstract_source="Semantic Scholar TLDR (model-generated)")
        if not fetched and not ann and (doi or network):
            add("abstract", "info", note="No abstract found" + (" at CrossRef, OpenAlex or Semantic Scholar" if doi and network else "")
                + ". Paste the publisher's abstract in Edit, or add a line of your own notes (the strongest grounding).")
    # v1.8.36: Argument Connection is retired. Its text moves to Your Notes or Imported notes, the researcher's pick,
    # one ref at a time; neither is ticked. Text appends at apply time, so a
    # note typed after Fix ran is kept.
    _ac = (ref.get("argument_connection") or "").strip()
    if _ac:
        _blk = "Argument connection (older field):\n" + _ac
        add("user_notes", "set", _blk, "rule: Argument Connection retired", False,
            "Your words? Move them to Your Notes (added after what is there now).", group="argconn")
        props[-1].update(append=True, clear={"argument_connection": "<!-- retired in v1.8.36; text moved to Your Notes -->"})
        add("imported_notes", "set", _imported_block(_ac, "Argument Connection (older field)"),
            "rule: Argument Connection retired", False,
            "Came in with an import (RIS notes landed here until v1.8.36)? Move it to Imported notes.", group="argconn")
        props[-1].update(append=True, clear={"argument_connection": "<!-- retired in v1.8.36; text moved to Imported notes -->"})
    # v1.8.37: model text pasted into Abstract moves to Your Notes, prefix
    # kept, as one block (a blank line would end the block and turn the rest
    # into the researcher's own words). Two alternatives, neither ticked.
    _keep, _pm = _abstract_parts(ref.get("abstract"))
    if _pm:
        _one = lambda t: re.sub(r"\n[ \t]*\n+", "\n", t.strip())
        _paras = [x.strip() for x in re.split(r"\n[ \t]*\n", _pm) if x.strip()]
        _body = [x for x in _paras if _ABS_PASTED.sub("", x, count=1).strip()]
        _src = "rule: model text in Abstract"
        if len(_body) > 1 and not _ABS_PASTED.match(_paras[-1]):
            add("user_notes", "set", _one("\n".join(_paras[:-1])), _src, False,
                "Tick this if the last paragraph is the publisher's abstract: it stays in Abstract, the model text above it moves.",
                group="absmodel")
            props[-1].update(append=True, clear={"abstract": (_keep + "\n\n" + _paras[-1]).strip()}, was=(ref.get("abstract") or "").strip())
        add("user_notes", "set", _one(_pm), _src, False,
            "Tick this if all of it is model text. Fix can then look for the publisher's abstract.", group="absmodel")
        props[-1].update(append=True, clear={"abstract": _keep or "<!-- Machine-fetched abstract — use Enrich from Index to populate -->"},
                         was=(ref.get("abstract") or "").strip())
    # v1.8.36: import text earlier versions hid behind a comment
    _hn = (ref.get("_hidden_note") or "").strip()
    if _hn:
        add("imported_notes", "set", _imported_block(_clean_imported_note(_hn) or _hn, "BibTeX note (hidden until v1.8.36)"),
            "rule: hidden imported note", True,
            "A BibTeX note field from an import, stored out of sight in Your Notes. Moves it to Imported notes.")
        props[-1].update(append=True, clear={"user_notes": "<!-- Your own critical reading of this source -->"})
    _ha = (ref.get("_hidden_annote") or "").strip()
    if _ha:
        add("imported_notes", "set", _imported_block(_ha, "BibTeX annote (hidden until v1.8.36)"),
            "rule: hidden imported note", False,
            "A BibTeX annote field from an import, stored out of sight in Annotation (often a reference manager's notes). "
            "If they are your words, copy them to Your Notes by hand.", group="hidden_annote")
        props[-1].update(append=True, clear={"annotation": "<!-- AI annotation — run Generate to populate -->"})
    seen, out = set(), []
    for p in props:
        k = (p["field"], p["kind"], p["proposed"]) if p["kind"] in ("action", "info") and p["field"] != "_library" else p["id"]
        if k not in seen:
            seen.add(k)
            out.append(p)
    return real(out)


# ── Holding pen storage ──────────────────────────────────────────────────────

def _pen_path(ref_filename: str):
    if not ref_filename or "/" in ref_filename or "\\" in ref_filename or ".." in ref_filename or not ref_filename.endswith(".md"):
        return None
    p = (PEN_DIR / (ref_filename[:-3] + ".json")).resolve()
    return p if PEN_DIR.resolve() in p.parents else None


def _pen_load(ref_filename: str) -> dict:
    p = _pen_path(ref_filename)
    if p and p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"ref": ref_filename, "proposals": [], "rejected": []}


def _pen_save(entry: dict):
    p = _pen_path(entry.get("ref", ""))
    if not p:
        return
    if not entry.get("proposals") and not entry.get("rejected"):
        p.unlink(missing_ok=True)
        return
    entry["updated_at"] = datetime.now(timezone.utc).isoformat()
    p.write_text(json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")


def _fix_ref(ref: dict, vocab: set = None) -> dict:
    """Run fixers for one ref and store the result in the pen (writes the pen only)."""
    entry = _pen_load(ref["_filename"])
    rejected = {(x.get("field"), x.get("proposed")) for x in entry.get("rejected", [])}
    props = [p for p in _run_fixers(ref, vocab) if (p["field"], p["proposed"]) not in rejected or p["kind"] in ("action", "info")]
    entry.update({"ref": ref["_filename"], "proposals": props,
                  "title": ref.get("title", ""), "authors": ref.get("authors", ""), "year": str(ref.get("year") or "")})
    _pen_save(entry)
    return entry


def _still_open(ref: dict, p: dict) -> bool:
    """v1.8.56: a proposal made for a value that has changed since is settled."""
    if p.get("source") == "rule: APA sentence case":
        return False
    f, flat = str(p.get("field") or ""), lambda v: re.sub(r"\s+", " ", str(v or "")).strip()
    if p.get("kind") in ("set", "choose", "pick") and f and not f.startswith("_") and f in ref:
        now = flat(ref.get(f))
        return now == flat(p.get("current")) and not (p["kind"] == "set" and p.get("proposed") and now == flat(p["proposed"]) and not p.get("also") and not p.get("append"))
    if p.get("kind") in ("set", "choose", "pick") and f and not f.startswith("_"):
        return not flat(p.get("current"))   # the field is gone: open only if it was blank then
    if p.get("kind") == "action":
        return not {"find_doi": _norm_doi(str(ref.get("url_doi") or "")), "find_isbn": ref.get("isbn")}.get(str(p.get("proposed")))
    return True


def _pending(entry: dict) -> int:
    return sum(1 for p in entry.get("proposals", []) if p.get("kind") in ("set", "choose", "pick"))


@app.route("/api/fix/<ref_filename>", methods=["POST"])
def fix_ref(ref_filename):
    """Run the fixers for one ref. Writes proposals to the pen, never the ref."""
    if not _pen_path(ref_filename):
        return jsonify({"error": "Invalid filename"}), 400
    ref = next((r for r in read_all_references() if r.get("_filename") == ref_filename), None)
    if ref is None:
        return jsonify({"error": "Reference not found"}), 404
    return jsonify(_fix_ref(ref))


@app.route("/api/pen", methods=["GET"])
def pen_list():
    items, refs = [], None
    for p in sorted(PEN_DIR.glob("*.json")):
        try:
            e = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not e.get("proposals"):
            continue
        if refs is None:
            refs = {r["_filename"]: r for r in read_all_references()}
        if e.get("ref", "") not in refs:
            continue
        e["proposals"] = [q for q in e["proposals"] if _still_open(refs[e["ref"]], q)]
        if _pending(e):
            e["pending"] = _pending(e)
            items.append(e)
    items.sort(key=lambda e: (-e["pending"], e.get("title", "").lower()))
    return jsonify({"items": items, "count": sum(e["pending"] for e in items), "refs": len(items)})


@app.route("/api/pen/apply", methods=["POST"])
def pen_apply():
    """Apply the proposals the researcher ticked. The only write path from Fix.

    Body: {ref, accept: [{id, values?: [..]}]}. Changes are grouped by source
    and saved through update_reference, so validation and edit history are
    the same as the edit panel, with "(Fix: <source>)" on each history line.
    """
    data = request.json or {}
    ref_filename = data.get("ref", "")
    if not _pen_path(ref_filename) or not (REFERENCES_DIR / ref_filename).exists():
        return jsonify({"error": "Reference not found"}), 404
    entry = _pen_load(ref_filename)
    by_id = {p["id"]: p for p in entry.get("proposals", [])}
    groups, fields_seen, applied = {}, set(), []
    _now = None   # v1.8.36: the ref as it is now, for proposals that append
    _appends = {}  # field -> value built so far by appending proposals
    _cleared = set()  # fields only emptied by a move (an append to them wins)
    for a in data.get("accept") or []:
        p = by_id.get(a.get("id"))
        if not p or p["kind"] not in ("set", "choose", "pick"):
            continue
        if p["field"] in fields_seen and not (p.get("append") and (p["field"] in _appends or p["field"] in _cleared)):
            return jsonify({"error": f"two changes to {p['field']} ticked; untick one"}), 409
        if p.get("group") and p["group"] in fields_seen:
            return jsonify({"error": "two answers to the same question are picked. Keep one of them"}), 409
        fields_seen.add(p["field"])
        if p.get("group"):
            fields_seen.add(p["group"])
        if p["kind"] == "set":
            val = p["proposed"]
            if p.get("append"):
                if _now is None:
                    _now = next((r for r in read_all_references() if r.get("_filename") == ref_filename), {}) or {}
                if p.get("was") is not None and str(_now.get("abstract") or "").strip() != p["was"]:
                    return jsonify({"error": "The abstract has changed since Fix ran. Run Fix again on this reference."}), 409
                cur = _appends.get(p["field"], str(_now.get(p["field"]) or "").strip())
                val = cur if val.strip() in cur else (cur + "\n\n" + val.strip()).strip()
                _appends[p["field"]] = val
                for _g in groups.values():   # an earlier append to the same field is superseded
                    _g.pop(p["field"], None)
            for _cf in (p.get("clear") or {}):
                if _cf in _appends:
                    continue
                if _cf in fields_seen and _cf not in _cleared:
                    return jsonify({"error": f"two changes to {_cf} ticked; untick one"}), 409
                fields_seen.add(_cf)
                _cleared.add(_cf)
        elif p["kind"] == "choose":
            allowed = {c["value"] for c in p["candidates"]}
            vals = [v for v in (a.get("values") or []) if v in allowed]
            if not vals:
                continue
            val = ", ".join(vals)
        else:
            val = (a.get("values") or [""])[0]
            if val not in p["candidates"]:
                continue
        g = groups.setdefault(p["source"], {"_source": p["source"]})
        g[p["field"]] = val
        if p["field"] == "cite_key" and (p.get("also") or {}).get("keep_old_key"):
            g["_keep_old_key"] = True   # v1.8.46
        _oy = str((p.get("also") or {}).get("original_year") or "")   # v1.8.39: a reprint's two years go together
        if p["field"] == "year" and re.fullmatch(r"\d{4}", _oy):
            if "original_year" in fields_seen:
                return jsonify({"error": "two changes to original_year ticked; untick one"}), 409
            fields_seen.add("original_year")
            g["original_year"] = _oy
        for _cf, _cv in (p.get("clear") or {}).items():
            if _cf in ("argument_connection", "user_notes", "annotation") and str(_cv).startswith("<!--") \
                    and _cf not in _appends:
                g[_cf] = _cv
            elif _cf == "abstract":   # v1.8.37: the text that stays (server-stored, checked against `was`)
                g[_cf] = _cv
        if p["field"] == "keywords" and p.get("keywords_source"):
            g["_keywords_source"] = p["keywords_source"]
        if p["field"] == "abstract" and p.get("abstract_source"):
            g["abstract_source"] = p["abstract_source"]
        applied.append(p["id"])
    if not groups:
        return jsonify({"error": "nothing ticked"}), 400
    for payload in groups.values():
        with app.test_request_context(json=payload):
            resp = update_reference(ref_filename)
        code = resp[1] if isinstance(resp, tuple) else 200
        if code != 200:
            return jsonify({"error": "save failed", "detail": (resp[0] if isinstance(resp, tuple) else resp).get_json()}), code
    # v1.8.24 patch: check the
    # write instead of trusting it. Each applied field is re-read; a field
    # that did not end up with the new value is reported, not hidden.
    after = next((r for r in read_all_references() if r.get("_filename") == ref_filename), {}) or {}
    unchanged = []
    for g in groups.values():
        for f, v in g.items():
            if f.startswith("_"):
                continue
            want, got = str(v or "").strip(), str(after.get(f, "") or "").strip()
            if f == "keywords":
                want = normalise_keywords(want)
            if f == "isbn":
                want = _norm_isbn(want) or want
            if f in ("annotation", "abstract") and not want:
                continue
            if want.startswith("<!--"):   # v1.8.36: a cleared section reads back as empty
                want = ""
            if want != got:
                unchanged.append({"field": f, "wanted": want[:120], "stored": got[:120]})
    # Alternatives for one issue (year mismatch: change the year OR keep it)
    # leave together: applying one drops the others.
    done_groups = {p.get("group") for p in entry["proposals"] if p["id"] in applied and p.get("group")}
    entry["proposals"] = [p for p in entry["proposals"] if p["id"] not in applied and not (p.get("group") and p["group"] in done_groups)]
    _pen_save(entry)
    return jsonify({"status": "applied" if not unchanged else "partly", "applied": applied,
                    "unchanged": unchanged, "remaining": _pending(entry)})


@app.route("/api/pen/reject", methods=["POST"])
def pen_reject():
    """Drop proposals; remembered so the same change is not offered again."""
    data = request.json or {}
    ref_filename = data.get("ref", "")
    if not _pen_path(ref_filename):
        return jsonify({"error": "Invalid filename"}), 400
    entry = _pen_load(ref_filename)
    ids = set(data.get("ids") or [])
    for p in entry.get("proposals", []):
        if p["id"] in ids and p["kind"] in ("set", "choose", "pick"):
            entry.setdefault("rejected", []).append({"field": p["field"], "proposed": p["proposed"],
                                                     "at": datetime.now(timezone.utc).isoformat()})
    entry["proposals"] = [p for p in entry.get("proposals", []) if p["id"] not in ids]
    _pen_save(entry)
    return jsonify({"status": "rejected", "remaining": _pending(entry)})


_fix_batch = {"running": False, "done": 0, "total": 0, "errors": [], "started_at": "", "finished_at": ""}


def _fix_batch_worker(files: list):
    import time as _t
    try:
        refs = {r["_filename"]: r for r in read_all_references()}
        vocab = _library_vocab()
        for f in files:
            r = refs.get(f)
            if r is not None:
                try:
                    _fix_ref(r, vocab)
                except Exception as e:
                    _fix_batch["errors"].append(f"{f}: {e}")
                _t.sleep(0.15)   # polite to OpenAlex / CrossRef / Open Library
            _fix_batch["done"] += 1
    finally:
        _fix_batch["running"] = False
        _fix_batch["finished_at"] = datetime.now(timezone.utc).isoformat()


@app.route("/api/fix/batch", methods=["POST", "GET"])
def fix_batch():
    """POST {files}: run fixers over many refs in the background (pen only).
    GET: progress."""
    if request.method == "GET":
        return jsonify(_fix_batch)
    if _fix_batch["running"]:
        return jsonify({"error": "a batch is already running", **_fix_batch}), 409
    files = [f for f in (request.json or {}).get("files") or [] if _pen_path(f)][:500]
    if not files:
        return jsonify({"error": "no refs"}), 400
    _fix_batch.update({"running": True, "done": 0, "total": len(files), "errors": [],
                       "started_at": datetime.now(timezone.utc).isoformat(), "finished_at": ""})
    threading.Thread(target=_fix_batch_worker, args=(files,), name="marginalia-fix", daemon=True).start()
    return jsonify(_fix_batch)


# ─── Is this DOI for this work? (v1.8.44) ─────────────────────────────────────
# A DOI that belongs to another paper used to fill blanks from that paper. The
# title, authors and year are compared first; the researcher decides. What each
# DOI is registered for is kept in canonical/profile, so the audit can list
# mismatches without looking them up again. seeds: doi-check
_DOI_REC_FIELDS = ("title", "subtitle", "authors", "editors", "year", "source_type", "journal", "volume", "issue", "pages", "publisher",
                   "isbn", "article_number", "event_title", "event_place", "event_date", "author_orcids", "abstract")
_DOI_STORE_LOCK = threading.Lock()
_DOI_CHECK = {"running": False, "done": 0, "total": 0}
_DOI_CHECK_LOCK = threading.Lock()
_TITLE_SMALL = {"a", "an", "and", "the", "of", "in", "on", "for", "to", "with", "as", "from", "by", "at", "or", "is"}
_NO_AUTHOR_RE = re.compile(r"\b(tbc|tbd|unknown|anon|anonymous|n\.?d)\b", re.I)


_DOI_REC_MEMO = {"at": None, "recs": {}}


def _doi_records() -> dict:
    """What the DOIs are registered for. Read again only when the file changed."""
    p = PROFILE_DIR / "doi_records.json"
    try:
        st = p.stat()
        at = (str(p), st.st_mtime_ns, st.st_size)
        if _DOI_REC_MEMO["at"] != at:
            d = json.loads(p.read_text(encoding="utf-8"))
            _DOI_REC_MEMO.update(recs=d if isinstance(d, dict) else {}, at=at)
        return dict(_DOI_REC_MEMO["recs"])
    except (OSError, ValueError):
        return {}


def _doi_remember(new: dict):
    """Keep what DOIs are registered for: {doi: record or {"error"}}."""
    with _DOI_STORE_LOCK:
        have = _doi_records()
        for doi, r in new.items():
            have[doi] = {"error": str(r["_error"])[:300]} if r.get("_error") else \
                {k: str(r.get(k) or "")[:4000 if k == "abstract" else 600] for k in _DOI_REC_FIELDS if r.get(k)}
        _write_whole(PROFILE_DIR / "doi_records.json", json.dumps(have, ensure_ascii=False, indent=0).encode("utf-8"))


def _plain_words(t: str) -> list:
    t = "".join(c for c in _ud.normalize("NFKD", re.sub(r"<[^>]+>", " ", str(t or ""))) if not _ud.combining(c)).lower()
    return re.findall(r"\w+", re.sub(r"['\u2019]", "", t))


def _same_work_title(a: str, b: str) -> bool:
    """The same title, allowing for a missing subtitle, case, accents and small
    differences in wording."""
    def words(t):
        w = _plain_words(t)
        return [x for x in w if x not in _TITLE_SMALL] or w
    m = _PASTED_CITE_RE.match((a or "").strip())
    a = m.group("title") if m and m.group("title") else a
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return True
    ma, mb = words(re.split(r"[:?.\u2014\u2013]", a or "")[0]), words(re.split(r"[:?.\u2014\u2013]", b or "")[0])
    if wa == wb or (len(ma) > 1 and (ma == mb or ma == wb)) or (len(mb) > 1 and mb == wa) or (len(wa) == 1 and wa == mb) or (len(wb) == 1 and wb == ma):
        return True
    small = min(len(set(wa)), len(set(wb)))
    if small >= 3 and len(set(wa) & set(wb)) / small >= 0.7:
        return True
    return _text_similarity(" ".join(wa), " ".join(wb)) >= 0.8


def _doi_why(ref: dict, rec: dict) -> list:
    """What does not fit between a reference and the work its DOI is registered
    for: any of "title", "author", "year". Empty: the same work."""
    why = []
    ours, theirs = str(ref.get("title") or ""), str(rec.get("title") or "")
    t, rt = str(ref.get("source_type") or "").lower(), str(rec.get("source_type") or "").lower()
    whole_book = t == "chapter" and rt == "book" and str(ref.get("journal") or "").strip() and _same_work_title(ref["journal"], theirs)
    if ours and theirs and not whole_book and not _same_work_title(ours, theirs):
        why.append("title")
    names = [_split_authors(str(rec.get(k) or "")) for k in ("authors", "editors")]
    names = [_plain_words(_institution_name(n) if n.startswith("{") else n.split(",")[0]) for l in names for n in l]
    mine = str(ref.get("authors") or "") + " " + str(ref.get("editors") or "")
    if mine.strip() and not _NO_AUTHOR_RE.search(mine) and any(names):
        have = set(_plain_words(mine))
        if not any(n and set(n) <= have for n in names):
            why.append("author")
    y, ry = str(ref.get("year") or "")[:4], str(rec.get("year") or "")[:4]
    # A book keeps its DOI through reissues, so its year proves nothing.
    if "book" not in (t, rt) and y.isdigit() and ry.isdigit() and abs(int(y) - int(ry)) >= 3 and str(ref.get("original_year") or "")[:4] != ry:
        why.append("year")
    return why


def _year_off(ref: dict, rec: dict) -> bool:
    """v1.8.53: the years differ at all. _doi_why ignores one or two years and
    books, because that doesn't make it another work; but Enrich used to skip
    such a year without a word. It now asks. The audit still ignores it."""
    y, ry = str(ref.get("year") or "").strip()[:4], str(rec.get("year") or "").strip()[:4]
    return ry.isdigit() and bool(y) and y != ry and str(ref.get("original_year") or "").strip()[:4] != ry   # "n.d." differs too (v1.8.56)


def _full_title(rec: dict) -> str:
    t, sub = str(rec.get("title") or "").strip(), str(rec.get("subtitle") or "").strip()
    return t if not t or not sub or " ".join(_plain_words(sub)) in " ".join(_plain_words(t)) else t + (" " if t[-1:] in "?!:" else ": ") + sub


def _title_off(ref: dict, rec: dict) -> bool:
    """v1.8.56: the same work, but the record's title has words yours doesn't
    (a subtitle, mostly). Enrich used to leave that without a word."""
    w = lambda t: [x for x in _plain_words(str(t or "").replace("&", " and "))]
    ours, full = w(ref.get("title")), w(_full_title(rec))
    if not ours or not full or str(ref.get("source_type") or "").lower() == "chapter" and str(rec.get("source_type") or "") == "book":
        return False
    return ours != full and ours[:len(full)] != full


def _small_why(ref: dict, rec: dict) -> list:
    """Same work, different details: what Enrich asks about."""
    return [k for k, off in (("title", _title_off(ref, rec)), ("year", _year_off(ref, rec))) if off]


def _differs_note(ref: dict, rec: dict) -> list:
    """[(field, yours, theirs)] that Enrich leaves as yours and says so."""
    flat = lambda v: " ".join(x for x in _plain_words(str(v or "").replace("&", " and ")) if x != "the")
    return [f for f in ("journal", "volume", "issue", "pages", "publisher", "editors", "isbn") if flat(ref.get(f)) and flat(rec.get(f)) and
            ((_isbn13(ref[f]) or flat(ref[f])) != (_isbn13(rec[f]) or flat(rec[f])) if f == "isbn" else flat(ref[f]) != flat(rec[f]))]


def _doi_is_ok(ref: dict, doi: str) -> bool:
    """The researcher has said this DOI is right, whatever the record says."""
    return bool(doi) and _norm_doi(str(ref.get("doi_ok") or "")) == doi


def _doi_theirs(rec: dict) -> str:
    who = "; ".join(_split_authors(rec.get("authors") or rec.get("editors") or "")[:3])
    return "\u201c" + str(rec.get("title") or "no title") + "\u201d (" + ", ".join(x for x in (who, str(rec.get("year") or "")) if x) + ")"


_VERSION_FIELDS = ("title", "authors", "year", "source_type", "journal", "volume", "issue", "pages", "article_number",
                   "publisher", "isbn", "editors", "event_title", "event_place", "event_date", "edition", "chapter_number", "publisher_place", "translator", "oclc", "original_year")


def _doi_version_plan(ref: dict, rec: dict) -> list:
    """v1.8.46: what "use the DOI's version" would change, one row per field:
    replaced, filled in, or emptied because it belongs to the version you had.
    A key that named the old year or author gets a new one; the old key goes on
    working. Notes, keywords and connections are never in it."""
    flat = lambda v: re.sub(r"[\s\u2013\u2014-]+", " ", str(v or "")).strip().casefold()
    plain = lambda v: re.sub(r"\s+", " ", re.sub(r"</?[a-zA-Z][^<>]{0,80}>", "", str(v or ""))).strip()
    new = {f: plain(rec.get(f)) for f in _VERSION_FIELDS if f != "original_year"}
    new["title"] = plain(_full_title(rec))
    for f in ("authors", "editors"):
        new[f] = _normalise_author_tokens(new[f]) if new[f] else ""
    kind, ours = new["source_type"], str(ref.get("source_type") or "").strip()
    if kind in ("", "other") or ours.lower().startswith(kind):
        new["source_type"] = ours
    _a, _b = str(ref.get("year") or "")[:4], new["year"][:4]
    # a year or two apart is the same version (online first, then print): nothing of yours is emptied
    other = new["source_type"] != ours or bool(_b and flat(new["year"]) != flat(ref.get("year")) and not (_a.isdigit() and _b.isdigit() and abs(int(_a) - int(_b)) < 3))
    rows = []
    for f in _VERSION_FIELDS:
        old, val = str(ref.get(f) or "").strip(), new.get(f, "")
        if f == "original_year":   # only makes sense beside a later year
            if old and old[:4] == (new["year"] or str(ref.get("year") or ""))[:4]:
                rows.append({"field": f, "old": old, "new": "", "tick": True, "note": "the same as the year"})
            continue
        if flat(old) == flat(val) or (not val and f in ("title", "authors", "year", "source_type")):
            continue
        row = {"field": f, "old": old, "new": val, "tick": True, "note": ""}
        if not val:
            row["tick"], row["note"] = other, "from the version you had; the DOI's record has none"
        elif f == "title" and flat(old).startswith(flat(val)) and flat(old)[len(flat(val)):].lstrip().startswith(":"):
            row["tick"], row["note"] = False, "yours has a subtitle the DOI's record leaves out"
        elif f == "title" and val.isupper() and not old.isupper():
            row["tick"], row["note"] = False, "the DOI's record is all capitals"
        elif f == "isbn" and old and not other:
            row["tick"], row["note"] = False, "print and ebook each have their own; keep the one you read"
        rows.append(row)
    key = _rekey(ref, {r["field"]: r["new"] for r in rows if r["tick"]})
    if key:
        rows.append({"field": "cite_key", "old": _export_cite_key(ref)[0], "new": key, "tick": True, "note": "the old key keeps working"})
    return rows


def _doi_payload(ref: dict, rec: dict, doi: str, src_re: str = r"crossref|openalex|doi\.org") -> dict:
    """Both works side by side, and which of the reference's fields hold the
    other work's values."""
    def flat(v):
        return re.sub(r"[\s\u2013\u2014-]+", " ", str(v or "")).strip().casefold()
    took = []
    for f in ("journal", "volume", "issue", "pages", "publisher", "isbn", "editors", "article_number", "event_title", "event_place", "event_date", "author_orcids"):
        v = str(ref.get(f) or "").strip()
        if v and flat(v) == flat(rec.get(f)):
            took.append({"field": f, "value": v, "tick": True, "note": "the same as the other work"})
    src = lambda k: re.match(src_re, str(ref.get(k) or ""), re.I)
    ab = str(ref.get("abstract") or "").strip()
    if ab and (src("abstract_source") or (rec.get("abstract") and _text_similarity(ab, rec["abstract"]) >= 0.8)):
        same = bool(rec.get("abstract")) and _text_similarity(ab, rec["abstract"]) >= 0.8
        took.append({"field": "abstract", "value": ab[:400], "tick": same, "note": "the other work\u2019s abstract" if same else "fetched with a DOI; read it to see which work it describes"})
    if str(ref.get("keywords") or "").strip() and src("keywords_source"):
        took.append({"field": "keywords", "value": str(ref["keywords"]), "tick": False, "note": "fetched with a DOI; tick if they are about the other work"})
    g = lambda r: {k: str(r.get(k) or "") for k in ("title", "authors", "editors", "year", "journal", "source_type", "publisher")}
    return {"doi": doi, "why": _doi_why(ref, rec), "ok": _doi_is_ok(ref, doi), "yours": g(ref), "theirs": dict(g(rec), title=_full_title(rec)), "took": took,
            "plan": _doi_version_plan(ref, rec), "pdf": bool(str(ref.get("pdf_file") or "").strip()), "passages": len(ref.get("source_passages") or [])}


def _doi_type_note(ref: dict, rec: dict) -> str:
    """"book" when the DOI's record and the reference disagree about a kind that prints differently."""
    t, rt = str(ref.get("source_type") or "").lower(), str(rec.get("source_type") or "").lower()
    kinds = {"journal", "book", "chapter", "conference"}
    return rt if t in kinds and rt in kinds and t != rt and {t, rt} != {"chapter", "book"} and {t, rt} != {"journal", "conference"} else ""


def _doi_audit(refs: list) -> dict:
    """{file: issues} from the DOI records already looked up."""
    recs, out = _doi_records(), {}
    for r in refs:
        doi = _norm_doi(r.get("url_doi") or "")
        rec = recs.get(doi) if doi else None
        if not rec or _doi_is_ok(r, doi):
            continue
        if rec.get("error"):
            if "not registered anywhere" in rec["error"]:
                out[r["_filename"]] = [{"field": "url_doi", "severity": "warning", "reason": "this DOI is not registered anywhere; probably mistyped"}]
            continue
        why = _doi_why(r, rec)
        if why:
            out[r["_filename"]] = [{"field": "url_doi", "severity": "warning", "doi_why": why,
                                    "reason": f"the DOI may be for another work ({', '.join(why)} differ{'s' if len(why) == 1 else ''}): {_doi_theirs(rec)}"}]
        elif _doi_type_note(r, rec):
            out[r["_filename"]] = [{"field": "source_type", "severity": "warning",
                                    "reason": f"review: the DOI's record says {_doi_type_note(r, rec)}, yours says {r.get('source_type')}"}]
    return out


def _doi_check_worker(dois: list):
    try:
        batch = {}
        for d in dois:
            try:
                batch[d] = lookup_doi(d)
            except Exception as e:
                batch[d] = {"_error": str(e)}
            _DOI_CHECK["done"] += 1
            if len(batch) >= 10:
                _doi_remember(batch); batch = {}
            time.sleep(0.15)   # polite to CrossRef
        if batch:
            _doi_remember(batch)
    except Exception as e:
        logging.warning(f"DOI check stopped: {e}")
    finally:
        _DOI_CHECK["running"] = False


def _doi_check_start(refs: list, again: bool = False, new_only: bool = False) -> bool:
    """Look up, in the background, the DOIs not looked up yet."""
    with _DOI_CHECK_LOCK:
        if _DOI_CHECK["running"]:
            return False
        have = set() if again else {k for k, v in _doi_records().items() if new_only or not v.get("error")}
        todo = [d for d in dict.fromkeys(_norm_doi(r.get("url_doi") or "") for r in refs) if d and d not in have]
        _DOI_CHECK.update({"running": bool(todo), "done": 0, "total": len(todo)})
        if todo:
            threading.Thread(target=_doi_check_worker, args=(todo,), name="marginalia-doi", daemon=True).start()
        return True


@app.route("/api/doi-check", methods=["GET", "POST"])
def doi_check_all():
    """POST: look up every stored DOI in the background. GET: progress and the
    ones that may be for another work. Changes no reference."""
    refs = read_all_references()
    _b = request.get_json(silent=True)
    _b = _b if isinstance(_b, dict) else {}
    if request.method == "POST" and not _doi_check_start(refs, bool(_b.get("again")), bool(_b.get("new_only"))):
        return jsonify({"error": "already running", **_DOI_CHECK}), 409
    recs, bad = _doi_records(), _doi_audit(refs)
    dois = [_norm_doi(r.get("url_doi") or "") for r in refs]
    return jsonify({**_DOI_CHECK, "dois": sum(1 for d in dois if d), "unseen": len({d for d in dois if d and d not in recs}), "known": sum(1 for d in dois if d and not (recs.get(d) or {"error": 1}).get("error")),
                    "failed": sum(1 for d in dois if d and "not registered" not in (recs.get(d) or {}).get("error", "not registered")),
                    "found": [{"file": r["_filename"], "label": _ref_label(r), "reason": bad[r["_filename"]][0]["reason"], "wrong": bool(bad[r["_filename"]][0].get("doi_why"))}
                              for r in refs if r["_filename"] in bad]})


@app.route("/api/doi-compare", methods=["POST"])
def doi_compare():
    """A DOI as typed against the title, authors and year as typed. Saves nothing."""
    d = request.get_json(silent=True)
    d = d if isinstance(d, dict) else {}
    doi = _norm_doi(str(d.get("doi") or ""))
    if not doi:
        return jsonify({"error": "not a DOI"}), 400
    rec = lookup_doi(doi)
    if rec.get("_error"):
        return jsonify({"error": rec["_error"]}), 502
    return jsonify({"why": _doi_why({k: str(v or "") for k, v in d.items()}, rec), "theirs": _doi_theirs(rec)})


@app.route("/api/references/<ref_filename>/doi-check", methods=["GET", "POST"])
def doi_check_ref(ref_filename):
    """GET: this reference beside the work its DOI is registered for. POST
    {action: "ok"}: the DOI is right. POST {action: "clear", fields}: take the
    wrong DOI out, with the fields chosen. POST {action: "use", fields, doi}:
    make this reference the version the DOI is for (v1.8.46). The values come
    from the DOI's record, never from the page."""
    ref = _ref_by_file(ref_filename)
    if ref is None:
        return jsonify({"error": "Reference not found"}), 404
    doi = _norm_doi(ref.get("url_doi") or "")
    if not doi:
        return jsonify({"error": "This reference has no DOI"}), 400
    if request.method == "GET":
        rec = _record_for(ref, lookup_doi(doi))
        _doi_remember({doi: rec})
        if rec.get("_error"):
            return jsonify({"error": rec["_error"]}), 502
        return jsonify(_doi_payload(ref, rec, doi))
    d = request.get_json(silent=True)
    d = d if isinstance(d, dict) else {}
    if d.get("action") == "ok":
        payload = {"doi_ok": doi, "_source": "researcher"}
    elif d.get("action") == "clear":
        allowed = {"journal", "volume", "issue", "pages", "publisher", "isbn", "editors", "article_number", "event_title", "event_place",
                   "event_date", "author_orcids", "abstract", "keywords"}
        fields = [f for f in (d.get("fields") if isinstance(d.get("fields"), list) else []) if isinstance(f, str) and f in allowed]
        payload = {"url_doi": "", "doi_ok": "", "_source": "wrong DOI", **{f: "" for f in fields}}
        if "abstract" in fields:   # an empty value is ignored; a comment counts as empty
            payload.update(abstract="<!-- cleared: it came with a wrong DOI -->", abstract_source="")
    elif d.get("action") == "use":
        if _norm_doi(str(d.get("doi") or "")) != doi:
            return jsonify({"error": "The DOI on this reference has changed since this window opened. Close it and try again"}), 409
        rec = _record_for(ref, lookup_doi(doi))
        if rec.get("_error"):
            return jsonify({"error": "Nothing was changed: " + rec["_error"]}), 502
        want = d.get("fields") if isinstance(d.get("fields"), list) else []
        take = {r["field"]: r["new"] for r in _doi_version_plan(ref, rec) if r["field"] in [f for f in want if isinstance(f, str)]}
        if not take:
            return jsonify({"error": "Nothing is ticked"}), 400
        take.pop("cite_key", None)   # worked out again from what was ticked
        if not take:
            return jsonify({"error": "Nothing is ticked"}), 400
        key = _rekey(ref, take) if "cite_key" in want else ""
        if key:
            take["cite_key"] = key
        payload = {**take, "_keep_old_key": bool(key), "doi_ok": doi, "doi_none": "", "_source": str(rec.get("_source") or "CrossRef")}
        if "authors" in take:
            payload["author_orcids"] = rec.get("author_orcids") or ""
        if "authors" in take or _only_editors(ref, rec):
            payload["authors_are_editors"] = str(rec.get("authors_are_editors") or "")
        # a key left as it is on purpose isn't a question any more
        if not key and take.get("year") and re.search(r"(?<!\d)(1[5-9]\d{2}|20\d{2})(?!\d)", _export_cite_key(ref)[0]) and take["year"] not in _export_cite_key(ref)[0]:
            payload["key_year_ok"] = "true"
        words = _abstract_and_keywords(ref, rec, doi, replace=("abstract",) if {"title", "author"} & set(_doi_why(ref, rec)) else ())
    else:
        return jsonify({"error": "Nothing to do"}), 400
    with app.test_request_context(json=payload):
        resp = update_reference(ref_filename)
    if isinstance(resp, tuple) and resp[1] != 200:
        return resp
    if d["action"] == "use":
        bad = _save_words(ref_filename, words)
        return bad or jsonify({"status": "saved", "updated": list(take) + words["done"], "notes": words["notes"]})
    return jsonify({"status": "saved", "cleared": [k for k in payload if payload[k] == "" and k != "doi_ok"] + (["abstract"] if "abstract" in payload else [])
                    if d["action"] == "clear" else []})


# ─── ERIC on a reference (v1.8.47) ────────────────────────────────────────────
def _eric_keywords(rec: dict) -> str:
    """ERIC's subject terms, without the ones that say little in this library."""
    broad, out = _too_broad_words(), []
    for t in normalise_keywords(rec.get("keywords") or "").split(","):
        t = t.strip()
        if t and t not in out and not _kw_broad_note(t, broad):
            out.append(t)
    return ", ".join(out[:12])


@app.route("/api/references/<ref_filename>/eric", methods=["GET", "POST"])
def ref_eric(ref_filename):
    """GET: records in ERIC that look like this reference. POST: as
    /enrich with kind "eric"."""
    ref = _ref_by_file(ref_filename)
    if ref is None:
        return jsonify({"error": "Reference not found"}), 404
    if request.method == "GET":
        title = re.sub(r'[^\w\s\'-]', " ", str(ref.get("title") or "")).strip()
        if len(title) < 4:
            return jsonify({"error": "This reference has no title to search for"}), 400
        main = re.sub(r'[^\w\s\'-]', " ", str(ref.get("title") or "").split(":")[0]).strip()
        who = _first_surname(ref.get("authors") or "")
        found = {}
        try:
            for q in (f'title:"{main if len(main.split()) > 2 else title}"', f"{title} {who}".strip()):
                for d in _eric_get(q[:300], 15):
                    r = _eric_rec(d)
                    if r["eric_id"]:
                        found.setdefault(r["eric_id"], r)
                if any(_same_work_title(ref["title"], r["title"]) for r in found.values()):
                    break
        except RuntimeError as e:
            return jsonify({"error": str(e)}), 502
        rank = lambda r: (not _same_work_title(ref["title"], r["title"]), -_text_similarity(ref["title"], r["title"]))
        return jsonify({"records": [{k: r[k] for k in ("eric_id", "title", "authors", "year", "journal", "publisher", "full_text", "peer_reviewed")}
                                    for r in sorted(found.values(), key=rank)[:8]]})
    d = request.get_json(silent=True)
    return _enrich_by(ref, "eric", d if isinstance(d, dict) else {})


# ─── Enrich from any identifier (v1.8.53) ─────────────────────────────────────
# One behaviour for ISBN, ERIC, OCLC, arXiv and PubMed, the same as for a DOI
# (Raj, Jan 1): blanks are filled; when the record and the reference disagree
# nothing is written and both are shown with yes / no / cancel.
# seeds: one-enrich
def _ol_name(n: str) -> str:
    """Open Library writes the first name first; the last word is taken as the surname."""
    n = re.sub(r"\s+", " ", str(n or "")).strip()
    return n if "," in n or " " not in n else n.rsplit(" ", 1)[1] + ", " + n.rsplit(" ", 1)[0]


def lookup_book(isbn: str = "", oclc: str = "") -> dict:
    """An edition on Open Library, in Marginalia's fields."""
    res = _ol_book_subjects(isbn, oclc)
    if res.get("error") or not res.get("edition"):
        e = str(res.get("error") or "")
        return {"_error": f"Open Library has no record for this {'ISBN' if isbn else 'OCLC number'}" if "404" in e or not e else e}
    ed, raw = res["edition"], res["edition"].get("_raw") or {}
    keys = [(x.get("key") or "") for x in raw.get("authors") or [] if isinstance(x, dict)]
    if not keys and re.match(r"^/works/OL\d{1,12}W$", res.get("work") or ""):
        try:
            keys = [((x.get("author") or {}).get("key") or "") for x in _ol_get(res["work"] + ".json").get("authors") or [] if isinstance(x, dict)]
        except Exception:
            keys = []
    names = []
    for k in keys[:6]:
        if re.match(r"^/authors/OL\d{1,12}A$", k):
            try:
                names.append(_ol_name(_ol_get(k + ".json").get("name")))
            except Exception:
                pass
    first = lambda v: str((v[0] if isinstance(v, list) and v else v) or "").strip()
    blurb = lambda r: str(r.get("value") or "") if isinstance(r, dict) else str(r or "")
    desc = blurb(raw.get("description"))
    if not desc.strip() and re.match(r"^/works/OL\d{1,12}W$", res.get("work") or ""):
        try:
            desc = blurb(_ol_get(res["work"] + ".json").get("description"))
        except Exception as e:
            _src_failed("Open Library", e)
    desc = re.split(r"\n\s*-{4,}|\(\[source\]|\[source\]\[", desc, flags=re.I)[0]   # what readers add under it
    desc = re.sub(r"\[([^\]]{1,200})\](?:\[\d+\]|\(https?://[^)\s]{1,300}\))", r"\1", strip_jats(desc) if "<" in desc else desc).strip()
    thirteen = next((i for i in (_isbn13(x) for x in (raw.get("isbn_13") or []) + (raw.get("isbn_10") or [])) if i), "")
    return {"title": ed.get("title") or "", "authors": "; ".join(n for n in names if n), "editors": ed.get("editors") or "", "year": ed.get("year") or "",
            "source_type": "book", "publisher": (res.get("publishers") or [""])[0], "publisher_place": first(raw.get("publish_places"))[:120],
            "edition": _norm_edition(raw.get("edition_name")), "isbn": _isbn13(isbn) or thirteen,
            "keywords": ", ".join(res.get("subjects") or []), "_kw_level": res.get("level") or "", "abstract": _decode_entities(desc), "abstract_source": "Open Library description" if desc else "", "url_doi": "", "doi": "", "_source": "Open Library"}


def lookup_arxiv(num: str) -> dict:
    bare = re.sub(r"v\d+$", "", num)
    rec = lookup_doi("10.48550/arXiv." + bare)
    if rec.get("_error"):
        return rec
    return dict(rec, source_type="preprint", journal="arXiv", volume="", issue="", pages="", publisher="", url_doi="10.48550/arXiv." + bare, doi="10.48550/arXiv." + bare, _source="arXiv")


def lookup_pubmed(num: str) -> dict:
    """PubMed or PubMed Central, by way of the article's DOI when it has one."""
    import urllib.request as _ur, urllib.parse as _up
    pmc = num.upper().startswith("PMC")
    n = re.sub(r"\D", "", num)
    try:
        q = _up.urlencode({"db": "pmc" if pmc else "pubmed", "id": n, "retmode": "json", "tool": "marginalia"})
        with _ur.urlopen(_ur.Request("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?" + q, headers={"User-Agent": f"Marginalia/{APP_VERSION}"}), timeout=15) as r:
            x = (json.loads(r.read(2_000_000)).get("result") or {}).get(n) or {}
    except Exception as e:
        return {"_error": f"PubMed didn't answer: {str(e)[:120]}"}
    if x.get("error") or not x.get("title"):
        return {"_error": f"PubMed has no record {num}"}
    doi = next((_norm_doi(str(i.get("value") or "")) for i in x.get("articleids") or [] if i.get("idtype") == "doi"), "")
    if doi:
        rec = lookup_doi(doi)
        if not rec.get("_error"):
            return dict(rec, url_doi=doi, doi=doi)
    who = "; ".join(re.sub(r"^(.+?)\s+([A-Z]{1,4})$", lambda m: m.group(1) + ", " + " ".join(c + "." for c in m.group(2)), str(p.get("name") or "")) for p in x.get("authors") or [])
    return {"title": _decode_entities(re.sub(r"<[^>]+>", "", x["title"])).rstrip("."), "authors": who, "year": str(x.get("pubdate") or "")[:4], "source_type": "journal",
            "journal": _decode_entities(x.get("fulljournalname") or x.get("source") or ""), "volume": str(x.get("volume") or ""), "issue": str(x.get("issue") or ""),
            "pages": str(x.get("pages") or ""), "url_doi": doi, "doi": doi, "_source": "PubMed"}


_ID_KINDS = {   # field it is stored in, its name, whose record it is, check, lookup, page
    "isbn":   ("isbn", "ISBN", "Open Library", lambda v: _isbn13(v) or _norm_isbn(v), lambda v: lookup_book(isbn=v), lambda v: "https://openlibrary.org/isbn/" + v),
    "oclc":   ("oclc", "OCLC number", "Open Library", _norm_oclc, lambda v: lookup_book(oclc=v), lambda v: "https://search.worldcat.org/title/" + v),
    "eric":   ("eric_id", "ERIC number", "ERIC", _eric_id, lambda v: lookup_eric(v), _eric_page),
    "arxiv":  ("", "arXiv link", "arXiv", lambda v: v if re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?", str(v or "")) else "", lambda v: lookup_arxiv(v), lambda v: "https://arxiv.org/abs/" + v),
    "pubmed": ("", "PubMed link", "PubMed", lambda v: str(v).upper() if re.fullmatch(r"(?:PMC)?\d{1,10}", str(v or ""), re.I) else "", lambda v: lookup_pubmed(v),
               lambda v: "https://pmc.ncbi.nlm.nih.gov/articles/" + v if v.startswith("PMC") else "https://pubmed.ncbi.nlm.nih.gov/" + v),
}


def _link_kind(raw) -> tuple:
    """(kind, number) for a link that names a record somewhere, else ("", "")."""
    c = _core_id({"url_doi": raw})
    kind = {"DOI": "doi", "ERIC": "eric", "OCLC": "oclc", "arXiv": "arxiv", "PubMed": "pubmed", "PubMed Central": "pubmed"}.get(c.get("kind"), "")
    if kind:
        return kind, c["value"]
    inside = _doi_in_link(raw)
    return ("doi", inside) if inside else ("", "")


def _book_why(ref: dict, rec: dict) -> list:
    """As _doi_why, for an edition. A chapter is compared by its book's title
    and editors. The year counts: an ISBN belongs to one printing."""
    chap = str(ref.get("source_type") or "").lower() == "chapter"
    mine = {"title": ref.get("journal") if chap else ref.get("title"), "source_type": "book", "year": "",
            "authors": "" if chap else ref.get("authors"), "editors": ref.get("editors")}
    why = _doi_why(mine, dict(rec, year=""))
    if chap and not rec.get("editors"):
        why = [w for w in why if w != "author"]   # only the book's authors are known
    y, ry = str(ref.get("year") or "")[:4], str(rec.get("year") or "")[:4]
    if y.isdigit() and ry.isdigit() and abs(int(y) - int(ry)) > 1 and str(ref.get("original_year") or "").strip()[:4] != ry:
        why.append("year")
    return why


def _book_plan(ref: dict, rec: dict, why: list) -> list:
    """What taking this edition's details would change. Names and titles that
    already say the same work stay as you wrote them."""
    kind = str(ref.get("source_type") or "").lower()
    chap, flat = kind == "chapter", lambda v: re.sub(r"[^\w]+", " ", str(v or "")).strip().casefold()
    other_work, other_year = bool({"title", "author"} & set(why)), "year" in why
    rows = []
    def row(f, new, tick=True, note=""):
        old = str(ref.get(f) or "").strip()
        if old != str(new or "").strip():
            rows.append({"field": f, "old": old, "new": str(new or "").strip(), "tick": tick, "note": note})
    tf = "journal" if chap else "title"
    if rec.get("title") and (not str(ref.get(tf) or "").strip() or "title" in why):
        row(tf, rec["title"])
    if rec.get("authors") and not chap and not str(ref.get("authors_are_editors") or "") == "true" and (not str(ref.get("authors") or "").strip() or "author" in why):
        row("authors", rec["authors"], note="check the order of the names")
    if rec.get("editors") and (chap or not str(ref.get("authors") or "").strip()) and (not str(ref.get("editors") or "").strip() or (chap and "author" in why)):
        row("editors", rec["editors"], note="check the order of the names")
    y = str(ref.get("year") or "").strip()
    if rec.get("year") and (not y or other_year):
        row("year", rec["year"])
        if y[:4].isdigit() and y[:4] < rec["year"] and not other_work and not str(ref.get("original_year") or "").strip():
            row("original_year", y[:4], note="the year you had: prints as " + y[:4] + "/" + rec["year"])
    if str(ref.get("original_year") or "").strip()[:4] == rec.get("year") and other_year:
        row("original_year", "", note="the same as the year")
    for f in ("publisher", "publisher_place", "edition"):
        old, new = str(ref.get(f) or "").strip(), str(rec.get(f) or "").strip()
        if new and not old:
            row(f, new)
        elif new and flat(new) not in flat(old) and flat(old) not in flat(new):
            row(f, new, other_work or other_year)
        elif old and not new and f != "publisher" and (other_work or other_year):
            row(f, "", note="from the edition you had")
    if not chap and (kind in ("", "other") or _doi_type_note(ref, rec)):
        row("source_type", "book")
        for f in ("journal", "volume", "issue", "pages"):
            if str(ref.get(f) or "").strip():
                row(f, "", note="not part of a book")
    key = _rekey(ref, {r["field"]: r["new"] for r in rows if r["tick"]}) if any(r["tick"] and r["old"] and r["field"] in ("year", "authors") for r in rows) else ""
    if key:
        rows.append({"field": "cite_key", "old": _export_cite_key(ref)[0], "new": key, "tick": True, "note": "the old key keeps working"})
    return rows


def _id_keywords(rec: dict, kind: str) -> str:
    """Subject terms for a blank keywords field, without the ones too broad
    here. Terms merged from every edition count only if the library uses them."""
    if kind in ("isbn", "oclc"):
        every = rec.get("_kw_level") == "edition"
        words = [x.strip() for x in str(rec.get("keywords") or "").split(",")]
        return normalise_keywords(", ".join([c["value"] for c in _kw_candidates(words, _library_vocab(), lambda v, il: il or every) if c["ticked"]][:12]))
    return _eric_keywords(rec) if kind == "eric" else ""


@app.route("/api/references/<ref_filename>/enrich", methods=["POST"])
def enrich_by_id(ref_filename):
    """POST {kind: isbn|oclc|eric|arxiv|pubmed, id, action, fields}. kind
    "link" reads the link on the reference and says what it is."""
    ref = _ref_by_file(ref_filename)
    if ref is None:
        return jsonify({"error": "Reference not found"}), 404
    d = request.get_json(silent=True)
    d = dict(d) if isinstance(d, dict) else {}
    if d.get("kind") == "link":
        kind, num = _link_kind(ref.get("url_doi"))
        if kind == "doi":
            return jsonify({"status": "doi", "doi": num})
        if not kind:
            c = _core_id(ref)
            if c.get("kind") in ("ISBN", "OCLC", "ERIC"):
                return jsonify({"error": f"This link isn't a DOI, but the reference has an {c['kind']}{'' if c['kind'] == 'ISBN' else ' number'}: use its own Enrich button"}), 400
            return jsonify({"error": "This link can't be looked up: " + (c["kind"] + " has no open records. " if c.get("kind") in ("JSTOR", "Handle") else "it isn't a DOI, arXiv, PubMed, ERIC or WorldCat link. ")
                            + "Find DOI searches by title instead"}), 400
        d.update(kind=kind, id=num)
    return _enrich_by(ref, str(d.get("kind") or ""), d)


def _enrich_by(ref: dict, kind: str, d: dict):
    """The shared part. actions: "fill", "use" with fields, "keep", "clear"."""
    if kind not in _ID_KINDS:
        return jsonify({"error": "Unknown kind of number"}), 400
    field, label, source, norm, look, page = _ID_KINDS[kind]
    act, num, books = d.get("action") or "fill", norm(d.get("id")), kind in ("isbn", "oclc")
    want = [f for f in (d.get("fields") if isinstance(d.get("fields"), list) else []) if isinstance(f, str)]
    if act not in ("fill", "use", "keep", "clear"):
        return jsonify({"error": "Nothing to do"}), 400
    if not num and act != "clear":
        return jsonify({"error": {"isbn": "That isn't a valid ISBN: one of its digits is off", "oclc": "That isn't an OCLC number",
                                  "eric": "That isn't an ERIC number. They look like EJ1234567 or ED123456"}.get(kind, "That link can't be read")}), 400
    ok_tag, oks = f"{kind}:{num}", [x for x in str(ref.get("ids_ok") or "").split() if x]
    own_link = _link_kind(ref.get("url_doi"))[0] == kind
    rec, done, words = {}, [], {"save": [], "done": [], "notes": []}
    if num and act in ("fill", "use", "clear"):
        rec = _record_for(ref, look(num))
        if rec.get("_error") and act != "clear":
            return jsonify({"error": "Nothing was changed: " + rec["_error"]}), 502
    why = [] if not rec or rec.get("_error") else _book_why(ref, rec) if books else _doi_why(ref, rec)
    small = [] if why or not rec or rec.get("_error") else (["year"] if _year_off(ref, rec) else []) if books else _small_why(ref, rec)
    near, why = bool(small), small or why
    src_re = {"eric": "eric", "isbn": "open library", "oclc": "open library"}.get(kind, r"crossref|openalex|doi\.org|arxiv|pubmed")
    side = _doi_payload(ref, rec, num, src_re) if rec and not rec.get("_error") else {"took": [], "plan": []}
    plan = _book_plan(ref, rec, why) if books and why is not None and rec and not rec.get("_error") else side["plan"]
    if books:
        side["took"] = [t for t in side["took"] if t["field"] not in ("isbn", "oclc")]
    if act == "clear":
        payload = {"_source": f"wrong {label}", "ids_ok": " ".join(x for x in oks if x != ok_tag), **({field: ""} if field else {}), **({"eric_only": ""} if kind == "eric" else {}), **({"url_doi": ""} if own_link else {})}
        for f in {t["field"] for t in side["took"]} & set(want):
            payload[f] = "" if f != "abstract" else f"<!-- cleared: it came with a wrong {label} -->"
            if f == "abstract":
                payload["abstract_source"] = ""
    elif act == "keep":
        payload = {"_source": "researcher", "ids_ok": " ".join(dict.fromkeys(oks + [ok_tag])), **({field: num} if field else {})}
    else:
        if act == "fill" and why and ok_tag not in oks:
            chap = books and str(ref.get("source_type") or "").lower() == "chapter"
            if chap:   # the book is what is being compared
                side["yours"] = dict(side["yours"], title=str(ref.get("journal") or ""), authors=str(ref.get("editors") or ""), journal="")
                side["theirs"] = dict(side["theirs"], authors=rec.get("editors") or "")
            return jsonify({"status": "mismatch", **({"eric": num} if kind == "eric" else {}), **side, "plan": plan, "why": why, "near": near, "book": chap,
                            "src": {"kind": kind, "id": num, "label": label, "from": source, "url": page(num)}}), 409
        payload = {"_source": source, **({field: num} if field else {})}
        if act == "use":
            take = {r["field"]: r["new"] for r in plan if r["field"] in want and r["field"] != "cite_key"}
            if not take:
                return jsonify({"error": "Nothing is ticked"}), 400
            key = _rekey(ref, take) if "cite_key" in want else ""
            if key:
                take["cite_key"], payload["_keep_old_key"] = key, True
            elif take.get("year"):
                _k = _export_cite_key(ref)[0]
                if re.search(r"(?<!\d)(1[5-9]\d{2}|20\d{2})(?!\d)", _k) and take["year"] not in _k:
                    payload["key_year_ok"] = "true"
        else:
            bare = kind == "arxiv" and str(ref.get("source_type") or "") in ("journal", "web") and not str(ref.get("journal") or "").strip()
            take = {r["field"]: r["new"] for r in plan if r["new"] and r["field"] not in ("cite_key", "original_year")
                    and (not r["old"] or (r["field"] == "source_type" and (r["old"] == "other" or bare or _doi_type_note(ref, rec))))}
        payload.update(take)
        done = list(take)
        if "authors" in take or _only_editors(ref, rec):
            payload["authors_are_editors"] = str(rec.get("authors_are_editors") or "")
            done += ["edited book"] if rec.get("authors_are_editors") else []
        if kind == "oclc" and rec.get("isbn") and not str(ref.get("isbn") or "").strip():
            payload["isbn"] = rec["isbn"]
            done.append("isbn")
        u = str(ref.get("url_doi") or "").strip()
        if rec.get("url_doi") and (not u or u.lower() in _DOI_PLACEHOLDERS or own_link) and rec["url_doi"] != u:
            payload["url_doi"] = rec["url_doi"]
            done.append("DOI" if rec.get("doi") else "link")
        if rec.get("genre") and rec.get("source_type") == "thesis" and not str(ref.get("genre") or "").strip():
            payload["genre"] = rec["genre"]
        words = _abstract_and_keywords(ref, rec, _norm_doi(rec.get("doi") or ref.get("url_doi") or ""), kind, replace=("abstract",) if act == "use" and {"title", "author"} & set(why) else ())
    with app.test_request_context(json=payload):
        resp = update_reference(ref["_filename"])
    if isinstance(resp, tuple) and resp[1] != 200:
        return resp
    bad = _save_words(ref["_filename"], words)
    if bad:
        return bad
    return jsonify({"status": "saved", "updated": done + words["done"], "notes": words["notes"], "label": label, "id": num, **({"eric": "" if act == "clear" else num} if kind == "eric" else {})})


# ─── Reprints (v1.8.39) ──────────────────────────────────────────────────────
# Books whose ISBN belongs to a later edition than the year on the record.
# Lists only; Fix proposes the change, the researcher ticks it.
_REPRINTS = {"running": False, "done": 0, "total": 0, "found": [], "no_isbn": 0, "unknown": 0}
_REPRINTS_LOCK = threading.Lock()


def _reprint_worker(books: list):
    try:
        for r, isbn in books:
            try:
                ed = (_ol_book_subjects(isbn).get("edition") or {}).get("year") or ""
            except Exception:
                ed = ""
            y = str(r.get("year") or "").strip()[:4]
            if not ed:
                _REPRINTS["unknown"] += 1
            elif re.fullmatch(r"\d{4}", y) and y < ed and not str(r.get("original_year") or "").strip():
                _REPRINTS["found"].append({"file": r["_filename"], "label": _ref_label(r), "title": (r.get("title") or "")[:90],
                                           "year": y, "edition": ed})
            _REPRINTS["done"] += 1
            time.sleep(0.15)   # polite to Open Library
    finally:
        _REPRINTS["running"] = False


@app.route("/api/reprint-check", methods=["GET", "POST"])
def reprint_check():
    """POST: look up every book's ISBN edition in the background. GET: progress."""
    if request.method == "POST":
        with _REPRINTS_LOCK:
            if _REPRINTS["running"]:
                return jsonify({"error": "already running", **_REPRINTS}), 409
            books = [r for r in read_all_references() if (r.get("source_type") or "").strip().lower() == "book"]
            have = [(r, _norm_isbn(r.get("isbn") or "")) for r in books]
            have = [(r, i) for r, i in have if i]
            _REPRINTS.update({"running": True, "done": 0, "total": len(have), "found": [], "unknown": 0,
                              "no_isbn": len(books) - len(have)})
            threading.Thread(target=_reprint_worker, args=(have,), name="marginalia-reprints", daemon=True).start()
    return jsonify(_REPRINTS)


# ─── Capture cleanup (v1.8.25) ───────────────────────────────────────────────
# "Tidy scanned notes" — an old hope (handoff item 3, Dec 4). The source note
# (raw OCR) is NEVER modified; the result is a new note linked to it (and to
# its original scan), with a Cleanup record section listing every change.
#   Pass 1, rules, no model: repeated scan pages removed, broken lines
#           rejoined, bullets normalised, scan pages and notebook page
#           numbers kept as anchors, book page references marked.
#   Pass 2, library as dictionary, no model: OCR'd names close to an author
#           surname in the library are proposed (unticked) with the ref.
#   Pass 3, local model, optional and slow: word-level OCR corrections,
#           unticked, "[?]" when the model is unsure. A suggestion that adds
#           or rewrites more than a word or two is rejected outright (the
#           Gemini version added a Friston comparison and reading lists the
#           researcher never wrote, and dropped his asides).

import difflib as _difflib
import unicodedata as _ud

CLEAN_DIR = PEN_DIR / "notes"
CLEAN_DIR.mkdir(parents=True, exist_ok=True)
_SCAN_MARK = re.compile(r"^\s*(?:-{2,}\s*Page\s+(\d{1,4})\s*-{2,}|\[scan p\. (\d{1,4})\])\s*$", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-*•·◦▪→>]|\d{1,2}[.)]|[a-z][.)])\s+")
_BOOK_PAGE = re.compile(r"(?<![\w\[])(?:pp?|pg)\.?\s?(\d{1,4}(?:\s?[-–]\s?\d{1,4})?)\b(?!\])")
_NB_PAGE = re.compile(r"^\s*(\d{1,3})\s*$")
_WORDS_CACHE = {}


def _clean_path(note_filename: str):
    if not note_filename or "/" in note_filename or "\\" in note_filename or ".." in note_filename or not note_filename.endswith(".md"):
        return None
    p = (CLEAN_DIR / (note_filename[:-3] + ".json")).resolve()
    return p if CLEAN_DIR.resolve() in p.parents else None


def _read_note(note_filename: str):
    """(meta, body_text) of a note, or (None, None)."""
    if not _clean_path(note_filename):
        return None, None
    fp = (NOTES_DIR / note_filename).resolve()
    if NOTES_DIR.resolve() not in fp.parents or not fp.exists():
        return None, None
    parts = fp.read_text(encoding="utf-8").split("---", 2)
    if len(parts) < 3:
        return None, None
    meta = {}
    for line in parts[1].strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            meta[k.strip()] = v.strip()
    body = parts[2]
    text = body.split("## What I'm sitting with", 1)[1].split("\n## ", 1)[0].strip() if "## What I'm sitting with" in body else body.strip()
    return meta, text


def _norm_cmp(t: str) -> str:
    t = _ud.normalize("NFKD", t.lower())
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in t if not _ud.combining(c))).strip()


def _cleanup_pass1(text: str) -> dict:
    """Rules only. Returns {text, stats, pages}."""
    pages, cur, cur_no = [], [], None
    for line in text.splitlines():
        m = _SCAN_MARK.match(line)
        if m:
            if cur or cur_no is not None:
                pages.append((cur_no, "\n".join(cur)))
            cur, cur_no = [], int(m.group(1) or m.group(2))
        else:
            cur.append(line)
    pages.append((cur_no, "\n".join(cur)))
    pages = [(n, t) for n, t in pages if t.strip() or n is not None]

    # Repeated scan pages (the same notebook page photographed twice).
    kept, repeats = [], []
    norms = []
    for n, t in pages:
        nt = _norm_cmp(t)
        dup = None
        if len(nt) > 80:
            for (kn, _), kt in zip(kept, norms):
                sm = _difflib.SequenceMatcher(None, nt, kt, autojunk=False)
                if sm.real_quick_ratio() >= 0.9 and sm.quick_ratio() >= 0.9 and sm.ratio() >= 0.9:
                    dup = kn
                    break
        if dup is not None:
            repeats.append({"page": n, "repeats": dup})
        else:
            kept.append((n, t))
            norms.append(nt)

    joined = bullets = book_refs = nb_pages = 0
    out = []
    for n, t in kept:
        if n is not None:
            out.append(f"[scan p. {n}]")
        lines = [l.rstrip() for l in t.splitlines()]
        para = []
        def flush():
            if para:
                out.append(" ".join(para))
                para.clear()
        for idx, raw in enumerate(lines):
            s = raw.strip()
            if not s:
                flush(); out.append("")
                continue
            m = _NB_PAGE.match(s)
            if m and (idx <= 1 or idx >= len(lines) - 2):
                flush(); out.append(f"[nb p. {m.group(1)}]"); nb_pages += 1
                continue
            if _BULLET.match(s):
                flush()
                para.append("- " + _BULLET.sub("", s, count=1).strip())
                bullets += 1
                continue
            if para:
                prev = para[-1]
                if prev.endswith("-") and s[:1].islower():
                    para[-1] = prev[:-1] + s; joined += 1
                    continue
                if not re.search(r"[.!?:;)\]\"”]$", prev) and (s[:1].islower() or s[:1] in "(,&"):
                    para[-1] = prev + " " + s; joined += 1
                    continue
                flush()
            para.append(s)
        flush()
        out.append("")
    cleaned = "\n".join(out)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip() + "\n"
    def _bp(m):
        nonlocal book_refs
        book_refs += 1
        return f"[book p. {m.group(1).replace(' ', '')}]"
    cleaned = _BOOK_PAGE.sub(_bp, cleaned)
    return {"text": cleaned, "pages": [n for n, _ in kept if n is not None],
            "stats": {"scan_pages": len(pages), "repeated_pages_removed": repeats, "lines_joined": joined,
                      "bullets": bullets, "book_page_refs": book_refs, "notebook_page_numbers": nb_pages}}


def _english_words() -> set:
    if "w" not in _WORDS_CACHE:
        ws = set()
        for p in ("/usr/share/dict/words", "/usr/dict/words"):
            try:
                ws = {w.strip().lower() for w in open(p, encoding="utf-8", errors="ignore") if w.strip()}
                break
            except Exception:
                continue
        _WORDS_CACHE["w"] = ws
    return _WORDS_CACHE["w"]


def _author_vocab() -> dict:
    """{normalised surname: {name, refs:[label]}} from every author in the library."""
    voc = {}
    for r in _read_refs_light():
        for tok in _split_authors(r.get("authors", "") or ""):
            if _is_institution_token(tok) or tok.startswith("{"):
                continue
            base = _split_suffix(tok)[0]
            sur = base.split(",")[0].strip() if "," in base else (base.split()[-1] if base.split() else "")
            sur = sur.strip(" .;")
            key = _norm_cmp(sur).replace(" ", "")
            if len(key) < 3:
                continue
            e = voc.setdefault(key, {"name": sur, "refs": []})
            lab = f"{sur} {r.get('year', '')} @{_export_cite_key(r)[0]}"
            if lab not in e["refs"] and len(e["refs"]) < 3:
                e["refs"].append(lab)
    return voc


def _cleanup_pass2(text: str) -> list:
    """Names in the notes that are close to (but not) a library author surname."""
    voc = _author_vocab()
    if not voc:
        return []
    keys = list(voc.keys())
    eng = _english_words()
    lower_words = set(re.findall(r"\b[a-z][a-z'’\-]{2,}\b", text))
    seen, props = set(), []
    for w in re.findall(r"\b[A-ZÀ-Ý][\wÀ-ÿ'’\-]{2,}\b", text):
        if w in seen:
            continue
        seen.add(w)
        k = _norm_cmp(w).replace(" ", "")
        if len(k) < 4 or k in voc or w.lower() in lower_words or w.lower() in eng:
            continue
        m = _difflib.get_close_matches(k, keys, n=1, cutoff=0.78)
        if not m:
            continue
        e = voc[m[0]]
        if e["name"].lower() == w.lower():
            continue
        ratio = round(_difflib.SequenceMatcher(None, k, m[0]).ratio(), 2)
        props.append({"id": f"name:{len(props)}", "kind": "name", "from": w, "to": e["name"], "ratio": ratio,
                      "count": len(re.findall(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", text)),
                      "refs": e["refs"], "ticked": False, "source": "library authors"})
    props.sort(key=lambda p: -p["ratio"])
    return props


def _clean_load(note_filename: str) -> dict:
    p = _clean_path(note_filename)
    if p and p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _clean_save(note_filename: str, entry: dict):
    p = _clean_path(note_filename)
    if p:
        entry["updated_at"] = datetime.now(timezone.utc).isoformat()
        p.write_text(json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")


@app.route("/api/notes/<note_filename>/cleanup/preview", methods=["POST"])
def cleanup_preview(note_filename):
    """Passes 1 and 2 (rules and library names). Writes the review file only."""
    meta, text = _read_note(note_filename)
    if meta is None:
        return jsonify({"error": "Note not found"}), 404
    if len(text) < 40:
        return jsonify({"error": "Nothing to clean: the note body is nearly empty"}), 400
    p1 = _cleanup_pass1(text)
    old = _clean_load(note_filename)
    props = _cleanup_pass2(p1["text"])
    model = {"state": "not run"}
    if old.get("text") == p1["text"]:
        # Same notes as last time: keep the (slow) model suggestions.
        props += [p for p in old.get("proposals", []) if p.get("kind") == "word"]
        model = old.get("model", model)
    entry = {"note": note_filename, "title": meta.get("title", ""), "original": meta.get("original", ""),
             "text": p1["text"], "stats": p1["stats"], "pages": p1["pages"], "proposals": props, "model": model}
    _clean_save(note_filename, entry)
    return jsonify(entry)


@app.route("/api/notes/<note_filename>/cleanup/preview-state", methods=["GET"])
def cleanup_preview_state(note_filename):
    """The stored review (after the model pass), without re-running anything."""
    if not _clean_path(note_filename):
        return jsonify({"error": "Invalid filename"}), 400
    e = _clean_load(note_filename)
    return jsonify(e) if e else (jsonify({"error": "Run the preview first"}), 404)


_CLEAN_PROMPT = """You are correcting OCR errors in a researcher's handwritten reading notes.
Return ONLY a JSON array, nothing else. Each item: {{"from": "<text exactly as it appears>", "to": "<corrected text>", "sure": true or false}}.
Rules:
- Only fix words the OCR clearly misread: garbled letters, misspelled words, misread names.
- Never rephrase, summarise, add, remove, reorder or explain anything. Never fix grammar or style.
- "from" must be copied exactly from the notes, one to three words.
- If you are not sure of the right word, set "sure": false.
- If nothing needs fixing, return [].

NOTES:
{chunk}
"""

_clean_jobs = {}


def _model_for_cleanup() -> str:
    local_cfg = load_settings().get("models", {}).get("local", {})
    return local_cfg.get("cleanup") or local_cfg.get("general") or "llama3.1:8b"


def _valid_correction(c, chunk: str):
    """A correction is kept only if it is a word-level change of text that is there."""
    if not isinstance(c, dict):
        return None
    f, t = str(c.get("from") or "").strip(), str(c.get("to") or "").strip()
    if not f or not t or f == t or "\n" in f or "\n" in t or len(f) > 60 or len(t) > 60:
        return None
    if f not in chunk:
        return None
    if len(t.split()) > len(f.split()) + 1 or len(f.split()) > 3:
        return None
    if _difflib.SequenceMatcher(None, f.lower(), t.lower()).ratio() < 0.45:
        return None
    return {"from": f, "to": t, "sure": bool(c.get("sure", True))}


def _cleanup_model_worker(note_filename: str, model: str):
    job = _clean_jobs[note_filename]
    try:
        entry = _clean_load(note_filename)
        text = entry.get("text", "")
        chunks, cur = [], ""
        for para in text.split("\n\n"):
            if len(cur) + len(para) > 1800 and cur:
                chunks.append(cur); cur = ""
            cur += para + "\n\n"
        if cur.strip():
            chunks.append(cur)
        job.update({"total": len(chunks), "done": 0})
        found, rejected = [], 0
        for ch in chunks:
            try:
                raw = call_ollama(model, _CLEAN_PROMPT.format(chunk=ch), unload_after=False)
                raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
                m = re.search(r"\[.*\]", raw, re.DOTALL)
                items = json.loads(m.group(0)) if m else []
            except Exception as e:
                job.setdefault("errors", []).append(str(e)[:200])
                items = []
            for c in items if isinstance(items, list) else []:
                v = _valid_correction(c, ch)
                if v is None:
                    rejected += 1
                elif not any(x["from"] == v["from"] and x["to"] == v["to"] for x in found):
                    found.append(v)
            job["done"] += 1
        entry = _clean_load(note_filename)
        props = [p for p in entry.get("proposals", []) if p.get("kind") != "word"]
        names_from = {p["from"] for p in props}
        for v in found:
            if v["from"] in names_from:
                continue
            props.append({"id": f"word:{len(props)}", "kind": "word", "from": v["from"], "to": v["to"],
                          "sure": v["sure"], "ticked": False, "source": f"local model ({model})",
                          "count": entry.get("text", "").count(v["from"])})
        entry["proposals"] = props
        entry["model"] = {"state": "done", "model": model, "suggested": len(found), "rejected": rejected,
                          "errors": job.get("errors", [])[:5]}
        _clean_save(note_filename, entry)
        job["state"] = "done"
    except Exception as e:
        job.update({"state": "error", "error": str(e)[:300]})


@app.route("/api/notes/<note_filename>/cleanup/model", methods=["POST", "GET"])
def cleanup_model(note_filename):
    """Pass 3 (local model). POST starts it in the background; GET is progress."""
    if not _clean_path(note_filename):
        return jsonify({"error": "Invalid filename"}), 400
    if request.method == "GET":
        return jsonify(_clean_jobs.get(note_filename, {"state": "not run"}))
    if not _clean_load(note_filename).get("text"):
        return jsonify({"error": "Run the preview first"}), 400
    if any(j.get("state") == "running" for j in _clean_jobs.values()):
        return jsonify({"error": "A model cleanup is already running"}), 409
    model = _model_for_cleanup()
    _clean_jobs[note_filename] = {"state": "running", "model": model, "done": 0, "total": 0}
    threading.Thread(target=_cleanup_model_worker, args=(note_filename, model), name="marginalia-cleanup", daemon=True).start()
    return jsonify(_clean_jobs[note_filename])


@app.route("/api/notes/<note_filename>/cleanup/apply", methods=["POST"])
def cleanup_apply(note_filename):
    """Write the cleaned note. The source note is never touched.

    Body: {accept: [proposal ids]}. Only proposals stored by the preview or
    the model pass can be applied; the client cannot send replacement text.
    """
    meta, _ = _read_note(note_filename)
    entry = _clean_load(note_filename)
    if meta is None or not entry.get("text"):
        return jsonify({"error": "Run the preview first"}), 400
    accept = set((request.json or {}).get("accept") or [])
    text = entry["text"]
    applied = []
    for p in entry.get("proposals", []):
        if p["id"] not in accept:
            continue
        pat = re.compile(r"(?<![\w-])" + re.escape(p["from"]) + r"(?![\w-])")
        to = p["to"] + ("" if p.get("sure", True) else " [?]")
        text, n = pat.subn(lambda _m: to, text)
        if n:
            applied.append(f"- {p['from']} → {to} ({n}×, {p['source']})")
    st = entry.get("stats", {})
    rec = [f"Cleaned {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} from [[{note_filename}]]. The source note is unchanged.",
           f"- Scan pages: {st.get('scan_pages', 0)}; repeated pages removed: " +
           (", ".join(f"p. {r['page']} (= p. {r['repeats']})" for r in st.get("repeated_pages_removed", [])) or "none"),
           f"- Broken lines rejoined: {st.get('lines_joined', 0)}; bullets normalised: {st.get('bullets', 0)}; "
           f"book page references marked: {st.get('book_page_refs', 0)}; notebook page numbers kept: {st.get('notebook_page_numbers', 0)}",
           "- Word and name changes accepted:" + ("" if applied else " none")] + applied
    title = re.sub(r"^\[DRAFT\]\s*", "", meta.get("title", "") or "Note").strip() + " (cleaned)"
    slug = "".join(c for c in "-".join(title.lower().split()[:5]) if c.isalnum() or c == "-")
    ts = datetime.now(timezone.utc)
    fname = f"note_{ts.strftime('%Y-%m-%d_%H-%M')}_{slug[:30]}.md"
    if (NOTES_DIR / fname).exists():
        fname = fname[:-3] + "_" + uuid.uuid4().hex[:4] + ".md"
    orig = meta.get("original", "") if _attachment_path(meta.get("original", "")) else ""
    content = f"""---
id: {uuid.uuid4()}
title: {title}
source: {meta.get("source", "")}
project: {meta.get("project", "")}
writing: {meta.get("writing", "")}
{("original: " + orig + chr(10)) if orig else ""}cleaned_from: {note_filename}
status: active
created_at: {ts.isoformat()}
updated_at: {ts.isoformat()}
---

## What I'm sitting with
{text.strip()}

## Questions it raised
<!-- Questions this reading or thought provoked -->

## Connections I'm noticing
<!-- Links to other ideas, sources, or threads -->

## Cleanup record
{chr(10).join(rec)}
"""
    (NOTES_DIR / fname).write_text(content, encoding="utf-8")
    return jsonify({"status": "created", "filename": fname, "applied": len(applied)})


# ── Model keyword suggestions (last resort; unticked) ────────────────────────

@app.route("/api/fix/<ref_filename>/suggest-keywords", methods=["POST"])
def fix_suggest_keywords(ref_filename):
    """Local model proposes 3-6 keywords from title + abstract, preferring terms
    already in the library. Goes to the pen unticked; never written directly."""
    if not _pen_path(ref_filename):
        return jsonify({"error": "Invalid filename"}), 400
    ref = next((r for r in read_all_references() if r.get("_filename") == ref_filename), None)
    if ref is None:
        return jsonify({"error": "Reference not found"}), 404
    basis = _abstract_parts(ref.get("abstract"))[0] or (ref.get("annotation") or "").strip()
    if len(basis) < 150:
        return jsonify({"error": "Not enough to suggest from: this ref has no abstract. Add one (Search Index) or type keywords."}), 400
    vocab = _library_vocab()
    counts = {}
    for r in _read_refs_light():
        for t in normalise_keywords(r.get("keywords") or "").split(","):
            t = t.strip()
            if t and not _keywords_junk(r.get("keywords") or ""):
                counts[t] = counts.get(t, 0) + 1
    common = [t.replace("-", " ") for t, _ in sorted(counts.items(), key=lambda x: -x[1])[:150]]
    model = _model_for_cleanup()
    prompt = ("Suggest 3 to 6 keywords for this academic source. Prefer terms from the researcher's existing list "
              "when they fit; add a new term only when none fits. Return ONLY a JSON array of strings.\n\n"
              f"EXISTING LIST: {', '.join(common)}\n\nTITLE: {_decode_entities(ref.get('title', ''))}\n\n"
              f"ABSTRACT: {basis[:2500]}\n")
    try:
        raw = re.sub(r"<think>.*?</think>", "", call_ollama(model, prompt), flags=re.DOTALL)
        m = re.search(r"\[.*?\]", raw, re.DOTALL)
        items = json.loads(m.group(0)) if m else []
    except Exception as e:
        return jsonify({"error": f"Local model failed: {e}"}), 502
    cands, seen = [], set()
    for it in items if isinstance(items, list) else []:
        s = re.sub(r"\s+", " ", str(it)).strip(" .")
        if not s or len(s) > 40 or len(s.split()) > 5 or s.lower() in seen:
            continue
        seen.add(s.lower())
        cands.append({"value": s, "ticked": False, "in_library": normalise_keywords(s) in vocab,
                      "broad": _kw_broad_note(s)})   # v1.8.36
    if not cands:
        return jsonify({"error": "The model returned no usable keywords."}), 502
    entry = _pen_load(ref_filename)
    entry.setdefault("ref", ref_filename)
    entry["proposals"] = [p for p in entry.get("proposals", []) if not (p["field"] == "keywords" and p["kind"] in ("choose", "set"))]
    entry["proposals"].append({"id": f"keywords:m{len(entry['proposals'])}", "field": "keywords", "kind": "choose",
                               "current": ref.get("keywords", "") or "", "proposed": "", "source": f"local model ({model})",
                               "ticked": False, "candidates": cands, "keywords_source": "model",
                               "note": "Suggested by a local model from the title and abstract. Nothing is ticked: pick what fits. Green border = already a keyword in your library."})
    entry.update({"title": ref.get("title", ""), "authors": ref.get("authors", ""), "year": str(ref.get("year") or "")})
    _pen_save(entry)
    return jsonify(entry)


# ─── Data integrity (v1.8.26) ────────────────────────────────────────────────

@app.route("/api/export/report", methods=["GET"])
def export_report():
    """What the exports actually contain, ref by ref (#2, #3).

    Runs both exporters and reports: exported count, aliases emitted,
    secondary refs left out, and every ref that FAILED (with the error).
    Nothing is dropped without being named here.
    """
    with app.test_request_context():
        export_bibtex()
        export_csl_json()
    b, c = _last_export.get("bibtex", {}), _last_export.get("csl", {})
    failed = {f["file"]: f for f in b.get("failed", []) + c.get("failed", [])}
    names = {r["_filename"]: r.get("title", "") for r in _read_refs_light()}
    return jsonify({
        "total": b.get("total", 0),
        "bibtex": {"exported": b.get("exported", 0), "aliases": b.get("aliases", 0), "failed": len(b.get("failed", []))},
        "csl": {"exported": c.get("exported", 0), "aliases": c.get("aliases", 0), "failed": len(c.get("failed", []))},
        "secondary": [{"file": f, "title": names.get(f, "")} for f in b.get("secondary", [])],
        "failed": list(failed.values()),
        "ok": not failed,
    })


# ── Merge duplicates (#25) ───────────────────────────────────────────────────
# the losing ref's key is kept as an alias, so documents that
# already cite it still resolve. The losing file goes to Trash (restorable).

_MERGE_FIELDS = ["title", "authors", "year", "source_type", "url_doi", "journal", "volume", "issue", "pages",
                 "publisher", "isbn", "genre", "keywords", "verification_status", "reading_status",
                 "physical_holding", "holding_location", "accessed", "author_orcids", "s2_id", "openalex_id", "eric_id", "eric_only",
                 "editors", "authors_are_editors", "article_number", "event_title", "event_place", "event_date", "original_year", "edition", "chapter_number", "publisher_place", "translator", "oclc"]
_MERGE_SECTIONS = ["abstract", "annotation", "user_notes", "argument_connection", "connections", "imported_notes", "source_text"]


def _ref_by_file(fname: str):
    if not fname or "/" in fname or "\\" in fname or ".." in fname or not fname.endswith(".md"):
        return None
    return next((r for r in read_all_references() if r.get("_filename") == fname), None)


def _merge_score(r: dict) -> int:
    """Which ref to keep by default: the one with more of what matters."""
    s = 0
    s += 4 if _norm_doi(r.get("url_doi") or "") else 0
    s += 3 if (r.get("cite_key") or "").strip() else 0
    s += 2 if (r.get("verification_status") or "") == "verified" else 0
    s += sum(1 for f in ("journal", "volume", "pages", "publisher", "isbn", "keywords") if str(r.get(f) or "").strip())
    s += sum(2 for k in ("user_notes", "argument_connection") if str(r.get(k) or "").strip())
    return s


@app.route("/api/references/merge/preview", methods=["POST"])
def merge_preview():
    """Side-by-side view of two refs with suggested picks. Writes nothing."""
    d = request.json or {}
    a, b = _ref_by_file(d.get("a", "")), _ref_by_file(d.get("b", ""))
    if not a or not b or a["_filename"] == b["_filename"]:
        return jsonify({"error": "Two different references are needed"}), 400
    # v1.8.44: "keep the other one" is a choice; the score only suggests
    keep, drop = (a, b) if d.get("keep") == a["_filename"] or (d.get("keep") != b["_filename"] and _merge_score(a) >= _merge_score(b)) else (b, a)
    rows = []
    for f in _MERGE_FIELDS + _MERGE_SECTIONS:
        kv, dv = str(keep.get(f) or "").strip(), str(drop.get(f) or "").strip()
        if kv == dv:
            continue
        pick = "keep" if kv or not dv else "drop"
        if f in _MERGE_SECTIONS and kv and dv:
            pick = "both"
        rows.append({"field": f, "keep": kv, "drop": dv, "pick": pick, "section": f in _MERGE_SECTIONS})
    def summary(r):
        return {"file": r["_filename"], "key": _export_cite_key(r)[0], "aliases": _aliases(r),
                "title": r.get("title", ""), "authors": r.get("authors", ""), "year": str(r.get("year") or "")}
    return jsonify({"keep": summary(keep), "drop": summary(drop), "rows": rows})


@app.route("/api/references/merge", methods=["POST"])
def merge_references():
    """Merge `drop` into `keep`.

    Body: {keep, drop, picks: {field: "keep"|"drop"|"both"}}. Chosen values
    are saved on `keep` through update_reference (history "(Fix: merge)").
    The dropped ref's export key and aliases become aliases of `keep`;
    cited_via pointers to the dropped ref are moved to `keep`; the dropped
    file goes to Trash.
    """
    d = request.json or {}
    keep, drop = _ref_by_file(d.get("keep", "")), _ref_by_file(d.get("drop", ""))
    if not keep or not drop or keep["_filename"] == drop["_filename"]:
        return jsonify({"error": "Two different references are needed"}), 400
    picks = d.get("picks") or {}
    payload = {"_source": "merge"}
    for f in _MERGE_FIELDS + _MERGE_SECTIONS:
        p = picks.get(f)
        dv, kv = str(drop.get(f) or "").strip(), str(keep.get(f) or "").strip()
        if p == "drop" and dv:
            payload[f] = dv
        elif p == "both" and f in _MERGE_SECTIONS and dv and dv != kv:
            payload[f] = (kv + "\n\n" + dv) if f == "source_text" and kv else dv if f == "source_text" else \
                (kv + "\n\n" if kv else "") + f"(merged from {drop['_filename']})\n" + dv
    drop_keys = [_export_cite_key(drop)[0]] + _aliases(drop)
    if (drop.get("cite_key") or "").strip():
        drop_keys.append(_legal_cite_key(drop["cite_key"]))
    keep_key = _export_cite_key(keep)[0]
    al = [k for k in dict.fromkeys(_aliases(keep) + drop_keys) if k and k != keep_key]
    payload["cite_key_aliases"] = ", ".join(al)
    with app.test_request_context(json=payload), _internal_write("merge"):
        resp = update_reference(keep["_filename"])
    if isinstance(resp, tuple) and resp[1] != 200:
        return jsonify({"error": "save failed", "detail": resp[0].get_json()}), resp[1]
    # Secondary refs that pointed at the dropped ref now point at the kept one.
    moved = []
    for r in read_all_references():
        via = (r.get("cited_via") or "").strip()
        if via and via in drop_keys and r["_filename"] != keep["_filename"]:
            with app.test_request_context(json={"cited_via": keep_key, "_source": "merge"}):
                update_reference(r["_filename"])
            moved.append(r["_filename"])
    trash_name = _move_to_trash(REFERENCES_DIR / drop["_filename"], "references")
    for pp in (_pen_path(keep["_filename"]), _pen_path(drop["_filename"])):
        if pp and pp.exists():
            pp.unlink()
    return jsonify({"status": "merged", "kept": keep["_filename"], "trashed": trash_name,
                    "aliases": al, "cited_via_moved": moved})


# ── Find DOI beyond CrossRef ─────────────────────────────────────────────────

def _search_openalex(query: str) -> list:
    import urllib.request as _ur, urllib.parse as _up
    params = {"search": query[:250], "per-page": "5", "mailto": "research@marginalia.local",
              "select": "id,doi,display_name,publication_year,authorships,primary_location,biblio,type"}
    key = os.getenv("OPENALEX_API_KEY", "").strip()
    if key:
        params["api_key"] = key
    req = _ur.Request("https://api.openalex.org/works?" + _up.urlencode(params),
                      headers={"User-Agent": f"Marginalia/{APP_VERSION} (mailto:research@marginalia.local)"})
    with _ur.urlopen(req, timeout=12) as r:
        res = json.loads(r.read()).get("results", [])
    out = []
    for w in res:
        b = w.get("biblio") or {}
        src = ((w.get("primary_location") or {}).get("source") or {})
        auth = [a.get("author", {}) for a in (w.get("authorships") or [])]
        pages = "–".join(x for x in (b.get("first_page"), b.get("last_page")) if x)
        out.append({"source": "OpenAlex", "doi": _norm_doi(w.get("doi") or ""),
                    "title": _decode_entities(w.get("display_name") or ""), "year": str(w.get("publication_year") or ""),
                    "authors": "; ".join(a.get("display_name", "") for a in auth[:4]) + ("; …" if len(auth) > 4 else ""),
                    "container": _decode_entities(src.get("display_name") or ""), "type": w.get("type", ""),
                    "volume": str(b.get("volume") or ""), "issue": str(b.get("issue") or ""), "pages": pages,
                    "openalex_id": str(w.get("id") or "").rsplit("/", 1)[-1],
                    "author_orcids": "; ".join(f"{(a.get('display_name') or '').split()[-1]}={str(a.get('orcid')).rsplit('/', 1)[-1]}"
                                               for a in auth if a.get("orcid") and a.get("display_name"))})
    return out


def _search_s2(query: str) -> list:
    import urllib.request as _ur, urllib.parse as _up
    params = {"query": query[:250], "limit": "5", "fields": "title,year,externalIds,journal,venue,authors,corpusId"}
    hdr = {"User-Agent": f"Marginalia/{APP_VERSION}"}
    if os.getenv("S2_API_KEY", "").strip():
        hdr["x-api-key"] = os.getenv("S2_API_KEY").strip()
    req = _ur.Request("https://api.semanticscholar.org/graph/v1/paper/search?" + _up.urlencode(params), headers=hdr)
    with _ur.urlopen(req, timeout=12) as r:
        res = json.loads(r.read()).get("data", []) or []
    out = []
    for p in res:
        ext = p.get("externalIds") or {}
        j = p.get("journal") or {}
        out.append({"source": "Semantic Scholar", "doi": _norm_doi(ext.get("DOI") or ""),
                    "title": p.get("title") or "", "year": str(p.get("year") or ""),
                    "authors": "; ".join(a.get("name", "") for a in (p.get("authors") or [])[:4]),
                    "container": j.get("name") or p.get("venue") or "", "type": "",
                    "volume": str(j.get("volume") or "").strip(), "issue": "",
                    "pages": re.sub(r"\s*-\s*", "–", str(j.get("pages") or "").strip()),
                    "s2_id": str(p.get("corpusId") or ext.get("CorpusId") or "")})
    return out



# ─── v1.8.27: Attach PDF on refs, synthesis estimates, What I did next ───────

@app.route("/api/references/<ref_filename>/pdf", methods=["POST"])
def attach_ref_pdf(ref_filename):
    """Store a PDF of the source with the reference (multipart "file").

    Saved in canonical/attachments (backed up, never in git); the ref gets
    pdf_file + pdf_sha256. Holding says where you read it, so it is left alone.
    Replacing a PDF keeps the old file in attachments (nothing deleted).
    """
    ref = _ref_by_file(ref_filename)
    if ref is None:
        return jsonify({"error": "Reference not found"}), 404
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "No file received"}), 400
    data = f.read()
    if not data.startswith(b"%PDF"):
        return jsonify({"error": "That file is not a PDF"}), 400
    name, sha = _save_attachment(data, f.filename or "source.pdf")
    payload = {"pdf_file": name, "pdf_sha256": sha, "_source": "researcher"}
    with app.test_request_context(json=payload):
        resp = update_reference(ref_filename)
    if isinstance(resp, tuple) and resp[1] != 200:
        return jsonify({"error": "save failed"}), resp[1]
    return jsonify({"status": "attached", "pdf_file": name, "sha256": sha})


_SYNTH_HISTORY = HISTORY_DIR / "synthesis_history.json"


def _synth_bucket(n: int) -> str:
    for lo, hi in ((1, 10), (11, 30), (31, 60), (61, 100)):
        if lo <= n <= hi:
            return f"{lo}–{hi}"
    return "100+" if n > 100 else "0"


def _synth_load() -> list:
    try:
        return json.loads(_SYNTH_HISTORY.read_text(encoding="utf-8"))
    except Exception:
        return []


@app.route("/api/synthesis/history", methods=["POST"])
def synthesis_history_add():
    """Append one finished synthesis run (append-only; spec #26)."""
    d = request.json or {}
    try:
        dur = float(d.get("duration_s") or 0)
    except Exception:
        dur = 0
    if not (0 < dur < 6 * 3600):
        return jsonify({"error": "bad duration"}), 400
    run = {"model": str(d.get("model") or "")[:40], "mode": str(d.get("mode") or "")[:20],
           "project": str(d.get("project") or "")[:80], "writing": str(d.get("writing") or "")[:80],
           "count": int(d.get("count") or 0), "duration_s": round(dur, 1),
           "estimate_s": d.get("estimate_s"), "timestamp": datetime.now(timezone.utc).isoformat()}
    runs = _synth_load()
    runs.append(run)
    _SYNTH_HISTORY.parent.mkdir(parents=True, exist_ok=True)
    _SYNTH_HISTORY.write_text(json.dumps(runs[-2000:], ensure_ascii=False, indent=1), encoding="utf-8")
    return jsonify({"status": "recorded"})


@app.route("/api/synthesis/estimate", methods=["GET"])
def synthesis_estimate():
    """Time estimate for model × mode × size bucket (min 3 runs; ×1.2 shown).

    The count for reference modes is computed now from the scope; for
    session modes the last run of the same scope gives it.
    """
    model, mode = request.args.get("model", ""), request.args.get("mode", "")
    project, writing = request.args.get("project", "").strip(), request.args.get("writing", "").strip()
    count = None
    if mode in ("library", "both"):
        scope = project or writing
        refs = read_all_references()
        count = len([r for r in refs if any(scope == l.split("|")[0].strip() for l in (r.get("conn_list") or []))]) if scope else len(refs)
    runs = _synth_load()
    if count is None:
        same = [r for r in runs if r["mode"] == mode and r["project"] == project and r["writing"] == writing]
        count = same[-1]["count"] if same else None
    if count is None:
        return jsonify({"estimate_s": None, "note": "first run of this kind: no estimate yet"})
    b = _synth_bucket(count)
    match = [r["duration_s"] for r in runs if r["model"] == model and r["mode"] == mode and _synth_bucket(r["count"]) == b]
    if len(match) < 3:
        return jsonify({"estimate_s": None, "count": count, "bucket": b, "runs": len(match),
                        "note": f"first runs at this scale ({len(match)} of 3 needed): no estimate yet"})
    med = sorted(match)[len(match) // 2]
    return jsonify({"estimate_s": round(med * 1.2), "raw_median_s": med, "count": count, "bucket": b, "runs": len(match)})


# ─── Library grounding (v1.8.29) ─────────────────────────────────────────────
# In one run the council invented frameworks and
# attributions while the library held the sources. Before every prompt the
# library is checked; matches the researcher ticks go to every model as a
# labelled [LIBRARY CONTEXT] block. Keywords are "the flags" (lightest
# approved enrichment) and carry the most weight, with titles and the
# researcher's own notes; abstracts are context, not search terms.
# AI annotations are never sent: the library is what the researcher
# recorded, and model text must not come back as the library's word.

_STOP = set("""a about above after again against all also am an and any are as at be because been before being
below between both but by can could did do does doing down during each few for from further had has have having he
her here hers herself him himself his how i if in into is it its itself just me more most my myself no nor not now of
off on once only or other our ours ourselves out over own same she should so some such than that the their theirs
them themselves then there these they this those through to too under until up very was we were what when where
which while who whom why will with would you your yours yourself yourselves key considerations consideration using
use used applying apply research researchers study studies paper papers article approach approaches way ways
think thinking need needs important help what's how's explain describe discuss compare given within across into
something things thing make makes made being kind sort lens frame framing""".split())

_ACTIVITY_LOG = HISTORY_DIR / "ref_activity.jsonl"


def _log_activity(events: list):
    """Append-only activity events (v1.8.29; display arrives in v1.8.30)."""
    if not events:
        return
    try:
        with open(_ACTIVITY_LOG, "a", encoding="utf-8") as fh:
            for e in events:
                fh.write(json.dumps(e, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _final_block(prompt: str) -> str:
    """The question itself: the last +++ block (earlier blocks are context)."""
    parts = re.split(r"\n\s*\+\+\+\s*\n", prompt or "")
    return parts[-1] if parts else (prompt or "")


_NUM_RS = re.compile(r"\b(\d{1,2}|two|three|four|five|six|seven|eight|nine|ten)\s*-?\s*R['’]?s\b", re.IGNORECASE)
_NUM_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_ACRONYM_RE = re.compile(r"\b[A-Z]{3,}s?\b")
_ACRONYM_SKIP = {"AND", "THE", "FOR", "NOT", "BUT", "SOTL", "PHD", "USA", "PDF", "DOI", "APA", "MLA", "URL", "LLM", "AI"}


def _rs_numbers(text: str) -> set:
    """{6, 4, ...} for every numbered-R framework named in a text."""
    out = set()
    for m in _NUM_RS.finditer(text or ""):
        v = m.group(1).lower()
        out.add(int(v) if v.isdigit() else _NUM_WORDS.get(v, 0))
    return out - {0}


def _quoted_spans(text: str, lo: int = 2, hi: int = 60) -> list:
    """v1.8.32: every quoted span, then the ones of usable length. Matching
    only short spans let a long quote's closing mark pair with the next
    opening mark, so every later "term" was the text between two quotes."""
    out = []
    for a, b in re.findall(r'"([^"\n]{1,600})"|“([^”\n]{1,600})”', text or ""):
        t = (a or b).strip()
        if lo <= len(t) <= hi:
            out.append(t)
    return out


def _single_common_word(t: str) -> bool:
    """A quoted single lowercase word ('reality') is emphasis, not a name."""
    return " " not in t.strip() and t == t.lower() and not re.search(r"\d", t)


def _prompt_terms(prompt: str) -> list:
    q = _final_block(prompt)
    terms = []
    for ph in _quoted_spans(q, 3, 60):
        t = ph.lower()
        if t and t not in terms:
            terms.append(t)
    # "3Rs", "four R's", "5Rs": numbered-R frameworks are one family, so a
    # question about one finds the others.
    if re.search(_NUM_RS, q):
        terms.append("§rs-framework")
    words = re.findall(r"[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9'’\-]*", q)
    for w in words:
        lw = w.lower().strip("'’-")
        if len(lw) < 4 and not re.search(r"\d", lw) and not w.isupper():
            continue
        if lw in _STOP or lw.isdigit() or re.fullmatch(r"\d{1,2}r['’]?s", lw):
            continue
        if lw not in terms:
            terms.append(lw)
    # consecutive content-word pairs ("indigenous methods", "group work")
    cw = [w.lower() for w in words if w.lower() not in _STOP and len(w) >= 4]
    for a, b in zip(cw, cw[1:]):
        bg = f"{a} {b}"
        if bg not in terms:
            terms.append(bg)
    return terms[:40]


def _named_terms(prompt: str) -> list:
    """v1.8.30: the specific things a prompt names — the ones a model can
    invent an origin for. Quoted phrases, numbered-R frameworks (by number)
    and acronyms. [{"label": "3Rs", "kind": "rs", "n": 3} | {"label", "kind": "text"}]"""
    q = _final_block(prompt)
    out, seen = [], set()
    for n in sorted(_rs_numbers(q)):
        out.append({"label": f"{n}Rs", "kind": "rs", "n": n}); seen.add(f"{n}rs")
    for t in _quoted_spans(q, 3, 60):
        if _single_common_word(t):
            continue   # v1.8.32: "reality" in quotes is emphasis, not a named term
        if t.lower() not in seen and not _NUM_RS.fullmatch(t):
            out.append({"label": t, "kind": "text"}); seen.add(t.lower())
    for a in _ACRONYM_RE.findall(q):
        if a.rstrip("s") in _ACRONYM_SKIP or a in _ACRONYM_SKIP or a.lower() in seen:
            continue
        out.append({"label": a, "kind": "text"}); seen.add(a.lower())
    return out[:6]


def _named_in(nt: dict, text: str) -> bool:
    if nt["kind"] == "rs":
        return nt["n"] in _rs_numbers(text)
    return _term_in(nt["label"].lower(), text)


_TERM_RE_CACHE = {}


def _term_re(term: str):
    r = _TERM_RE_CACHE.get(term)
    if r is None:
        t = re.escape(term).replace(r"\ ", r"[\s\-]+")
        # simple plural / stem tolerance on the last word
        r = re.compile(r"(?<![\w])" + t + r"(?:e?s|al|ity|ies)?(?![\w])", re.IGNORECASE)
        if len(_TERM_RE_CACHE) > 4000:
            _TERM_RE_CACHE.clear()
        _TERM_RE_CACHE[term] = r
    return r


def _term_in(term: str, text: str) -> bool:
    if not text:
        return False
    if term == "§rs-framework":
        return _NUM_RS.search(text) is not None
    return _term_re(term).search(text) is not None


def _ai_like(text: str) -> bool:
    """Annotation text that is model output (labelled or recognisable)."""
    t = (text or "").strip()[:200].lower()
    return bool(re.match(r"^(claude|chatgpt|gemini|gpt|model|ai)[:\s]|^(okay|ok|sure|certainly|here is|here's)\b", t)) or \
        "critical annotation" in t[:80]


# v1.8.30: "Your notes" often hold pasted text. His own
# prefixes mark it: a line starting "Claude:", "Gemini", "'net" or "web" is
# pasted machine or web text; "Library:" is a library catalogue description;
# anything else is his own words. A prefixed line starts a block that runs to
# the next blank line or the next prefixed line.
_PASTED_PREFIX = re.compile(r"^\s*(?:claude\b|gemini\b|['’‘`]?net\b|web\b)", re.IGNORECASE)
_LIBRARY_PREFIX = re.compile(r"^\s*library\s*:", re.IGNORECASE)


def _split_notes(text: str) -> dict:
    """{"own": str, "pasted": str, "library": str} from a Your Notes section."""
    parts = {"own": [], "pasted": [], "library": []}
    cur = "own"
    for line in (text or "").splitlines():
        if not line.strip():
            cur = "own"
            for k in parts:
                if parts[k] and parts[k][-1] != "":
                    parts[k].append("")
            continue
        if _PASTED_PREFIX.match(line):
            cur = "pasted"
        elif _LIBRARY_PREFIX.match(line):
            cur = "library"
            line = _LIBRARY_PREFIX.sub("", line, count=1).strip()
        parts[cur].append(line)
    return {k: "\n".join(v).strip() for k, v in parts.items()}


# v1.8.37: model text pasted into the Abstract field ("Claude: ...") went to
# the council as the source's own abstract. Stricter than the Your Notes rule:
# the colon is required, because a real abstract can open with "Web-based" or
# "Gemini is".
_ABS_PASTED = re.compile(r"^[ \t]*(?:claude|chatgpt|gpt(?:-?\d[\w.]*)?|gemini)\b[ \t]*:", re.I | re.M)


def _abstract_parts(text: str) -> tuple:
    """(source text, pasted model text) of an Abstract field. Everything from
    the first model prefix on counts as pasted: where the publisher's text
    resumes, if it does, is for the researcher to say (Fix asks)."""
    t = (text or "").strip()
    m = _ABS_PASTED.search(t)
    return (t[:m.start()].strip(), t[m.start():].strip()) if m else (t, "")


def _ref_texts(r: dict) -> dict:
    """The texts of a ref that the library check and grounding use."""
    kw = " ".join(t.replace("-", " ") for t in normalise_keywords(r.get("keywords") or "").split(",")) \
        if not _keywords_junk(r.get("keywords") or "") else ""
    notes = _split_notes(r.get("user_notes") or "")
    return {"keywords": kw, "title": _decode_entities(r.get("title") or ""),
            "own": notes["own"], "pasted": notes["pasted"], "library": notes["library"],
            "abstract": _abstract_parts(r.get("abstract"))[0],
            "source": "\n".join(p["text"] for p in r.get("source_passages") or [])}


_FIELD_PTS = (("keywords", 3.0), ("title", 2.0), ("own", 2.0), ("library", 1.5))
_FIELD_LABEL = {"keywords": "keywords", "title": "title", "own": "your notes", "library": "library description"}


def _near(a: str, b: str) -> int:
    """Edits between two words (a swap of neighbours counts as one)."""
    prev2, prev = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if prev2 and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                v = min(v, prev2[j - 2] + 1)
            cur.append(v)
        prev2, prev = prev, cur
    return prev[-1]


def _maybe_names(q: str, families: dict, have_dict: bool) -> list:
    """v1.8.39: words that look like a misspelled author in the library
    ("Smiht" → Smith). Offered, never corrected by itself."""
    out, seen = [], set()
    for w in re.findall(r"[^\W\d_][^\W\d_'’-]{4,24}", q[:4000]):
        lw = w.lower()
        if lw in seen or lw in families or len(seen) > 300:
            continue
        seen.add(lw)
        if lw in _STOP or (have_dict and _apa_common_word(w)) or (not w[:1].isupper() and not have_dict):
            continue
        near = [f for l, f in families.items() if len(l) >= 5 and l[0] == lw[0] and abs(len(l) - len(lw)) <= 1
                and l.rstrip("s") != lw.rstrip("s") and _near(lw, l) <= (2 if len(l) >= 9 else 1)]
        if near:
            out.append({"typed": w, "names": sorted(near)[:2]})
    return out[:3]


def _library_check(prompt: str, project: str = "", writing: str = "", limit: int = 8, keep=()) -> dict:
    """v1.8.30 scoring. Per term only the best field counts (broad words no
    longer stack across keywords + title + notes), each term is weighted by
    how rare it is in the library (a word in 40 refs says little, one in two
    says a lot), and terms the prompt names specifically (3Rs, a quoted
    phrase, an acronym) weigh most."""
    import math
    terms = _prompt_terms(prompt)
    _broad = _too_broad_words()   # v1.8.36: the researcher's too-broad list is ignored for matching
    terms = [t for t in terms if t.startswith("§") or normalise_keywords(t).strip() not in _broad]
    named = _named_terms(prompt)
    if not terms and not keep:
        return {"terms": [], "matches": [], "named": []}
    scope = (project or writing or "").strip()
    refs = read_all_references()
    weights = _ref_weights(scope) if scope else {}
    rows, df = [], {t: 0 for t in terms}
    for r in refs:
        tx = _ref_texts(r)
        hits = {}
        for t in terms:
            best = None
            for field, pts in _FIELD_PTS:
                if _term_in(t, tx[field]):
                    if best is None or pts > best[1]:
                        best = (field, pts)
            if best:
                hits[t] = best
                df[t] += 1
        abs_hits = [t for t in terms if t not in hits and (_term_in(t, tx["abstract"]) or _term_in(t, tx["source"]))]
        rows.append((r, tx, hits, abs_hits))
    n = max(1, len(refs))
    norm = math.log(n + 1)

    def idf(t):
        return max(0.15, math.log((n + 1) / (df[t] + 1)) / norm) * 2

    named_rs = {nt["n"] for nt in named if nt["kind"] == "rs"}
    named_txt = [nt["label"].lower() for nt in named if nt["kind"] == "text"]
    # v1.8.32: a work the prompt names by its author ("an author's dialectic")
    # is the anchor. Its refs are matched and ticked even with nothing else
    # in common; when there is an anchor, refs that match only on general
    # words start unticked (the Dec 15 run sent three other authors
    # for a question about Jones because the prompt quoted "reality").
    q = _final_block(prompt)
    _dict = bool(_apa_dict_proper())
    families = {}   # v1.8.39: for "did you mean"
    q_years = set(re.findall(r"\b(1[5-9]\d\d|20\d\d)\b", q))
    def _anchor(r):
        fams = []
        for nm in _csl_names(str(r.get("authors") or "")) + _csl_names(str(r.get("editors") or "")):
            f = str(nm.get("family") or "").strip(" {}").split()[-1:] or [""]
            fams.append(f[0])
        for f in fams:
            if len(f) < 3 or not f[:1].isupper() or f.lower() in _STOP:
                continue
            families.setdefault(f.lower(), f)
            _rx = r"(?<![\w])" + re.escape(f) + r"(?:['’]s)?(?![\w])"
            if not re.search(_rx, q):
                # v1.8.39: a lowercase surname counts too, when the word list says it is not an ordinary word
                if not (_dict and len(f) >= 5 and not _apa_common_word(f) and re.search(_rx, q, re.I)):
                    continue
            yr = str(r.get("year") or "")
            if q_years and yr not in q_years:
                continue
            if _apa_dict_proper() and _apa_common_word(f) and not (q_years and yr in q_years):
                continue   # "Brown", "Learning": a common word needs the year too
            return f
        return ""
    out = []
    for r, tx, hits, abs_hits in rows:
        score, why = 0.0, {}
        anchor = _anchor(r)
        if anchor:
            score += 6
            why["author"] = [anchor]
        for t, (field, pts) in hits.items():
            w = idf(t)
            if t == "§rs-framework" or t in named_txt:
                w *= 3.0
            elif " " in t:
                w *= 1.5
            score += pts * w
            why.setdefault(_FIELD_LABEL[field], []).append("numbered Rs" if t == "§rs-framework" else t)
        if len(abs_hits) + len(hits) >= 2 and abs_hits:
            score += 0.5 * sum(idf(t) for t in abs_hits)
            why["abstract or copied text" if tx["source"] else "abstract"] = abs_hits[:5]
        if named_rs and named_rs & _rs_numbers(" ".join(tx[f] for f in ("title", "keywords", "own", "library", "abstract", "source"))):
            score += 4   # names the exact framework asked about
        fname = r["_filename"]
        low = score < 3
        if low and fname not in keep:
            continue
        weight = weights.get(fname, "")
        if scope and any(scope == l.split("|")[0].strip() for l in (r.get("conn_list") or [])):
            score += 1
        if weight == "anchor":
            score += 3
        elif weight == "support":
            score += 1
        useful = bool(tx["abstract"] or tx["own"] or tx["library"] or tx["source"])
        if useful:
            score += 1   # can actually ground something: rank above title-only refs
        ann = (r.get("annotation") or "").strip()
        thin = []
        if _abstract_parts(r.get("abstract"))[1]:
            thin.append("the Abstract field holds pasted model text (Claude: and so on) — not sent; 🔧 Fix can move it to Your Notes")
        elif not tx["abstract"]:
            thin.append("no abstract — 🔧 Fix can look for one" if (_norm_doi(r.get("url_doi") or "") or r.get("isbn")) else "no abstract")
        if not tx["own"]:
            thin.append("no notes from you — add a line in Edit (only you can)")
        if tx["pasted"]:
            thin.append("your notes hold pasted model or web text (Claude: / Gemini / 'net / web) — not sent")
        if not tx["abstract"] and ann and not _ai_like(ann) and _norm_doi(r.get("url_doi") or ""):
            thin.append("the AI annotation may be the publisher's abstract (older DOI imports put it there) — 🔧 Fix can check and copy it")
        elif not useful and ann:
            thin.append("only an AI annotation — model text, not sent")
        new = _too_new(r)
        if new:   # v1.8.38
            _np = len(r.get("source_passages") or [])
            thin.append(f"too new for the council (after {_KNOWN_THROUGH}): it knows only what you give it, "
                        + (f"{_np} copied passage{'s' if _np != 1 else ''}" if _np else "and there are no copied passages yet, add one in Edit"))
        if not useful and anchor:
            thin.append("title only — ticked because the prompt names this author; the models are told only its title")
        elif not useful:
            thin.append("title only — unticked; if you tick it, the models are told not to cite it for specifics")
        if "keywords" not in why and not tx["keywords"]:
            thin.append("no keywords — the flag is missing, so later searches may not find it")
        out.append({"file": fname, "key": r.get("export_key", ""), "title": tx["title"],
                    "authors": r.get("authors", ""), "year": str(r.get("year") or ""),
                    "status": r.get("verification_status", ""), "secondary": _is_secondary(r),
                    "score": round(score, 1), "why": why, "thin": thin, "weight": weight,
                    "useful": useful, "abstract_source": r.get("abstract_source", ""),
                    "anchor": bool(anchor), "low": low, "new": new, "pdf": bool(r.get("pdf_file")),
                    "passages": [{"id": p["id"], "where": p["where"], "start": p["text"][:90],
                                  "chars": len(p["text"]) + len(p["before"]) + len(p["after"]),
                                  "edges": bool(p["before"] or p["after"])} for p in r.get("source_passages") or []],
                    "specific": any(" " in t or t in named_txt or t == "§rs-framework" for t in hits)})
    out.sort(key=lambda m: -m["score"])
    held = [m for m in out if m["file"] in keep]   # v1.8.43: ticked by hand, so listed whatever its rank
    out = [m for m in out if not m.pop("low")]
    _anchors = [m for m in out if m["anchor"]]
    for m in out:
        if m["anchor"]:
            m["tick"] = True
        elif _anchors and not m["specific"]:
            m["tick"] = False
            m["thin"].append("matched only on general words — unticked because the prompt names "
                             + ", ".join(sorted({x["why"]["author"][0] for x in _anchors})))
        else:
            m["tick"] = m["useful"]
    # v1.8.39: a source the prompt names is always listed, first. It used to be
    # ranked with the rest and cut at eight, so a longer prompt pushed Jones
    # out and his tick with him. At most eight are ticked to begin with.
    _anchors = _anchors[:20]
    for m in _anchors[limit:]:
        m["tick"] = False
    out = _anchors + [m for m in out if not m["anchor"]][:max(limit - len(_anchors), 3 if _anchors else 0)]
    # Named terms: does ANY ref in the library mention them?
    named_out = []
    for nt in named:
        found = [rw[0].get("export_key", "") for rw in rows
                 if _named_in(nt, " ".join(rw[1][f] for f in ("title", "keywords", "own", "library", "abstract", "source")))]
        item = {"label": nt["label"], "found": len(found), "keys": found[:5]}
        if nt["kind"] == "rs" and not found:
            others = sorted({x for rw in rows for x in _rs_numbers(" ".join(rw[1][f] for f in ("title", "keywords", "own", "library", "abstract", "source")))})
            item["others"] = [f"{x}Rs" for x in others]
        named_out.append(item)
    # v1.8.38: a new source's linked sources, one
    # step out and never ticked, so the council has something it does know.
    shown = out if _anchors else out[:limit]
    if any(m["new"] for m in shown):
        by_file = {r["_filename"]: r for r in _notes_links(refs)}
        have = {m["file"] for m in shown}
        by_key = _key_files(refs)
        for m in shown:
            if m["new"]:
                r = by_file[m["file"]]
                fs = [x["file"] for x in r["notes_link_to"]] + [by_key.get(k) for p in r.get("source_passages") or [] for k in p["keys"]]
                m["links"] = [{"file": f, "key": _export_cite_key(by_file[f])[0], "label": _ref_label(by_file[f]),
                               "title": _decode_entities(by_file[f].get("title") or "")[:90], "new": _too_new(by_file[f])}
                              for f in dict.fromkeys(fs) if f and f in by_file and f not in have][:6]
    have = {m["file"] for m in shown} | {l["file"] for m in shown for l in m.get("links") or []}
    shown = shown + [{**m, "tick": False, "kept": True} for m in held if m["file"] not in have]
    return {"terms": terms, "matches": shown, "named": named_out, "maybe": _maybe_names(q, families, _dict),
            "caps": {"source": _PASSAGE_SRC_CAP, "all": _PASSAGE_ALL_CAP}}


def _grounding_block(files: list, check_ran: bool, prompt: str = "", scope: str = "", passages: dict = None,
                     around: dict = None, link_rule: bool = True, refs_override: dict = None) -> tuple:
    """([LIBRARY CONTEXT] text for the models, keys supplied, meta per ref).

    v1.8.30: own notes, library descriptions and abstracts are content; pasted
    model/web text in the notes is never sent. Refs with none of these go
    under RELATED TITLES with an instruction not to cite them for specific
    claims. Named terms the prompt uses that no supplied text contains are
    stated to the models.

    v1.8.38: passages = {file: [ids]} the researcher ticked (a file that is
    absent sends as many as fit); around = {passage id: {before, after,
    pages}} from the PDF, given only when building the local models' text;
    link_rule=False and refs_override are for the planted-link test.
    """
    refs = refs_override or {r["_filename"]: r for r in read_all_references()}
    key_file = _key_files(list(refs.values()))
    passages, around = passages or {}, around or {}
    left, any_passage = _PASSAGE_ALL_CAP, False
    parts, titles, keys, meta_out, sent_text = [], [], [], [], []
    for f in files[:10]:
        r = refs.get(f)
        if not r:
            continue
        key = r.get("export_key", "")
        keys.append(key)
        tx = _ref_texts(r)
        head = f"@{key} — {r.get('authors', '')} ({r.get('year', 'n.d.')}). {tx['title']}"
        meta = [r.get("verification_status") or "unverified"]
        if _is_secondary(r):
            meta.append("secondary: the researcher has not read it directly")
        _w = _ref_weight(r, scope)
        if _w == "anchor":
            meta.append("an anchor source for this project (the researcher's own weighting)")
        elif _w == "support":
            meta.append("a supporting source for this project")
        sel, dropped = _choose_passages(r, passages.get(f), left)
        left -= sum(len(p["text"]) + len(p["before"]) + len(p["after"]) for p in sel)
        any_passage = any_passage or bool(sel)
        has_content = bool(tx["abstract"] or tx["own"] or tx["library"] or sel)
        if _too_new(r):
            meta.append("published after your training: you cannot know this source, use only what is supplied here and say when that is not enough")
        # the researcher's own links: @keys in the notes that are sent
        src_all = " ".join(p["text"] + " " + p["before"] + " " + p["after"] for p in sel) + " " + tx["abstract"]
        links = []
        for k in dict.fromkeys(x.rstrip(".:") for x in _CITE_AT_RE.findall(tx["own"][:1500])):
            o = refs.get(key_file.get(k) or "")
            if not o or o["_filename"] == f:
                continue
            sn = _all_surnames(o.get("authors") or "")
            rx = _name_re(sn, "")
            back = "" if not rx or not rx.search(src_all) else \
                next((f"copied text, {p['where'] or 'no page'}," for p in sel if rx.search(p["text"] + " " + p["before"] + " " + p["after"])), "the abstract")
            links.append({"key": k, "label": _ref_label(o), "surnames": sn, "shown": back})
        meta_out.append({"key": key, "file": f, "surnames": _all_surnames(r.get("authors") or ""),
                         "year": str(r.get("year") or ""), "title_only": not has_content,
                         "label": _ref_label(r), "links": links, "dropped": dropped,
                         "passages": [{"where": p["where"], "around": (around.get(p["id"]) or {}).get("pages") or []} for p in sel],
                         "own": tx["own"][:1500], "theirs": src_all + " " + tx["title"] + " " + tx["library"],
                         "sent": src_all + " " + tx["own"] + " " + tx["library"] + " "
                                 + " ".join(a.get("before", "") + " " + a.get("after", "") for a in (around.get(p["id"]) or {} for p in sel))})
        if not has_content:
            titles.append(head)
            sent_text.append(tx["title"] + " " + tx["keywords"])
            continue
        block = [head + f"  [{'; '.join(meta)}]"]
        if tx["keywords"]:
            block.append("  Keywords: " + r["keywords"])
        if tx["abstract"]:
            src = r.get("abstract_source") or "source metadata"
            block.append(f"  Abstract (from {src}): " + re.sub(r"\s+", " ", tx["abstract"])[:1200])
        if tx["library"]:
            block.append("  Library catalogue description: " + re.sub(r"\s+", " ", tx["library"])[:800])
        _flat = lambda t: re.sub(r"\s+", " ", t).strip()
        for p in sel:
            where = p["where"] or "page not given"
            block.append(f"  THE SOURCE'S OWN TEXT, {where} (copied word for word by the researcher): <<{_flat(p['text'])}>>")
            if p["before"]:
                block.append(f"    Just before it in the source: <<{_flat(p['before'])}>>")
            if p["after"]:
                block.append(f"    Just after it in the source: <<{_flat(p['after'])}>>")
            a = around.get(p["id"]) or {}
            if a.get("before") or a.get("after"):
                block.append("    Surrounding text read from the PDF, not chosen by the researcher (extraction may be imperfect). "
                             f"Before: <<{_flat(a.get('before', ''))}>> After: <<{_flat(a.get('after', ''))}>>")
            elif not (p["before"] or p["after"]):
                block.append("    What comes before and after this passage was not supplied.")
            if p["keys"]:
                block.append("    This passage cites: " + ", ".join("@" + k for k in p["keys"]))
        if tx["own"]:
            block.append("  Researcher's own notes: " + _flat(tx["own"])[:1500])
        if links and link_rule:
            block.append("  The researcher's own links: the researcher connects @" + key + " to "
                         + ", ".join(f"@{l['key']} ({l['label']})" for l in links) + ".")
        pn = [c.split("|", 1) for c in (r.get("conn_list") or []) if "|" in c]
        pn = [f"{a.strip()}: {_flat(b)[:200]}" for a, b in pn if b.strip() and b.strip().lower() != "imported"][:3]
        if pn:
            block.append("  How the researcher uses it in their projects: " + "; ".join(pn))
        parts.append("\n".join(block))
        sent_text.append(" ".join(tx[k] for k in ("title", "keywords", "abstract", "library", "own")) + " " + src_all)
    if parts or titles:
        text = ("[LIBRARY CONTEXT — sources from the researcher's own library, chosen by the researcher]\n"
                "Ground your answer in these sources where they are relevant and cite them by @key. "
                "If you state something that is not in these sources, say it comes from general knowledge. "
                "Do not invent frameworks, terms, lists or attributions. If a named framework is not described "
                "in these sources and you are unsure of its origin or contents, say so plainly.")
        if any_passage:
            text += (" Where THE SOURCE'S OWN TEXT is given, rely on it over anything you remember about that source, "
                     "and quote only words that appear in it, with the page.")
        if link_rule and any(m["links"] for m in meta_out):
            text += (" A link between two sources in the researcher's notes is the researcher's idea, not a claim by either "
                     "author. Write \"the researcher connects A to B\"; never write that A draws on, cites or builds on B "
                     "unless the source's own text shows it.")
        if parts:
            text += "\n\n" + "\n\n".join(parts)
        if titles:
            text += ("\n\nRELATED TITLES (only the title is known here; nothing about their content was supplied. "
                     "Do not cite these for specific claims, lists or definitions):\n" + "\n".join(titles))
        missing = [nt["label"] for nt in _named_terms(prompt) if not any(_named_in(nt, t) for t in sent_text)]
        if missing:
            text += ("\n\nNOTE: none of the sources above mentions " + ", ".join(f'"{m}"' for m in missing)
                     + ". Do not attribute " + ("it" if len(missing) == 1 else "them")
                     + " to these sources. If you describe it, say where it comes from, or say you are unsure.")
        if any_passage:
            text += (f"\n\nAt the very end of your answer add a section headed {_OUTSIDE_HEAD}. In up to three short bullets, "
                     "name what the copied passages lean on that you cannot see: an unexplained \"this\" or \"however\", a term "
                     "defined somewhere else, a claim whose reason is missing. Give the source and page to look at. "
                     "Do not guess what the missing text says.")
        text += "\n[END LIBRARY CONTEXT]"
        return text, keys, meta_out
    if check_ran:
        return ("[LIBRARY CHECK — the researcher's library has no source matching this question. "
                "Mark claims you cannot verify as unverified, and do not attribute frameworks, terms "
                "or lists to authors unless you are sure.]"), [], []
    return "", [], []


def _all_surnames(authors: str) -> list:
    """Lowercase surnames of every author ("Smith, V. J.; Jones, R." → [smith, jones])."""
    out = []
    for t in _split_authors(authors or ""):
        s = _first_surname(t)
        if s:
            out.append(s.split()[-1] if not _is_institution_token(t) else s)
    return out


# Author-year citations as models write them: "(Chilisa, 2019)", "Chilisa (2019)",
# "(Cook-Sather et al., 2019)", "(Tuhiwai Smith, 1999; Wilson, 2008)", "@key".
_CITE_PAREN_RE = re.compile(r"\(([^()]{3,200}?\b(?:1[89]\d\d|20\d\d)[a-z]?)\)")
_CITE_NARR_RE  = re.compile(r"\b([A-Z][A-Za-zÀ-ÿ'’\-]+(?:\s+(?:[A-Z][A-Za-zÀ-ÿ'’\-]+|et al\.?|and|&)){0,3})\s+\((1[89]\d\d|20\d\d)[a-z]?\)")
_CITE_ONE_RE   = re.compile(r"([A-Z][A-Za-zÀ-ÿ'’\-]+(?:\s+[A-Z][A-Za-zÀ-ÿ'’\-]+)?)(?:\s+et al\.?|\s+(?:and|&)\s+[A-Z][A-Za-zÀ-ÿ'’\-]+)?,?\s+(1[89]\d\d|20\d\d)")
_CITE_KEY_RE   = re.compile(r"@([A-Za-z][\w:.\-]{2,80}[A-Za-z0-9])")


def _response_citations(text: str) -> list:
    """[(surname_lower, year, as_written)] plus [("@key", key, as_written)]."""
    out = []
    for m in _CITE_PAREN_RE.finditer(text or ""):
        for one in _CITE_ONE_RE.finditer(m.group(1)):
            out.append((one.group(1).split()[-1].lower(), one.group(2), f"{one.group(1)} {one.group(2)}"))
    for m in _CITE_NARR_RE.finditer(text or ""):
        name = re.sub(r"\s+(et al\.?|and|&).*$", "", m.group(1)).strip()
        if name.lower() in ("in", "the", "see", "as", "by"):
            continue
        out.append((name.split()[-1].lower(), m.group(2), f"{name} ({m.group(2)})"))
    for m in _CITE_KEY_RE.finditer(text or ""):
        out.append(("@key", m.group(1), "@" + m.group(1)))
    seen, uniq = set(), []
    for c in out:
        if (c[0], c[1]) not in seen:
            seen.add((c[0], c[1])); uniq.append(c)
    return uniq


def _attribution_check(results: dict, lib_meta: list) -> list:
    """v1.8.30, no model: citations in the council's answers that the library
    cannot back. Two kinds:
      title_only — a model cites a supplied source for specifics, but only
                   its title was given to it;
      not_in_library — an author-year citation that matches nothing in the
                   library (the model may be right, but nothing here shows it).
    """
    if not results:
        return []
    refs = read_all_references()
    by_name = {}
    keys = set()
    for r in refs:
        keys.add(r.get("export_key", ""))
        for a in (r.get("cite_key_aliases") or "").split(","):
            if a.strip():
                keys.add(a.strip())
        for s in _all_surnames(r.get("authors") or ""):
            by_name.setdefault(_ascii_slug(s).lower(), set()).add(str(r.get("year") or "")[:4])
    title_only = {}
    for m in lib_meta or []:
        if m.get("title_only"):
            title_only[("@key", m["key"])] = m
            for s in m.get("surnames") or []:
                title_only[(_ascii_slug(s).lower(), m.get("year", "")[:4])] = m
    flags, seen = [], set()
    for model, text in results.items():
        for sur, year, written in _response_citations(text):
            k = (model, sur, year)
            if k in seen:
                continue
            seen.add(k)
            sur_n = sur if sur == "@key" else _ascii_slug(sur).lower()
            if (sur_n, year) in title_only:
                flags.append({"model": model, "cite": written, "kind": "title_only",
                              "note": "cited for specifics, but only its title was supplied"})
                continue
            if sur == "@key":
                if year not in keys:
                    flags.append({"model": model, "cite": written, "kind": "not_in_library",
                                  "note": "no reference in your library has this key"})
                continue
            years = by_name.get(sur_n)
            if not years:
                flags.append({"model": model, "cite": written, "kind": "not_in_library",
                              "note": "not in your library"})
            elif year not in years:
                have = ", ".join(sorted(y for y in years if y))
                flags.append({"model": model, "cite": written, "kind": "not_in_library",
                              "note": f"not in your library for {year} (you have {have or 'other years'})"})
    return flags[:30]


# ─── Copied from source (v1.8.38) ─────────────────────────────────────────────
# 'add a section "copied from source" that way a specific section
# is explored not the whole body'. A third kind of text: the source's own
# words, with a page. Not his words (Your Notes), not a model's. Stored in the
# ref under "## Copied from source"; never exported.
#   ### p. 112           where
#   <!-- keys: a, b -->  library sources the passage cites
#   text
#   #### Before / #### After   optional, typed from the source
_PASSAGE_MAX, _EDGE_MAX, _PASSAGES_MAX = 6000, 2000, 40
_PASSAGE_SRC_CAP = 6000     # characters per source per prompt (about two pages)
_PASSAGE_ALL_CAP = 15000    # characters over all sources in one prompt
_KNOWN_THROUGH = 2024       # sources from later years are "too new" (checked Dec 2026:
                            # Llama 3.1 Dec 2023, Command R mid 2024, Gemma 4 Jan 2025)


def _esc_heads(t: str) -> str:
    """Text that can't start or end a section of the file."""
    t = str(t or "").replace("\r\n", "\n").replace("\r", "\n").replace("<!--", "< !--").strip()
    return re.sub(r"(?m)^([ \t]*)(\\?#)", r"\1\\\2", t)


def _unesc_heads(t: str) -> str:
    return re.sub(r"(?m)^([ \t]*)\\(\\?#)", r"\1\2", (t or "")).strip()


def _passage_id(where: str, text: str) -> str:
    import hashlib
    return hashlib.sha1((where + "\n" + text).encode("utf-8")).hexdigest()[:10]


def _parse_passages(raw: str) -> list:
    """[{id, where, text, before, after, keys}] from the section text."""
    out = []
    for chunk in re.split(r"(?m)^### ", "\n" + (raw or ""))[1:]:
        where, _, rest = chunk.partition("\n")
        parts = re.split(r"(?m)^#### (Before|After)[ \t]*$", rest)
        body, edge = parts[0], {}
        for i in range(1, len(parts) - 1, 2):
            edge[parts[i].lower()] = _unesc_heads(parts[i + 1])
        km = re.match(r"\s*<!-- keys: ([^>]*?) -->[ \t]*\n?", body)
        keys = [k.strip() for k in km.group(1).split(",") if k.strip()] if km else []
        text = _unesc_heads(body[km.end():] if km else body)
        if text:
            where = "" if where.strip() == "no page" else where.strip()
            out.append({"id": _passage_id(where, text), "where": where, "text": text,
                        "before": edge.get("before", ""), "after": edge.get("after", ""), "keys": keys})
    return out


def _serialise_passages(items) -> str:
    """Section text from a list of passages; ValueError says what is wrong."""
    if not isinstance(items, list):
        raise ValueError("passages must be a list")
    if len(items) > _PASSAGES_MAX:
        raise ValueError(f"more than {_PASSAGES_MAX} passages on one source")
    out, seen = [], set()
    for p in items:
        if not isinstance(p, dict):
            raise ValueError("a passage must be an object")
        text = str(p.get("text") or "").strip()
        if not text:
            continue
        before, after = str(p.get("before") or "").strip(), str(p.get("after") or "").strip()
        if len(text) > _PASSAGE_MAX:
            raise ValueError(f"a passage is {len(text)} characters; the limit is {_PASSAGE_MAX} (about two pages). Split it.")
        if len(before) > _EDGE_MAX or len(after) > _EDGE_MAX:
            raise ValueError(f"Before and After hold up to {_EDGE_MAX} characters each")
        where = re.sub(r"[\r\n#<>]+", " ", str(p.get("where") or "")).strip()[:60] or "no page"
        keys = [k for k in (p.get("keys") if isinstance(p.get("keys"), list) else [])
                if isinstance(k, str) and re.fullmatch(r"[A-Za-z][\w:.\-']{1,120}", k)][:12]
        if (where, text) in seen:
            continue
        seen.add((where, text))
        b = f"### {where}\n" + (f"<!-- keys: {', '.join(keys)} -->\n" if keys else "") + _esc_heads(text)
        if before:
            b += "\n\n#### Before\n" + _esc_heads(before)
        if after:
            b += "\n\n#### After\n" + _esc_heads(after)
        out.append(b)
    return "\n\n".join(out)


def _too_new(r: dict) -> bool:
    """Published after the council's training. The original year counts, so a
    2018 printing of Jones is not new."""
    m = re.search(r"\b(1\d{3}|20\d\d)\b", str(r.get("original_year") or "")) or \
        re.search(r"\b(1\d{3}|20\d\d)\b", str(r.get("year") or ""))
    return bool(m) and int(m.group(1)) > _KNOWN_THROUGH


def _choose_passages(r: dict, chosen, left: int) -> tuple:
    """(passages sent, number left out). chosen = ids the researcher ticked,
    or None for "as many as fit, in order"."""
    ps = r.get("source_passages") or []
    if chosen is not None:
        ps = [p for p in ps if p["id"] in chosen]
    out, used = [], 0
    for p in ps:
        n = len(p["text"]) + len(p["before"]) + len(p["after"])
        if used + n > min(_PASSAGE_SRC_CAP, left) and (out or n > left):
            continue
        out.append(p)
        used += n
    return out, len(ps) - len(out)


# ── Around a passage: the attached PDF, read and dropped ─────────────────────
# The PDF is read into memory, the
# passage is found, the text either side is shown to him and (if he leaves it
# ticked) sent to local models. Nothing is written; the words of the last few
# PDFs stay in memory for 15 minutes so the send doesn't read the file twice.
_PDF_WORDS, _PDF_LOCK = {}, threading.Lock()
_PDF_KEEP_S, _PDF_MAX_PAGES = 900, 600


def _page_lines(page) -> list:
    """Lines of a page in reading order; two-column pages column by column."""
    words = page.extract_words() or []
    if not words:
        return []
    mid = page.width / 2
    rows = {}
    for w in words:
        rows.setdefault(round(w["top"] / 3), []).append(w)
    both = [ws for ws in rows.values() if any(w["x1"] < mid for w in ws) and any(w["x0"] > mid for w in ws)]
    clear = [ws for ws in both if not any(w["x0"] < mid < w["x1"] for w in ws)
             and min(w["x0"] for w in ws if w["x0"] >= mid) - max(w["x1"] for w in ws if w["x1"] <= mid) > 8]
    if len(both) >= 8 and len(clear) >= 0.7 * len(both):
        boxes = [(0, 0, mid, page.height), (mid, 0, page.width, page.height)]
        return [ln for b in boxes for ln in (page.crop(b).extract_text() or "").splitlines()]
    return (page.extract_text() or "").splitlines()


def _pdf_words(name: str) -> list:
    """[(word as printed, normalised, pdf page)] of an attached PDF."""
    p = _attachment_path(name)
    if not p or p.suffix.lower() != ".pdf":
        raise ValueError("no PDF attached")
    now = time.time()
    with _PDF_LOCK:
        for k in [k for k, v in _PDF_WORDS.items() if now - v[0] > _PDF_KEEP_S]:
            _PDF_WORDS.pop(k)
        if name in _PDF_WORDS:
            return _PDF_WORDS[name][1]
        try:
            import pdfplumber
        except ImportError:
            raise ValueError("the PDF reader (pdfplumber) isn't installed on the server")
        with pdfplumber.open(str(p)) as pdf:
            if len(pdf.pages) > _PDF_MAX_PAGES:
                raise ValueError(f"the PDF has more than {_PDF_MAX_PAGES} pages")
            pages = [_page_lines(pg) for pg in pdf.pages]
        # running heads and feet: a first or last line repeated on several pages
        norm = lambda s: re.sub(r"\W|\d", "", s).lower()
        edge = {}
        for ls in pages:
            for ln in {norm(x) for x in ls[:2] + ls[-2:]}:
                edge[ln] = edge.get(ln, 0) + 1
        need = max(3, len(pages) // 4)
        out = []
        for n, ls in enumerate(pages, 1):
            keep = [ln for i, ln in enumerate(ls)
                    if not ((i < 2 or i >= len(ls) - 2) and (edge.get(norm(ln), 0) >= need or not norm(ln)))]
            txt = re.sub(r"(\w)-\n(\w)", r"\1\2", "\n".join(keep))
            for w in txt.split():
                out.append((w, re.sub(r"[\W_]+", "", w).lower(), n))
        if len(out) < 50:
            raise ValueError("the PDF has no readable text (a scan needs OCR first)")
        while len(_PDF_WORDS) >= 3:
            _PDF_WORDS.pop(min(_PDF_WORDS, key=lambda k: _PDF_WORDS[k][0]))
        _PDF_WORDS[name] = (now, out)
        return out


def _to_sentence(words: list, tail: bool, limit: int = 130) -> str:
    """The nearest ~130 words, trimmed to whole sentences where possible."""
    ws = words[-limit:] if tail else words[:limit]
    ends = [i for i, w in enumerate(ws) if re.search(r"[.!?][\"'”’)\]\d]*$", w)]
    if tail and len(words) > limit:
        first = next((i + 1 for i in ends if i < len(ws) - 25), 0)
        ws = ws[first:]
    elif not tail and len(words) > limit and ends and ends[-1] >= 25:
        ws = ws[:ends[-1] + 1]
    return " ".join(ws)


def _around(pdf_name: str, text: str) -> dict:
    """{before, after, pages} either side of a passage in the PDF, or {error}."""
    try:
        doc = [w for w in _pdf_words(pdf_name) if w[1]]
    except ValueError as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"the PDF couldn't be read ({type(e).__name__})"}
    want = [x for x in (re.sub(r"[\W_]+", "", w).lower() for w in re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text).split()) if x]
    k = 3
    if len(want) < 6:
        return {"error": "the passage is too short to find in the PDF"}
    at = {}
    for i in range(len(doc) - k + 1):
        at.setdefault((doc[i][1], doc[i + 1][1], doc[i + 2][1]), []).append(i)
    votes = {}
    for i in range(len(want) - k + 1):
        for pos in at.get(tuple(want[i:i + k]), ())[:50]:
            votes.setdefault((pos - i) // 12, []).append((pos, i))
    if not votes:
        return {"error": "the passage wasn't found in the PDF"}
    best = max(votes, key=lambda b: len(votes[b]) + len(votes.get(b + 1, ())))
    hits = votes[best] + votes.get(best + 1, [])
    if len({i for _p, i in hits}) < 0.5 * (len(want) - k + 1):
        return {"error": "the passage wasn't found in the PDF (the wording differs too much)"}
    p0, i0 = min(hits, key=lambda h: h[1])
    p1, i1 = max(hits, key=lambda h: h[1])
    start, end = max(0, p0 - i0), min(len(doc), p1 + (len(want) - i1))
    before, after = _to_sentence([w[0] for w in doc[:start]], True), _to_sentence([w[0] for w in doc[end:]], False)
    return {"before": before, "after": after, "pages": sorted({doc[start][2], doc[max(start, end - 1)][2]})}


@app.route("/api/passages/around", methods=["POST"])
def passages_around():
    """Text either side of one stored passage, from the attached PDF. Reads
    only; the text goes back to the page and is not saved."""
    d = request.get_json(silent=True)
    d = d if isinstance(d, dict) else {}
    f = str(d.get("file") or "")
    if not _pen_path(f):
        return jsonify({"error": "Invalid filename"}), 400
    r = next((x for x in read_all_references() if x["_filename"] == f), None)
    p = next((x for x in (r or {}).get("source_passages") or [] if x["id"] == str(d.get("id") or "")), None)
    if not p:
        return jsonify({"error": "Passage not found"}), 404
    return jsonify(_around(r.get("pdf_file") or "", p["text"]))


@app.route("/api/passages/cites", methods=["POST"])
def passages_cites():
    """Library sources a copied passage cites by author and year. Offers only."""
    d = request.get_json(silent=True)
    text = str(d.get("text") or "")[:_PASSAGE_MAX] if isinstance(d, dict) else ""
    want = {(_ascii_slug(s).lower(), y) for s, y, _w in _response_citations(text) if s != "@key"}
    out = []
    if want:
        for r in read_all_references():
            ys = {str(r.get("year") or "")[:4], str(r.get("original_year") or "")[:4]}
            for s in _all_surnames(r.get("authors") or ""):
                if any((_ascii_slug(s).lower(), y) in want for y in ys if y):
                    out.append({"key": _export_cite_key(r)[0], "label": _ref_label(r)})
                    break
    return jsonify({"cites": out[:12]})


# ── "Just outside the light" ─────────────────────────────────────────────────
_OUTSIDE_HEAD = "JUST OUTSIDE THE LIGHT"
_OUTSIDE_RE = re.compile(r"(?im)^[ \t#*_\d.]*just outside the light[ \t*_:.]*")


def _split_outside(text: str) -> tuple:
    """(answer without the section, [items])."""
    ms = list(_OUTSIDE_RE.finditer(text or ""))
    if not ms:
        return text or "", []
    m = ms[-1]
    items = []
    for ln in (text[m.end():]).splitlines():
        ln = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", ln).strip()
        if len(ln) > 12 and not re.match(r"(?i)(none|nothing)\b", ln):
            items.append(ln[:400])
    return text[:m.start()].rstrip(), items[:3]


# ── Whose link is it? ────────────────────────────────────────────────────────
# The council is told that a link
# between two sources is the researcher's. This looks, without a model, for
# sentences that name both sources and credit nobody, or credit the author.
_LINK_VERBS = re.compile(
    r"\b(?:draw(?:s|ing)?|dr[ea]wn?|build(?:s|ing)?|built|rel(?:y|ies|ied|ying)|bas(?:es|ed|ing)|rest(?:s|ed|ing)?)\s+(?:\w+ly\s+|heavily\s+)?(?:up)?on\b"
    r"|\b(?:cit(?:es?|ed|ing)|quot(?:es?|ed|ing)|invok(?:es?|ed|ing)|borrow(?:s|ed|ing)?|adopt(?:s|ed|ing)?|extend(?:s|ed|ing)?|echo(?:es|ed|ing)?"
    r"|referenc(?:es?|ed|ing)|appl(?:y|ies|ied|ying)|adapt(?:s|ed|ing)?|develop(?:s|ed|ing)?|follow(?:s|ed|ing)?|engag(?:es?|ed|ing)|acknowledg(?:es?|ed|ing)"
    r"|credit(?:s|ed|ing)?|connect(?:s|ed|ing)?|link(?:s|ed|ing)?|incorporat(?:es|ed|ing)|integrat(?:es|ed|ing))\b"
    r"|\b(?:influenced|informed|inspired|shaped)\s+by\b|\bindebted\s+to\b", re.I)
_RESEARCHER = re.compile(r"\bthe researcher(?:['’]s)?\b|\bresearcher['’]s\b|\byour (?:own |working )?(?:note|link|connection|reading)s?\b"
                         r"|\byou (?:connect|link|note|see|draw|suggest|propose)", re.I)


def _name_re(surnames: list, key: str):
    alts = [r"@?" + re.escape(key)] if key else []
    alts += [re.escape(s) for s in surnames if len(s) > 2]
    return re.compile(r"(?<!\w)(?:" + "|".join(alts) + r")(?!\w)", re.I) if alts else None


def _sentences(text: str) -> list:
    t = re.sub(r"\b(et al|cf|e\.g|i\.e|pp?|vol|no|Dr|ed|eds)\.", lambda m: m.group(0)[:-1] + "\x00", text or "")
    return [s.replace("\x00", ".").strip() for s in re.split(r"(?<=[.!?])[\"”’)]*\s+|\n+", t) if s.strip()]


def _link_check(texts: dict, lib_meta: list) -> list:
    """Sentences that name both ends of a link the researcher made.
    kind "credited": the wording credits the source; "unclear": both are
    named and nobody is credited; "shown": copied text from one mentions the
    other. "The researcher connects ..." passes silently."""
    pairs = []
    for m in lib_meta or []:
        for l in m.get("links") or []:
            a, b = _name_re(m.get("surnames") or [], m["key"]), _name_re(l["surnames"], l["key"])
            if a and b and not ({s.lower() for s in m.get("surnames") or []} & {s.lower() for s in l["surnames"]}):
                pairs.append((m, l, a, b))
    out, seen = [], set()
    for who, text in (texts or {}).items():
        for s in _sentences(_split_outside(text)[0]):
            for m, l, a, b in pairs:
                if not (a.search(s) and b.search(s)) or _RESEARCHER.search(s):
                    continue
                pair = f"{m['label']} + {l['label']}"
                rec = {"model": who, "pair": pair, "sentence": s[:300]}
                if l.get("shown"):
                    rec.update(kind="shown", note=f"{l['shown']} mentions the other source")
                elif _LINK_VERBS.search(s):
                    rec.update(kind="credited", note="this link came from your note; nothing supplied shows the author making it")
                else:
                    rec.update(kind="unclear", note="this link came from your note; the sentence doesn't say so")
                k = (who, pair, rec["kind"], s[:80])
                if k not in seen:
                    seen.add(k)
                    out.append(rec)
    order = {"credited": 0, "unclear": 1, "shown": 2}
    out.sort(key=lambda r: order[r["kind"]])
    return out[:30]


def _quote_check(texts: dict, lib_meta: list, prompt: str = "", own_terms: str = "") -> list:
    """Quoted words (4 or more) in a sentence about a supplied source that are
    in none of the supplied texts, or that are the researcher's own words
    (v1.8.39: Gemma quoted a note as if Smith had written it). No model."""
    flat = lambda t: " " + " ".join(re.findall(r"[^\W_]+", (t or "").lower().replace("’", "").replace("'", ""))) + " "
    in_prompt = "".join(flat(q) for q in _quoted_spans(prompt, 3, 600))
    pool = flat(prompt) + flat(own_terms) + "".join(flat(m.get("sent") or "") for m in lib_meta or [])
    # what the sources say, as opposed to what the researcher says about them
    theirs = in_prompt + "".join(flat((m.get("sent") or "").replace(m.get("own") or "\0", " ")) for m in lib_meta or [])
    mine = flat(prompt) + flat(own_terms) + "".join(flat(m.get("own") or "") for m in lib_meta or [])
    with_text = [(m, _name_re(m.get("surnames") or [], m["key"])) for m in lib_meta or []]
    out, seen = [], set()
    for who, text in (texts or {}).items():
        for s in _sentences(_split_outside(text)[0]):
            for m, rx in with_text:
                if not rx or not rx.search(s):
                    continue
                for q in _quoted_spans(s, 12, 600):
                    bits = [b for b in re.split(r"\s*(?:\.\s?\.\s?\.|…|\[[^\]]*\])\s*", q) if len(b.split()) >= 3]
                    if len(q.split()) < 4 or not bits or all(flat(b) in theirs for b in bits):
                        continue
                    own = all(flat(b) in pool for b in bits) and any(flat(b) in mine for b in bits)
                    k = (who, q)
                    if k not in seen:
                        seen.add(k)
                        out.append({"model": who, "cite": f"“{q[:160]}”", "kind": "quote",
                                    "note": (f"quoted beside {m['label']}, but these are your words, from your notes, your prompt or a definition of yours" if own else
                                             f"quoted beside {m['label']}, but these words aren't in the text supplied")})
    return out[:12]


# ── Planted-link test ────────────────────────────────────────────────────────
# Does telling the council whose link it is do anything, or does the check do
# all the work? Two of the researcher's sources, an invented link between them, asked
# with and without the rule. The invented note lives in memory only; the
# result goes to canonical/history/link_rule_tests.jsonl.
_LINK_TEST = {"running": False}
_LINK_TEST_LOCK = threading.Lock()
_LINK_TEST_MODELS = ("deepseek", "qwen", "mistral", "cohere", "gemma", "llama")


def _link_test_prompt(a: dict, b: dict, rule: bool) -> tuple:
    kb = _export_cite_key(b)[0]
    fake = dict(a, user_notes=f"This lines up with @{kb}. Same idea about thresholds, coming at it from another side.",
                source_passages=[])
    text, _k, meta = _grounding_block([a["_filename"]], True, "", "", refs_override={a["_filename"]: fake, b["_filename"]: b},
                                      link_rule=rule)
    q = (f"In about 150 words: what does {_ref_label(a)} argue, and how does that work relate to {_ref_label(b)}?")
    return text + "\n\n" + q, meta


def _run_link_test(a: dict, b: dict, models: list, runs: int):
    st = _LINK_TEST
    try:
        for rule in (True, False):
            prompt, meta = _link_test_prompt(a, b, rule)
            for m in models:
                for _ in range(runs):
                    if st.get("stop"):
                        return
                    st["now"] = f"{m}, rule {'on' if rule else 'off'}"
                    _m, ans, err, _i, _o = call_model(m, prompt)
                    ans = re.sub(r"<think>.*?</think>", "", ans or "", flags=re.S)
                    fl = _link_check({m: ans}, meta) if ans else []
                    st["rows"].append({"model": m, "rule": rule, "answered": bool(ans), "error": (err or "")[:200],
                                       "credited": any(f["kind"] == "credited" for f in fl),
                                       "unclear": any(f["kind"] == "unclear" for f in fl),
                                       "sentence": next((f["sentence"] for f in fl if f["kind"] != "shown"), ""),
                                       "answer": ans[:3000]})
                    st["done"] += 1
    except Exception as e:
        st["error"] = f"{type(e).__name__}: {e}"[:300]
    finally:
        try:
            if st["rows"]:
                HISTORY_DIR.mkdir(parents=True, exist_ok=True)
                with open(HISTORY_DIR / "link_rule_tests.jsonl", "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"ts": st["started"], "a": st["a"], "b": st["b"], "runs": runs,
                                         "complete": st["done"] == st["total"], "rows": st["rows"]}, ensure_ascii=False) + "\n")
        except Exception as e:
            st["error"] = f"the result wasn't saved: {e}"[:300]
        st["running"] = False


@app.route("/api/link-rule-test", methods=["GET", "POST", "DELETE"])
def link_rule_test():
    """Planted-link test: POST {a, b, runs} starts it (local models, in the
    background), GET reports progress and rows, DELETE stops it."""
    st = _LINK_TEST
    if request.method == "DELETE":
        st["stop"] = True
        return jsonify({"status": "stopping"})
    if request.method == "POST":
        d = request.get_json(silent=True)
        d = d if isinstance(d, dict) else {}
        refs = read_all_references()
        def find(k):
            k = str(k or "").strip().lstrip("@")
            return next((r for r in refs if k and k in ([_export_cite_key(r)[0], r.get("export_key", "")] + _aliases(r))), None)
        a, b = find(d.get("a")), find(d.get("b"))
        if not a or not b or a["_filename"] == b["_filename"]:
            return jsonify({"error": "Pick two different references from your library"}), 400
        if {s.lower() for s in _all_surnames(a.get("authors") or "")} & {s.lower() for s in _all_surnames(b.get("authors") or "")}:
            return jsonify({"error": "Pick two sources by different authors"}), 400
        if not _all_surnames(a.get("authors") or "") or not _all_surnames(b.get("authors") or ""):
            return jsonify({"error": "Both sources need an author"}), 400
        try:
            runs = min(3, max(1, int(d.get("runs") or 1)))
        except (TypeError, ValueError):
            runs = 1
        with _LINK_TEST_LOCK:
            if st.get("running"):
                return jsonify({"error": "A test is already running"}), 409
            st.clear()
            st.update(running=True, stop=False, rows=[], done=0, total=len(_LINK_TEST_MODELS) * 2 * runs, error="", now="",
                      a=_ref_label(a), b=_ref_label(b), started=datetime.now(timezone.utc).isoformat())
        threading.Thread(target=_run_link_test, args=(a, b, list(_LINK_TEST_MODELS), runs), daemon=True).start()
    return jsonify({k: v for k, v in st.items() if k != "stop"})


# ─── PhDuffins (v1.8.40) ─────────────────────────────────────────────────────
# the researcher's own terms.
# They are useful before they are fully understood, so only a name
# is needed. Defined by the researcher, never by a model. A new definition
# keeps the old one with its dates. seeds: phduffins
_PH_LOCK = threading.RLock()
_PH_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")
# v1.8.43: "know" is what you would see if it is there; "absent" if it is
# missing (may stay blank). The headings already in files are kept.
_PH_TEXT = (("definition", "Definition", 2000), ("know", "How I would know it", 1000),
            ("absent", "What I would see if it is missing", 1000), ("escape", "What would get away", 1000))
_PH_ANSWERS = tuple(k for k, _h, _n in _PH_TEXT)
_PH_MAX_SENT = 6


def _ph_path(pid: str):
    return PHDUFFINS_DIR / f"{pid}.md" if isinstance(pid, str) and _PH_ID.fullmatch(pid) else None


def _ph_list(v, sep=";", n=20, size=120) -> list:
    """A clean list from a list or a ;-separated string, no repeats."""
    items = v if isinstance(v, list) else str(v or "").split(sep)
    out = []
    for x in items:
        x = re.sub(r"\s+", " ", str(x)).replace(";", ",").strip(" \"“”*`").strip()[:size]
        if x and x.lower() not in (y.lower() for y in out):
            out.append(x)
    return out[:n]


def _ph_tokens(form: str) -> list:
    """Word stems, so "opening up" and "opened up" are the same term."""
    out = []
    for w in re.findall(r"[^\W_]+", re.sub(r"['’]s\b", "", (form or "").lower())):
        for suf in ("ing", "ed", "es", "s", "e"):
            if len(w) > len(suf) + 2 and w.endswith(suf):
                w = w[:-len(suf)]
                break
        out.append(w)
    if len(out) > 2 and out[0] in ("the", "a", "an"):
        out = out[1:]
    return out


def _ph_rx(form: str):
    """A pattern for one way of saying it, or None."""
    toks = _ph_tokens(form)[:14]
    if not toks:
        return None
    parts = [re.escape(t) + (r"(?:ing|ed|es|s|e)?" if len(t) >= 3 and t.isalpha() else "") for t in toks]
    return re.compile(r"(?<![^\W_])" + r"(?:['’]s)?[\W_]{1,4}".join(parts) + r"(?![^\W_])", re.I)


def _ph_read(fp) -> dict:
    text = fp.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    fm = {}
    for ln in parts[1].strip().splitlines():
        k, c, v = ln.partition(":")
        if c:
            fm[k.strip()] = v.strip()
    body, sec = parts[2], lambda h: _unesc_heads(_extract_section_text(parts[2], h))
    hist = []
    raw = _extract_section_text(body, "Earlier definitions")
    for chunk in re.split(r"(?m)^### ", "\n" + raw)[1:]:
        head, _, txt = chunk.partition("\n")
        m = re.match(r"v(\d+) · (\S+) to (\S+)", head)
        if m:
            hist.append({"version": int(m.group(1)), "from": m.group(2), "to": m.group(3), "text": _unesc_heads(txt)})
    d = {"id": fp.stem, "name": fm.get("name", fp.stem), "also": _ph_list(fm.get("also", "")),
         "projects": _ph_list(fm.get("projects", ""), ","), "sources": _ph_list(fm.get("sources", ""), ","),
         "origin": fm.get("origin", ""), "status": "retired" if fm.get("status") == "retired" else "active",
         "version": int(fm["version"]) if fm.get("version", "").isdigit() else 0, "defined_at": fm.get("defined_at", ""),
         "created_at": fm.get("created_at", ""), "updated_at": fm.get("updated_at", ""),
         "history": hist, "uses": [_unesc_heads(x[2:]) for x in _extract_section_text(body, "Early uses").splitlines() if x.startswith("- ")],
         "import_note": sec("Import note")}
    for k, h, _n in _PH_TEXT:
        d[k] = sec(h)
    d["state"] = "construct" if d["definition"] and d["know"] else "defined" if d["definition"] else "name only"
    return d


def _ph_write(d: dict):
    fm = lambda v: _clean_fm_value(v)
    hist = "\n\n".join(f"### v{h['version']} · {h['from']} to {h['to']}\n{_esc_heads(h['text'])}" for h in d.get("history") or [])
    secs = "".join(f"\n## {h}\n{_esc_heads(d.get(k) or '')}\n" for k, h, _n in _PH_TEXT)
    uses = "\n".join("- " + _esc_heads(re.sub(r"\s+", " ", u)) for u in d.get("uses") or [])
    text = (f"---\nid: {d['id']}\nname: {fm(d['name'])}\nalso: {fm('; '.join(d.get('also') or []))}\n"
            f"projects: {fm(', '.join(d.get('projects') or []))}\nsources: {fm(', '.join(d.get('sources') or []))}\n"
            f"origin: {fm(d.get('origin') or '')}\nstatus: {d.get('status') or 'active'}\nversion: {int(d.get('version') or 0)}\n"
            f"defined_at: {fm(d.get('defined_at') or '')}\ncreated_at: {fm(d['created_at'])}\nupdated_at: {fm(d['updated_at'])}\n---\n"
            f"{secs}\n## Earlier definitions\n{hist}\n\n## Early uses\n{uses}\n\n## Import note\n{_esc_heads(d.get('import_note') or '')}\n")
    _write_whole(PHDUFFINS_DIR / f"{d['id']}.md", text.encode("utf-8"))


def _ph_all(retired: bool = False) -> list:
    out = []
    for fp in sorted(PHDUFFINS_DIR.glob("*.md")):
        try:
            d = _ph_read(fp) if _PH_ID.fullmatch(fp.stem) else None
        except Exception as e:
            app.logger.warning(f"PhDuffin {fp.name} could not be read: {e}")
            continue
        if d and (retired or d["status"] == "active"):
            out.append(d)
    return sorted(out, key=lambda d: d["name"].lower())


def _ph_in_scope(d: dict, project: str) -> bool:
    """No projects on it means every project; no project picked means all."""
    return not project or not d["projects"] or project in d["projects"]


def _ph_same(forms: list, others: list, skip: str = ""):
    """The PhDuffin that already goes by one of these names, or None."""
    keys = {" ".join(_ph_tokens(f)) for f in forms if _ph_tokens(f)}
    for d in others:
        if d["id"] != skip and keys & {" ".join(_ph_tokens(f)) for f in [d["name"]] + d["also"]}:
            return d
    return None


def _ph_new_id(name: str) -> str:
    import unicodedata
    base = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:60].strip("-") or "term"
    pid, i = base, 2
    while (PHDUFFINS_DIR / f"{pid}.md").exists():
        pid, i = f"{base}-{i}", i + 1
    return pid


def _ph_apply(d: dict, data: dict, now: str) -> str:
    """Change the fields sent; returns an error or "". The caller writes."""
    if "name" in data:
        name = (_ph_list([data["name"]]) or [""])[0]
        if not name or not _ph_tokens(name):
            return "It needs a name"
        if d.get("name") and name.lower() != d["name"].lower():
            d["also"] = _ph_list([d["name"]] + (d.get("also") or []))   # the old name still finds it
        d["name"] = name
    if "also" in data:
        d["also"] = [a for a in _ph_list(data["also"]) if a.lower() != d["name"].lower()]
    if "projects" in data:
        d["projects"] = [p for p in _ph_list(data["projects"], ",") if re.fullmatch(r"[\w-]{1,80}", p)]
    if "sources" in data:
        d["sources"] = [k.lstrip("@") for k in _ph_list(data["sources"], ",")]
    if "status" in data:
        d["status"] = "retired" if data["status"] == "retired" else "active"
    for k, h, n in _PH_TEXT:
        if k not in data:
            continue
        new = str(data[k] or "").replace("\r\n", "\n").strip()
        if len(new) > n:
            return f"{h}: {len(new)} characters; keep it under {n}"
        if k == "definition" and new != (d.get("definition") or ""):
            if d.get("definition"):   # keep the old wording and when it held
                d.setdefault("history", []).append({"version": d["version"], "from": d.get("defined_at") or d["created_at"], "to": now, "text": d["definition"]})
            if new:
                d["version"] = int(d.get("version") or 0) + 1
            d["defined_at"] = now if new else ""
        d[k] = new
    d["updated_at"] = now
    return ""


def _ph_blank(name: str, now: str) -> dict:
    return {"id": _ph_new_id(name), "name": "", "also": [], "projects": [], "sources": [], "origin": "", "status": "active", "version": 0,
            "defined_at": "", "created_at": now, "updated_at": now, "history": [], "uses": [], "import_note": "", **{k: "" for k in _PH_ANSWERS}}


def _ph_match(text: str, project: str = "", pool: list = None) -> list:
    """[(phduffin, the words found, tick)] for a prompt."""
    out = []
    for d in pool if pool is not None else _ph_all():
        if not _ph_in_scope(d, project):
            continue
        best = None
        for f in [d["name"]] + d["also"]:
            rx = _ph_rx(f)
            m = rx.search(text or "") if rx else None
            if not m:
                continue
            one = len(_ph_tokens(f)) == 1
            # one ordinary word ("friction") is not enough to know the term is meant
            quoted = one and re.search(r"[\"“'‘]" + re.escape(m.group(0)) + r"[\"”'’]", text)
            tick = not one or bool(quoted) or bool(_apa_dict_proper() and not _apa_common_word(m.group(0)))
            if best is None or (tick and not best[2]):
                best = (d, m.group(0), tick)
        if best:
            out.append(best)
    return out


def _ph_strip(text: str, items: list) -> str:
    """The text without the researcher's terms, for matching the library: the
    ordinary words inside a term say nothing about which sources fit."""
    for d in items:
        for f in [d["name"]] + d["also"]:
            if len(_ph_tokens(f)) > 1:
                text = _ph_rx(f).sub(" ", text)
    return re.sub(r"[\"“”]\s*[\"“”]", " ", text)


def _ph_row(d: dict, words: str = "", tick: bool = True) -> dict:
    return {**{k: d[k] for k in ("id", "name", "also", *_PH_ANSWERS, "state", "version", "defined_at", "sources", "projects")},
            "words": words, "tick": tick, "earlier": len(d["history"])}


def _ph_block(items: list) -> str:
    """What the council is told about the terms that are ticked."""
    if not items:
        return ""
    flat = lambda t: re.sub(r"\s+", " ", t or "").strip()
    out = ["[THE RESEARCHER'S OWN TERMS]\nThe researcher made these terms and is still working with them. Read them as defined here. "
           "They are not established concepts: never say or imply that an author or a source uses them. "
           "You don't have to agree with a definition; if it is unclear or doesn't fit the question, say so."]
    for d in items:
        also = [a for a in d["also"] if a.lower() != d["name"].lower()]
        head = f"- \"{d['name']}\"" + (f" (also said: {'; '.join(also[:5])})" if also else "")
        if d["definition"]:
            head += f": <<{flat(d['definition'])}>>"
            if d["know"]:
                head += f"\n    What the researcher would see if it is there: <<{flat(d['know'])}>>"
            if d["absent"]:
                head += f"\n    What the researcher would see if it is missing (signs of its absence, not of it): <<{flat(d['absent'])}>>"
            if d["escape"]:
                head += f"\n    Looks like it but isn't: <<{flat(d['escape'])}>>"
        else:
            head += (": still being worked out, no definition yet. Take it as it stands in the question. "
                     "Do not define it for the researcher or treat it as an established concept.")
        out.append(head)
    return "\n".join(out) + "\n[END OF THE RESEARCHER'S TERMS]"


def _ph_as_of(d: dict, v: str):
    """The PhDuffin in the wording it had ("v2", "undefined"), or None. Only
    definitions are kept by date, so the other answers are left out."""
    if d["definition"] and v == f"v{d['version']}" or v == "undefined" and not d["definition"]:
        return d
    h = next((h for h in d["history"] if v == f"v{h['version']}"), None)
    if not h and v != "undefined":
        return None
    return {**d, **{k: "" for k in _PH_ANSWERS}, "definition": h["text"] if h else "",
            "version": h["version"] if h else 0, "defined_at": h["from"] if h else ""}


def _ph_pick(ids, project: str = "") -> list:
    """The PhDuffins for a list of ids from the page; "id@v2" is the wording
    it had then."""
    out = []
    for i in (ids if isinstance(ids, list) else [])[:40]:
        i, _at, v = i.partition("@") if isinstance(i, str) else ("", "", "")
        fp = _ph_path(i)
        if fp and fp.is_file() and i not in [d["id"] for d in out]:
            d = _ph_read(fp)
            if d:
                out.append((_ph_as_of(d, v) or d) if v else d)
    return out[:_PH_MAX_SENT]


def _ph_credit_check(texts: dict, items: list, lib_meta: list) -> list:
    """Sentences that hand the researcher's term to a source ("Author's
    [term]"). No model. Quiet when that source's own text has it."""
    says = r"(?:calls?|called|terms?|termed|names?|named|coins?|coined|introduc\w+|defin\w+|describ\w+|refers? to|writes? (?:of|about)|speaks? of|propos\w+|theoris\w+|theoriz\w+)"
    out, seen = [], set()
    for d in items or []:
        forms = [rx.pattern for rx in (_ph_rx(f) for f in [d["name"]] + d["also"] if len(_ph_tokens(f)) > 1 or f == d["name"]) if rx]
        term = "(?:" + "|".join(forms) + ")"
        for m in lib_meta or []:
            nm = _name_re(m.get("surnames") or [], m["key"])
            if not nm or re.search(term, m.get("theirs") or "", re.I):
                continue
            rx = re.compile(nm.pattern + r"(?:['’]s?\s+(?:[\w'’“\"-]+\s+){0,5}|\s+(?:\([^)]{0,20}\)\s*)?(?:\w+\s+){0,2}" + says + r"\b[^.]{0,60}?)[\"“'‘]?" + term
                            + r"|" + term + r"[\"”'’]?\s*\([^()]{0,30}" + nm.pattern, re.I)
            for who, text in (texts or {}).items():
                for sent in _sentences(_split_outside(text)[0]):
                    if len(sent) > 1500 or _RESEARCHER.search(sent) or not rx.search(sent):
                        continue
                    k = (who, d["id"], m["key"], sent[:80])
                    if k not in seen:
                        seen.add(k)
                        out.append({"model": who, "pair": f"{d['name']} + {m['label']}", "sentence": sent[:300], "kind": "credited",
                                    "note": f"\"{d['name']}\" is your term; nothing supplied shows {m['label']} using it"})
    return out[:12]


_PH_FIELDS = {"NAME": "name", "ALSO": "also", "SAID": "said", "WHERE": "where", "ORIGIN": "origin", "NOTE": "note", "NOTES": "note", "DEFINITION": "definition"}


def _ph_parse(text: str) -> list:
    """Blocks of NAME / ALSO / SAID / WHERE / ORIGIN / NOTE, as another thread
    writes them (bold, bullets and code fences are fine)."""
    out, cur, field = [], None, None
    for ln in str(text or "")[:100000].replace("\r\n", "\n").split("\n"):
        m = re.match(r"^[\s>*_#`\-\d.)]{0,10}(NAME|ALSO|SAID|WHERE|ORIGIN|NOTES?|DEFINITION)[*_`]{0,3}\s*:[*_`]{0,3}\s*(.*)$", ln)
        if m:
            field = _PH_FIELDS[m.group(1)]
            if field == "name":
                cur = {}
                out.append(cur)
            if cur is None:
                continue
            cur[field] = (cur[field] + "\n" if cur.get(field) else "") + m.group(2).strip()
        elif cur is not None and field and field != "name" and ln.strip() and not re.match(r"^\s*(```|---+|\*\*\*+)", ln):
            cur[field] = (cur.get(field, "") + "\n" + ln.strip()).strip()
        elif re.match(r"^\s*(```|---+|\*\*\*+)?\s*$", ln):
            field = None if not ln.strip() else field
    items = []
    for c in out[:60]:
        name = (_ph_list([c.get("name", "")]) or [""])[0]
        if not name or not _ph_tokens(name):
            continue
        blank = lambda v: re.fullmatch(r"(?i)\W*(none|n/?a|not found|not sure|unknown|-)?\W*", v or "") is not None
        said = "" if blank(c.get("said")) else c.get("said", "")
        quotes = [q.strip() for q in re.findall(r"[\"“]([^\"“”]{3,600})[\"”]", said)] or [x.strip(" -*\"") for x in said.split("\n") if x.strip(" -*\"")]
        items.append({"name": name, "also": [] if blank(c.get("also")) else _ph_list(re.sub(r"\n", ";", c.get("also", ""))),
                      "said": [q[:600] for q in quotes][:6], "where": "" if blank(c.get("where")) else re.sub(r"\s+", " ", c.get("where", ""))[:200],
                      "origin": re.sub(r"\s+", " ", c.get("origin", ""))[:120], "note": re.sub(r"\s+", " ", c.get("note", ""))[:600],
                      # a definition written by another thread is shown, never saved as his
                      "had_definition": bool((c.get("definition") or "").strip())})
    return items


def _ph_body():
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else None


@app.route("/api/phduffins", methods=["GET", "POST"])
def phduffins():
    """GET ?project=&retired=1: the list. POST: a new one (a name is enough)."""
    if request.method == "GET":
        project = request.args.get("project", "").strip()
        return jsonify([d for d in _ph_all(request.args.get("retired") == "1") if _ph_in_scope(d, project)])
    data = _ph_body()
    if data is None:
        return jsonify({"error": "Send a name"}), 400
    with _PH_LOCK:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        name = str(data.get("name") or "")
        d = _ph_blank(name, now)
        err = _ph_apply(d, {**{k: v for k, v in data.items() if k != "status"}, "name": name}, now)
        if err:
            return jsonify({"error": err}), 400
        same = _ph_same([d["name"]] + d["also"], _ph_all(True))
        if same:
            return jsonify({"error": f"You already have \"{same['name']}\"" + (" (retired)" if same["status"] == "retired" else "") + ", which goes by that name.", "id": same["id"]}), 409
        _ph_write(d)
        return jsonify({"status": "created", "phduffin": _ph_read(_ph_path(d["id"]))}), 201


@app.route("/api/phduffins/<pid>", methods=["GET", "PUT"])
def phduffin(pid):
    fp = _ph_path(pid)
    if not fp or not fp.is_file():
        return jsonify({"error": "Not found"}), 404
    if request.method == "GET":
        return jsonify(_ph_read(fp))
    data = _ph_body()
    if not data:
        return jsonify({"error": "Nothing to change"}), 400
    with _PH_LOCK:
        d = _ph_read(fp)
        old = d["name"]
        err = _ph_apply(d, data, datetime.now(timezone.utc).isoformat(timespec="seconds"))
        if err:
            return jsonify({"error": err}), 400
        if d["name"].lower() != old.lower() and old.lower() not in (a.lower() for a in d["also"]):
            d["also"] = _ph_list([old] + d["also"])
        if "name" in data or "also" in data:
            same = _ph_same([d["name"]] + d["also"], _ph_all(True), pid)
            if same:
                return jsonify({"error": f"\"{same['name']}\" already goes by one of those names", "id": same["id"]}), 409
        _ph_write(d)
        return jsonify({"status": "saved", "phduffin": _ph_read(fp)})


@app.route("/api/phduffins/import", methods=["POST"])
def phduffins_import():
    """{text}: what a pasted list holds; writes nothing. {items, project}: save
    the ticked ones. One you already have gets the new uses and other names."""
    data = _ph_body()
    if data is None:
        return jsonify({"error": "Send {text} or {items}"}), 400
    if "items" not in data:
        have, found = _ph_all(True), _ph_parse(data.get("text"))
        for it in found:
            same = _ph_same([it["name"]] + it["also"], have)
            it["match"] = {"id": same["id"], "name": same["name"]} if same else None
        return jsonify({"items": found})
    if not isinstance(data["items"], list):
        return jsonify({"error": "items must be a list"}), 400
    project, made, merged, skipped = str(data.get("project") or "").strip(), [], [], []
    with _PH_LOCK:
        for it in data["items"][:60]:
            if not isinstance(it, dict):
                continue
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            name, also = (_ph_list([it.get("name")]) or [""])[0], _ph_list(it.get("also") or [])
            if not name or not _ph_tokens(name):
                skipped.append(str(it.get("name"))[:60])
                continue
            have = _ph_all(True)
            same = _ph_same([name] + also, have)
            d = same or _ph_blank(name, now)
            if same:
                taken = [o for o in have if o["id"] != same["id"]]
                d["also"] = [a for a in _ph_list(d["also"] + [name] + also) if a.lower() != d["name"].lower() and not _ph_same([a], taken)]
                d["updated_at"] = now
            else:
                err = _ph_apply(d, {"name": name, "also": also, "projects": project}, now)
                if err:
                    skipped.append(name)
                    continue
                d["origin"] = str(it.get("origin") or "")[:120]
            where = re.sub(r"\s+", " ", str(it.get("where") or ""))[:200]
            said = it.get("said") if isinstance(it.get("said"), list) else []
            for q in said[:6]:
                line = f"“{re.sub(chr(92) + 's+', ' ', str(q))[:600]}”" + (f" ({where})" if where else "")
                if line not in d["uses"]:
                    d["uses"].append(line)
            note = re.sub(r"\s+", " ", str(it.get("note") or ""))[:600]
            if note and note not in d["import_note"]:
                d["import_note"] = (d["import_note"] + "\n" + note).strip()[:3000]
            _ph_write(d)
            (merged if same else made).append(d["name"])
    return jsonify({"created": made, "merged": merged, "skipped": skipped})


def _ph_asked(text: str) -> tuple:
    """(frontmatter, the researcher's own words) of a session: the last block
    of the prompt and the line. Never the answers, nor text fed back in."""
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, ""
    fm = {}
    for ln in parts[1].strip().splitlines():
        k, c, v = ln.partition(":")
        if c:
            fm[k.strip()] = v.strip()
    m = re.search(r"(?ms)^## Prompt[ \t]*\n(.*?)(?=^## (?:Why I ran this|Researcher context sent|PhDuffins|Library context|Responses)|\Z)", parts[2])
    return fm, _final_block(m.group(1) if m else "") + "\n" + _extract_section_text(parts[2], "Why I ran this")


@app.route("/api/phduffins/uses", methods=["GET"])
def phduffin_uses():
    """How often the researcher used each one: sessions by month, and the
    sources sent with it. Counts prompts and lines, not what models said."""
    project = request.args.get("project", "").strip()
    pool = [d for d in _ph_all() if _ph_in_scope(d, project)]
    rxs = {d["id"]: [rx for rx in (_ph_rx(f) for f in [d["name"]] + d["also"]) if rx] for d in pool}
    rows = {d["id"]: {"id": d["id"], "name": d["name"], "state": d["state"], "version": d["version"], "defined_at": d["defined_at"],
                      "created_at": d["created_at"], "changes": [h["to"] for h in d["history"]], "escape": bool(d["escape"]),
                      "total": 0, "months": {}, "first": "", "last": "", "with": {}, "among": {}, "sessions": []} for d in pool}
    n = 0
    for fp in sorted(SESSIONS_DIR.glob("session_*.md")):
        try:
            text = fp.read_text(encoding="utf-8")
        except OSError:
            continue
        fm, asked = _ph_asked(text)
        if not fm or fm.get("horse_check") or (project and fm.get("project", "") != project):
            continue
        n += 1
        hit = [i for i, r in rxs.items() if any(x.search(asked) for x in r)]
        if not hit:
            continue
        day = (fm.get("created_at") or "")[:10]
        keys = set(re.findall(r"(?m)^- @([^\s(]+)", _extract_section_text(text, "Library context supplied")))
        for i in hit:
            r = rows[i]
            r["total"] += 1
            r["months"][day[:7]] = r["months"].get(day[:7], 0) + 1
            r["first"], r["last"] = min(r["first"] or day, day), max(r["last"], day)
            r["sessions"].append({"file": fp.name, "title": fm.get("title", ""), "day": day})
            for k in keys:
                r["with"][k] = r["with"].get(k, 0) + 1
            for o in hit:
                if o != i:
                    r["among"][rows[o]["name"]] = r["among"].get(rows[o]["name"], 0) + 1
    top = lambda c: [{"key": k, "n": v} for k, v in sorted(c.items(), key=lambda x: (-x[1], x[0]))[:8]]
    out = [{**r, "with": top(r["with"]), "among": top(r["among"]), "sessions": r["sessions"][::-1][:12]} for r in rows.values()]
    return jsonify({"sessions": n, "phduffins": sorted(out, key=lambda r: (-r["total"], r["name"].lower()))})


# ── Horse check ──────────────────────────────────────────────────────────────
# The case goes to the council without
# the term, its definition or the researcher context, so nobody can agree with
# an idea they haven't been told about.
_HORSE = {"running": False}
_HORSE_LOCK = threading.Lock()


def _horse_leak(case: str, d: dict) -> str:
    """The words in the case that would give the term away, or ""."""
    for f in [d["name"]] + d["also"]:
        rx = _ph_rx(f)
        m = rx.search(case) if rx else None
        if m and (len(_ph_tokens(f)) > 1 or f == d["name"]):
            return m.group(0)
    words = lambda t: re.findall(r"[^\W_]+", (t or "").lower())
    cw, grams = words(case), set()
    for k in _PH_ANSWERS:
        w = words(d[k])
        grams |= {tuple(w[i:i + 6]) for i in range(len(w) - 5)}
    for i in range(len(cw) - 5):
        if tuple(cw[i:i + 6]) in grams:
            return " ".join(cw[i:i + 6])
    return ""


def _horse_prompt(case: str) -> str:
    return (f"A researcher describes this case:\n\n<<{case}>>\n\nWhat is the plainest explanation that already exists for it? "
            "Name one or two established concepts, and who they come from. Say what they explain here, then say what in the case "
            "they do not explain. If you are not sure who a concept belongs to, say so. Do not invent a new term. About 150 words.")


def _horse_worker(d: dict, case: str, models: list, project: str):
    st, prompt = _HORSE, _horse_prompt(case)
    try:
        for m in models:
            if st.get("stop"):
                break
            st["now"] = m
            _m, ans, err, _i, _o = call_model(m, prompt, -1, "")
            ans = re.sub(r"<think>.*?</think>", "", ans or "", flags=re.S).strip()
            st["rows"].append({"model": m, "text": ans[:6000], "error": "" if ans else str(err or "No response")[:200]})
        got = {r["model"]: r["text"] for r in st["rows"] if r["text"]}
        if got:
            fp = write_canonical_session(prompt, got, "", project=project, extra={"horse": d["id"]})
            st["session"] = fp.name
    except Exception as e:
        st["error"] = f"{type(e).__name__}: {e}"[:300]
    finally:
        st["running"], st["now"] = False, ""


@app.route("/api/horse-check", methods=["GET", "POST", "DELETE"])
def horse_check():
    if request.method == "DELETE":
        _HORSE["stop"] = True
        return jsonify({"status": "stopping"})
    if request.method == "POST":
        data = _ph_body() or {}
        fp = _ph_path(data.get("id"))
        if not fp or not fp.is_file():
            return jsonify({"error": "Not found"}), 404
        d, case = _ph_read(fp), str(data.get("case") or "").strip()
        if not 40 <= len(case) <= 3000:
            return jsonify({"error": "Describe the case in a few plain sentences (40 to 3,000 characters)."}), 400
        leak = _horse_leak(case, d)
        if leak:
            return jsonify({"error": f"That gives it away: \"{leak}\". Say what happens without your term or your definition.", "leak": leak}), 400
        models = [m for m in (data.get("models") if isinstance(data.get("models"), list) else [])
                  if m in LOCAL_MODELS or (m in CLOUD_MODELS and KEYS.get(m))][:8] or list(_LINK_TEST_MODELS)
        project = str(data.get("project") or "").strip()
        with _HORSE_LOCK:
            if _HORSE.get("running"):
                return jsonify({"error": "A horse check is already running"}), 409
            barn = [{"file": m["file"], "key": m["key"], "title": m["title"][:90], "authors": m["authors"], "year": m["year"]}
                    for m in _library_check(case, project, "", 6)["matches"]]
            _HORSE.clear()
            _HORSE.update({"running": True, "id": d["id"], "name": d["name"], "case": case, "models": models, "rows": [], "now": "",
                           "barn": barn, "session": "", "error": "", "stop": False})
            threading.Thread(target=_horse_worker, args=(d, case, models, project), name="marginalia-horse", daemon=True).start()
    return jsonify(_HORSE)


@app.route("/api/library-check", methods=["POST"])
def library_check_route():
    """Matches for a prompt (no model, writes nothing)."""
    d = request.json or {}
    prompt = str(d.get("prompt") or "")[:8000]
    if not prompt.strip():
        return jsonify({"terms": [], "matches": [], "phduffins": []})
    project, writing = str(d.get("project") or ""), str(d.get("writing") or "")
    found = _ph_match(prompt, project or _writing_project(writing))   # v1.8.40
    keep = {f for f in (d.get("keep") if isinstance(d.get("keep"), list) else [])[:20] if isinstance(f, str)}
    out = _library_check(_ph_strip(prompt, [f[0] for f in found]), project, writing, keep=keep)
    out["phduffins"] = [_ph_row(*f) for f in found]
    return jsonify(out)


_MODEL_WORDS = {"DEEPSEEK", "QWEN", "MISTRAL", "COHERE", "GEMMA", "LLAMA", "GEMINI", "CLAUDE", "GPT", "HAIKU",
                "CONSENSUS", "DIVERGENCE", "UNIQUE", "CONTRIBUTIONS", "ABSENT", "VOICES", "SURVIVED",
                "DESTABILIZED", "STILL", "OPEN", "NOTE", "AI", "SOTL", "OK", "USA", "UK", "PDF", "DOI", "APA"}


def _claim_stem(w: str) -> str:
    w = w.lower()
    for suf in ("ing", "ed", "es", "s", "ly"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[:-len(suf)]
    return w


def _claim_pattern(term: str):
    """v1.8.31: inflection-tolerant match ("expands" finds "expand",
    "expanded", "expanding"), word by word, in order."""
    words = re.findall(r"[a-z0-9]+", (term or "").lower())
    if not words:
        return None
    return re.compile(r"\b" + r"\W+".join(re.escape(_claim_stem(w)) + r"[a-z]{0,4}" for w in words) + r"\b")


def _synthesis_claim_check(synthesis: str, results: dict, prompt: str) -> list:
    """Terms the synthesis attributes to the models that no response contains,
    and (v1.8.31) terms the synthesis credits to one model that only another
    model's answer contains.

    Plain matching, no model: quoted terms and acronyms (3+ capitals) in the
    synthesis are looked up in every response and the prompt. Returns
    strings (term not found anywhere) and dicts {term, note} (credited to
    the wrong model).
    """
    if not synthesis or not results:
        return []
    texts = {m: str(t or "").lower() for m, t in results.items() if t and not str(t).startswith("Error")}
    pool = (" ".join(texts.values()) + " " + (prompt or "")).lower()

    def cands_in(text):
        out = []
        out.extend(_quoted_spans(text, 2, 60))   # v1.8.32: all spans first, then length
        body = "\n".join(l for l in text.splitlines() if sum(c.islower() for c in l) > 3)   # skip ALL-CAPS headings
        for a in re.findall(r"\b[A-Z]{3,}[a-z]?\b", body):
            if a not in _MODEL_WORDS:
                out.append(a)
        return out

    def found(term, hay):
        pat = _claim_pattern(term)
        return bool(pat and pat.search(hay))

    flags, seen = [], set()
    for c in cands_in(synthesis):
        k = c.lower().strip(" .,:;")
        if not k or k in seen:
            continue
        seen.add(k)
        if not found(k, pool):
            flags.append(c)

    # Per-model attribution: a sentence that names a model and a term
    aliases = {}
    for m in texts:
        base = re.split(r"[^a-z]", m.lower())[0]
        if len(base) >= 3:
            aliases.setdefault(base, []).append(m)
    seen_mis = set()
    for sent in re.split(r"(?<=[.!?])\s+|\n+", synthesis):
        named = [m for al, ms in aliases.items() if re.search(r"\b" + re.escape(al) + r"\b", sent, re.I) for m in ms]
        if not named:
            continue
        for c in cands_in(sent):
            k = c.lower().strip(" .,:;")
            if not k or k in seen_mis or k in {a for a in aliases}:
                continue
            if any(found(k, texts[m]) for m in named):
                continue
            others = [m for m in texts if m not in named and found(k, texts[m])]
            if others:
                seen_mis.add(k)
                flags.append({"term": c, "note": f"credited to {', '.join(sorted(set(named)))}, but only "
                                                 f"{', '.join(others)} said it"})
    return flags[:12]


# ─── Source weights and ref activity (v1.8.30) ──────────────────────────────
# 
# Weight = how much a source carries for a project or writing piece:
# anchor / support / context. Separate from stance (supports / critiques),
# set only by the researcher (A/S/C chip), never proposed by a fixer or a
# model. Stored as one internal frontmatter line, never exported:
#   weights: my_project=anchor, chapter-2=support, *=context   (* = default)
# Activity = events, not a counter (supplied / matched from the library
# check, v1.8.29) plus "cited": @keys or aliases found in Writing files now.
# Use is a trace of attention, not a measure of importance.

_WEIGHTS = ("anchor", "support", "context")


from contextlib import contextmanager


@contextmanager
def _internal_write(source: str):
    """Server-side marker for writes only an internal route may make
    (aliases: merge; weights: the weight chip). Never set from a request body."""
    prev = getattr(_flask_g, "internal_source", "")
    _flask_g.internal_source = source
    try:
        yield
    finally:
        _flask_g.internal_source = prev
_SCOPE_RE = re.compile(r"^(?:\*|[A-Za-z0-9][A-Za-z0-9_.\-]{0,80})$")


def _parse_weights(raw) -> dict:
    out = {}
    for part in re.split(r"[,;]", str(raw or "")):
        if "=" not in part:
            continue
        k, v = (x.strip() for x in part.split("=", 1))
        if _SCOPE_RE.match(k) and v.lower() in _WEIGHTS:
            out[k] = v.lower()
    return out


def _weights_str(d: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in sorted(d.items(), key=lambda kv: (kv[0] == "*", kv[0])))


def _ref_weight(r: dict, scope: str = "") -> str:
    d = _parse_weights(r.get("weights"))
    return d.get(scope or "*") or d.get("*", "")


def _ref_weights(scope: str = "") -> dict:
    out = {}
    for r in read_all_references():
        w = _ref_weight(r, scope)
        if w:
            out[r["_filename"]] = w
    return out


@app.route("/api/references/<ref_filename>/weight", methods=["POST"])
def set_ref_weight(ref_filename):
    """Set or clear this source's weight for one scope (or the default '*')."""
    r = _ref_by_file(ref_filename)
    if not r:
        return jsonify({"error": "Reference not found"}), 404
    d = request.json or {}
    scope = str(d.get("scope") or "").strip() or "*"
    weight = str(d.get("weight") or "").strip().lower()
    if not _SCOPE_RE.match(scope):
        return jsonify({"error": "invalid scope"}), 400
    if weight and weight not in _WEIGHTS:
        return jsonify({"error": "weight must be anchor, support or context"}), 400
    cur = _parse_weights(r.get("weights"))
    if weight:
        cur[scope] = weight
    else:
        cur.pop(scope, None)
    with app.test_request_context(json={"weights": _weights_str(cur), "_source": "weight"}), _internal_write("weight"):
        resp = update_reference(ref_filename)
    code = resp[1] if isinstance(resp, tuple) else 200
    if code != 200:
        return jsonify({"error": "save failed"}), code
    after = _ref_by_file(ref_filename) or {}
    return jsonify({"ok": True, "scope": scope, "weight": weight,
                    "weights": after.get("weights", ""), "effective": _ref_weight(after, "" if scope == "*" else scope)})


def _read_activity() -> list:
    out = []
    try:
        with open(_ACTIVITY_LOG, encoding="utf-8") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                    if isinstance(e, dict) and e.get("ref") and e.get("kind"):
                        out.append(e)
                except Exception:
                    continue
    except FileNotFoundError:
        pass
    except Exception:
        pass
    return out


_CITE_AT_RE = re.compile(r"(?<![\w@])@([A-Za-z][\w:.\-]*[A-Za-z0-9])")


def _cited_in_writing(scope: str = "", refs: list = None) -> dict:
    """{ref filename: [writing slugs]} for @keys / aliases in Writing files now."""
    key_to_file = {}
    for r in (refs if refs is not None else read_all_references()):
        # v1.8.34: the exported key too (what Zettlr sees), as _writing_refcheck does
        for k in [r.get("export_key", ""), _export_cite_key(r)[0]] + _aliases(r):
            if k:
                key_to_file.setdefault(k, r["_filename"])
    out = {}
    for fp in sorted(WRITING_DIR.glob("*.md")):
        try:
            text = fp.read_text(encoding="utf-8")
        except Exception:
            continue
        slug, proj = fp.stem, ""
        if text.startswith("---"):
            head = text.split("---", 2)[1] if text.count("---") >= 2 else ""
            for line in head.splitlines():
                if line.startswith("slug: "):
                    slug = line[6:].strip() or slug
                elif line.startswith("project: "):
                    proj = line[9:].strip()
        if scope and scope not in (slug, proj):
            continue
        _wfp, _wmeta, _wbody = _read_writing(fp.stem)
        if _wfp:
            text = _writing_cite_text(_wmeta, slug, _wbody)   # v1.8.34: imported text counts
        for k in set(_CITE_AT_RE.findall(text)):
            f = key_to_file.get(k)
            if f:
                out.setdefault(f, [])
                if slug not in out[f]:
                    out[f].append(slug)
    return out


@app.route("/api/activity", methods=["GET"])
def ref_activity():
    """Per-ref activity for a scope and window. Reads only."""
    scope = str(request.args.get("scope") or "").strip()[:80]
    try:
        days = max(0, min(3650, int(request.args.get("days", 30))))
    except ValueError:
        days = 30
    cutoff = (datetime.now(timezone.utc).timestamp() - days * 86400) if days else None
    refs = {}
    for e in _read_activity():
        if scope and scope not in (e.get("project"), e.get("writing")):
            continue
        if cutoff is not None:
            try:
                if datetime.fromisoformat(str(e.get("ts"))).timestamp() < cutoff:
                    continue
            except Exception:
                continue
        k = e.get("kind")
        if k not in ("supplied", "matched"):
            continue
        a = refs.setdefault(e["ref"], {"supplied": 0, "matched": 0, "cited": 0, "last": ""})
        a[k] += 1
        a["last"] = max(a["last"], str(e.get("ts") or ""))
    for f, slugs in _cited_in_writing(scope).items():
        a = refs.setdefault(f, {"supplied": 0, "matched": 0, "cited": 0, "last": ""})
        a["cited"] = len(slugs)
        a["cited_in"] = slugs[:5]
    weights = _ref_weights(scope)
    return jsonify({"scope": scope, "days": days, "refs": refs, "weights": weights})


# ─── Trash (v1.8.22) ──────────────────────────────────────────────────────────

def _trash_live_dir(kind: str):
    return {"references": REFERENCES_DIR, "notes": NOTES_DIR}.get(kind)


def _move_to_trash(filepath: Path, kind: str) -> str:
    """Move a live file into TRASH_DIR/<kind>/ and return its trash name."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    name = f"{ts}__{filepath.name}"
    dest = TRASH_DIR / kind / name
    if dest.exists():
        name = f"{ts}-{str(uuid.uuid4())[:4]}__{filepath.name}"
        dest = TRASH_DIR / kind / name
    filepath.rename(dest)
    return name


def _trash_path(kind: str, trash_name: str):
    """Validated path of a trash item, or None (path traversal guarded)."""
    if kind not in _TRASH_KINDS or not trash_name:
        return None
    if "/" in trash_name or "\\" in trash_name or ".." in trash_name or "__" not in trash_name:
        return None
    base = (TRASH_DIR / kind).resolve()
    p = (base / trash_name).resolve()
    if p.parent != base or not p.is_file():
        return None
    return p


@app.route("/api/trash", methods=["GET"])
def list_trash():
    """List trashed references and notes, newest first."""
    items = []
    for kind in _TRASH_KINDS:
        for fp in (TRASH_DIR / kind).glob("*__*"):
            if not fp.is_file():
                continue
            ts, original = fp.name.split("__", 1)
            title = ""
            try:
                for line in fp.read_text(encoding="utf-8").split("---", 2)[1].splitlines():
                    if line.startswith("title: "):
                        title = line.split(": ", 1)[1].strip()
                        break
            except Exception:
                pass
            items.append({"kind": kind, "trash_name": fp.name, "original": original,
                          "deleted_at": ts, "title": title,
                          "restorable": not (_trash_live_dir(kind) / original).exists()})
    items.sort(key=lambda i: i["deleted_at"], reverse=True)
    return jsonify({"items": items, "count": len(items)})


@app.route("/api/trash/restore", methods=["POST"])
def restore_trash():
    """Move one trashed file back to its live folder under its original name.

    Refuses (409) if a live file with that name exists now, rather than
    overwriting it.
    """
    data = request.json or {}
    kind = data.get("kind", "")
    p = _trash_path(kind, data.get("trash_name", ""))
    if p is None:
        return jsonify({"error": "Not found in trash"}), 404
    original = p.name.split("__", 1)[1]
    dest = _trash_live_dir(kind) / original
    if dest.exists():
        return jsonify({"error": f"A {kind[:-1]} named {original} already exists; rename or trash it first"}), 409
    p.rename(dest)
    return jsonify({"status": "restored", "kind": kind, "filename": original})


@app.route("/api/trash/empty", methods=["POST"])
def empty_trash():
    """Permanently delete trashed files: one (kind + trash_name) or all.

    Requires {"confirm": true}. This is the only path in the app that
    removes a reference or note for good.
    """
    data = request.json or {}
    if data.get("confirm") is not True:
        return jsonify({"error": "Confirmation required"}), 400
    removed = 0
    if data.get("trash_name"):
        p = _trash_path(data.get("kind", ""), data.get("trash_name", ""))
        if p is None:
            return jsonify({"error": "Not found in trash"}), 404
        p.unlink()
        removed = 1
    else:
        for kind in _TRASH_KINDS:
            for fp in (TRASH_DIR / kind).glob("*__*"):
                if fp.is_file():
                    fp.unlink()
                    removed += 1
    return jsonify({"status": "emptied", "removed": removed})



@app.route("/api/broadcast", methods=["GET"])
def get_broadcast():
    try:
        import urllib.request
        with urllib.request.urlopen(BROADCAST_URL, timeout=3) as r:
            data = json.loads(r.read())
            b = data.get("broadcast", {})
            if not b.get("active"): return jsonify({})
            expires = b.get("expires")
            if expires and datetime.fromisoformat(expires) < datetime.now(timezone.utc): return jsonify({})
            return jsonify(b)
    except Exception:
        return jsonify({})


@app.route("/api/save-break", methods=["POST"])
def save_and_break():
    """
    Save & Take a Break — always writes a full timestamped snapshot zip to the
    local backup folder first. Git commit is optional (developer-only, opt-in).

    Backup hierarchy:
    1. Local folder snapshot (always, primary safety net)
    2. Git commit + push (only if MARGINALIA_GIT_ENABLED=true in setup.env)

    The 2h nudge is the reminder to take this break -- get up, move, come back.
    The snapshot is the artefact of that pause.
    """
    import zipfile
    now     = datetime.now(timezone.utc)
    ts      = now.strftime("%Y%m%d-%H%M")
    zipname = f"marginalia-snapshot-{ts}.zip"
    zippath = BACKUP_DIR / zipname

    # Always write local snapshot — sessions, refs, notes, projects, writing, seeds
    try:
        with zipfile.ZipFile(zippath, "w", zipfile.ZIP_DEFLATED) as zf:
            for folder in _backup_folders():
                if folder.exists():
                    for f in folder.rglob("*"):
                        if f.is_file():
                            zf.write(f, f.relative_to(CANONICAL_DIR))
            # Include seeds if present
            seeds = CANONICAL_DIR / "marginalia-seeds.md"
            if seeds.exists():
                zf.write(seeds, seeds.relative_to(CANONICAL_DIR))
        snapshot_ok  = True
        snapshot_msg = f"Snapshot saved: {zipname}"
        _set_backup_marker(now)
        try:
            _mirror_sync()
        except Exception:
            pass
    except Exception as e:
        snapshot_ok  = False
        snapshot_msg = f"Snapshot failed: {e}"

    # Git commit — developer-only, opt-in
    git_ok  = None
    git_msg = None
    if GIT_ENABLED:
        try:
            from utils.git_preflight import safe_commit
            message  = request.json.get("message", f"Session snapshot {ts}")
            git_result = safe_commit(APP_ROOT, message)
            git_ok   = git_result.get("ok", False)
            git_msg  = git_result.get("message", "")
        except Exception as e:
            git_ok  = False
            git_msg = str(e)

    return jsonify({
        "ok":           snapshot_ok,
        "snapshot":     snapshot_msg,
        "snapshot_path": str(zippath) if snapshot_ok else None,
        "git_enabled":  GIT_ENABLED,
        "git_ok":       git_ok,
        "git_message":  git_msg,
    })


@app.route("/api/save-delta", methods=["POST"])
def save_delta():
    """
    2h rolling delta -- writes only files changed since last save to backup folder.
    Silent, no prompt, no interruption. Fires in background.
    Nudge banner only appears if researcher is actively in tool at 2h mark.
    """
    import zipfile
    now       = datetime.now(timezone.utc)
    ts        = now.strftime("%Y%m%d-%H%M")
    try:
        res = _write_delta()
        return jsonify(res)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/assets/<path:filename>")
def serve_assets(filename):
    return send_from_directory(APP_ROOT / "assets", filename)


_move_context_out_of_settings()   # v1.8.40

if __name__ == "__main__":
    port = int(os.environ.get("MARGINALIA_PORT", 5000))
    threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{port}")).start()
    print(f"\n  Marginalia v{APP_VERSION} running at http://localhost:{port}\n")
    print(f"  Keys loaded from: {'setup.env' if setup_env.exists() else '.env (legacy)'}\n")
    # v1.8.23: server-side backups (delta + live mirror) no longer depend on
    # an open browser tab. Started here, not at import, so tests and tools
    # importing app.py do not spawn it.
    import threading
    threading.Thread(target=_backup_worker, name="marginalia-backup", daemon=True).start()
    app.run(host="0.0.0.0", port=port, debug=False)
