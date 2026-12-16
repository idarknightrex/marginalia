"""
Marginalia — app.py  v1.8.32.1216-1642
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

v1.8.32 (even: security audit) — Zettlr's local file, APA follow-ups, the
Freire run (Raj, Dec 12–16):
  - CSL JSON as a local file for Zettlr ("zettlr won't look into
    marginalia. I need a local file"). Settings > Zettlr / CSL JSON file;
    iCloud Drive is offered when it exists on the server. The backup
    worker rewrites the file within a minute of any change to the
    references (atomic write; skipped when the bytes are the same, so
    iCloud does not re-upload). References > Export shows the path, when
    it was written and the item count; "Write now" writes at once.
    Output only.
  - APA names: surnames are read as CSL names, so "Sylvia Wynter" (given
    name first) is protected like "Wynter, S."; editors count; full names
    ("Sylvia Wynter") and particle names in both orders are phrases.
  - APA "check these" lists: a capitalized word counts as common when the
    word list knows its singular or stem (Practices, Studies, Planning,
    Self-Efficacy).
  - Publisher: Fix proposes the publisher of the ISBN's edition from Open
    Library (ticked) for books with an ISBN and no publisher; Find ISBN's
    "Use this ISBN + publisher" fills a blank publisher with the edition's.
  - BibTeX import reads editor (an entry with only editors is an edited
    book) and decodes LaTeX accents ({\\'e}, \\"{o}, {\\c{c}}, \\ss, \\&).
  - Library check (Freire run, Dec 15): a quoted single lowercase word
    ("reality") is not a named term; an author the prompt names (with the
    year, if the prompt gives one) is the anchor: matched and ticked, even
    title-only; with an anchor, matches on general words only start
    unticked. Quoted spans are matched whole, then by length (a long quote
    shifted every later pair, in the prompt terms and the synthesis check).
  - Send: only sources you saw ticked go to the models. If the prompt
    changed after the panel ran, the check runs again for the record but
    ticks nothing new, and the panel says so. The prompt is compared
    trimmed (every send re-ran the check). When matches existed but none
    was ticked, the models are no longer told the library has nothing.
  - References surfaced: capitalized words at a sentence, list or heading
    start (According, Focus) are not names or concepts; a surname that the
    answers also use in lowercase (Learning) counts only with a year.
  - Ingest: the Export block is gone (a pointer to References > Export).
  - Security audit: the CSL file must be a .json in the home folder, not
    hidden, not in Marginalia's folders, and an existing file is replaced
    only if it is already a JSON list (checked when settings are saved and
    again before each write; symlinks refused). Settings must be a JSON
    object. The PDF folder scan reads only folders in the home folder or
    on an external drive (/Volumes), not hidden ones. Keep-words POST
    tolerates a non-object body. Traversal fuzz over all 30 parameterised
    routes: nothing outside canonical readable. Unchanged: no auth, all
    interfaces.
  - Speed: the APA phrase pass tests each phrase as a substring first
    (about 300 phrases with library names; References load 0.13 s).

v1.8.31 (odd: dead route audit) — APA 7 strict (Raj, Dec 12: lit review
feedback; "we need to be strict on apa 7"):
  - Exports: Zettlr reads the .bib through Pandoc, which sentence-cases
    every BibTeX title and lowercases names unless braced (Indigenous,
    Chile, First Nations, R's, U.S. all came out lowercase). Titles now go
    out in sentence case with names braced; the CSL JSON export carries the
    same sentence-case text. Output only: stored titles are not changed.
    Kept capitalized: acronyms and mixed case, the seed list, capitals you
    kept in titles you wrote in sentence case (single words only if no
    title uses them in lowercase; runs as phrases, e.g. Community of
    Inquiry), surnames of library authors (with the system word list, or
    non-ASCII names without one), and your own keep-list (Library Audit >
    APA: names kept capitalized). Later sentence starts ("Learn. Apply.")
    are braced; $ % # in titles are escaped ("My $60 million…" was empty).
  - New fields (additive, no migration): editors, authors are editors
    (edited book), conference name / place / dates, article number,
    original year. Exported as editor, booktitle (a chapter's or paper's
    container; was journal), eventtitle / venue / date / type, "Article N",
    origdate (CSL: editor, event-title, event-place, number, original-date,
    issued from the conference dates). Presentations print "[Paper
    presentation]" (poster, keynote by type). CrossRef fills editors,
    article number and, for a presentation, the event.
  - APA checks (_apa_check), worked out on read, never stored: Title Case
    title (shows how it prints and which lowercased words may be names),
    journal name case, required elements by type, proxy / login links,
    garbled CrossRef publisher, "(Ed.)" in authors, cut-off titles, the
    publisher pasted into a title. Severity by use: quiet (info) until a
    Writing file cites the ref, then warning; prints-wrong becomes critical.
    Shown as an APA chip on cards, in the Library Audit (APA 7 filter).
  - Writing: each piece shows "References: N cited · clean · need
    attention · keys not in the library", with the problems and Fix for
    each (/api/writing/refcheck). Secondary citations cited with @, likely
    duplicates and unknown @keys (Pandoc prints ???) are critical.
  - Fix: sentence-case title (unticked; lists words to check), proxy link
    to DOI or Handle, CrossRef publisher, "(Ed.)" out of authors, APA
    elements from the DOI when any is missing (not only when all are).
  - APA preview (copy APA) uses the printed title, editors, article number
    and original year.
  - Synthesis check: inflection tolerant ("expands" finds "expand"); terms
    the synthesis credits to one model that only another model said are
    flagged (per-model attribution).
  - "Not in library — potential references": a capitalized word that the
    answers also use in lowercase (Relevance, Relationships) is a concept.
  - Dead route audit: 93 routes; /api/token-usage and /api/tags are not
    called by the page (kept: read-only, may be used by hand); /assets
    serves files. Dead JS removed: RAG_TEMPORAL_PATTERNS / _ragShouldFire.

v1.8.30 patch 1212-1745:
  - Response highlighting walks text nodes (one pattern per colour). The
    old per-term replace over card HTML also matched inside the <mark
    style="…"> tags it had inserted; harmless while the reference list was
    always empty, but once 1.8.30 fixed that list it injected hundreds of
    marks into tag attributes.
  - References: activity window defaults to all time, labelled "↑ counts"
    and explained as never hiding references (Raj).

v1.8.30 changes (even: security audit) — Gemini, grounding part 2, weights:
  - Python 3.12 venv on Solaris (Dec 10; old 3.9 venv kept as .venv-py39).
    Gemini via google-genai only (legacy google-generativeai removed: Google
    ended support). One shared client, 60 s per attempt, retries on busy /
    limit / timeout within ~170 s, plain reasons ("Google is busy").
  - Cloud models run in the background, in parallel with local ones.
    Synthesis does not wait for a cloud model that is still trying; a late
    answer fills its card, is saved to the session as "(arrived after
    synthesis)" (also when the page was closed), and Re-synthesise is lit.
  - Library check: per term only the best field counts, terms weighted by
    rarity in the library, named terms (6Rs, quoted phrases, acronyms) weigh
    most; panel says when nothing in the library names them, and the models
    are told not to attribute them to the supplied sources.
  - Your Notes split by Raj's prefixes: "Claude:", "Gemini", "'net", "web"
    = pasted (never sent, never matched as yours); "Library:" = catalogue
    description (sent as such); anything else = his own words.
  - Title-only refs start unticked; if ticked they go under RELATED TITLES
    with "do not cite for specific claims".
  - Attribution check (no model): citations of title-only refs, and
    author-year citations not in the library (panel + "## Attribution check").
  - Source weights anchor / support / context per project or default, set
    only by the researcher (A/S/C chip, /api/references/<f>/weight; internal
    frontmatter "weights:", never exported). Anchors ranked first in the
    library check and labelled for the council. Activity chip + "seeing
    action" sort + "anchor but quiet" / "context but busy" filters
    (/api/activity; cited = @keys in Writing files now).
  - Abstracts: DOI lookups store the publisher abstract as the Abstract
    (was the AI annotation section) with abstract_source; CSV/RIS abstracts
    likewise. Fix offers: copy a matching annotation to Abstract (ticked
    when it matches CrossRef/OpenAlex), CrossRef / OpenAlex abstract
    (inverted index rebuilt), Semantic Scholar TLDR unticked and labelled
    model-generated. Enrich from DOI fills an empty Abstract.
  - Bugs: "Not in library" panel and response highlights read the
    /api/references list as {references: …} and were always empty;
    Re-synthesise sent error text as answers; client marked Gemini timed
    out at 60 s; RAG failures now say why.

v1.8.29 changes (odd: dead route audit, no new orphans) — library grounding:
  - Library check under the prompt (no model; /api/library-check): prompt
    terms matched on keywords (the flags), titles and your notes; abstracts
    only as weak support; numbered-R frameworks (4Rs, 6Rs, 7Rs) one family.
    Ticked refs go to EVERY model as a [LIBRARY CONTEXT] block (abstract +
    your notes, status, @key) with instructions not to invent frameworks or
    attributions; no match -> models told the library has nothing. AI
    annotations are never sent. Session gets "## Library context supplied"
  - Thin-ref notices per match: no abstract (Fix can look), no notes from
    you, only an AI annotation, no keywords. Never blocks a prompt
  - Synthesis claim check: quoted terms and acronyms the synthesis uses that
    no response contains are flagged (panel + "## Synthesis check")
  - Activity events start recording (canonical/history/ref_activity.jsonl:
    supplied, matched); display comes in v1.8.30 with source weights
  - Web RAG: fires whenever ☍ RAG is ticked (was news words only, silent
    skip); the SLM picker now reaches the server (was ignored)

v1.8.28 changes (even; UI only, no new routes or inputs):
  - Edit panel order (Raj): Find DOI and Enrich from DOI side by side under
    the DOI field (with Override existing), "No DOI exists" on its own line;
    Secondary citation + Cited via moved to the bottom of the citation
    block (after Pages / Publisher)
  - Enrich from DOI uses the DOI typed in the field: a changed DOI is
    saved first (history), then enriched
  - Find DOI tooltip names all three indexes; Add Reference "Themes" label
    renamed Keywords

v1.8.27.1205-0158 patch:
  - "What I did next" reversed (Raj): an optional "Why I'm running this"
    box under the prompt, saved as "## Why I ran this" in the new session
    and shown in the session view. The after-the-fact section and its
    route are removed

v1.8.27 changes (odd: dead route audit, no new orphans):
  - View panel = the whole record (#5, #6): every stored field and
    identifier (aliases, ISBN, Handle/DOI/URL, doi_checked, keywords source,
    holding, PDF, Semantic Scholar, OpenAlex, ORCIDs) as links; built with
    textContent (year/type were inserted into HTML unescaped)
  - Citations (#9): APA 7 rewritten (initials, &, italics, chapters "In
    Book (pp.)", thesis type, DOI/Handle/URL link, institutions, Jr.,
    20+ authors); MLA/Chicago escaped (showed literal "<em>") and no longer
    prefix doi.org to URLs; copy keeps italics where the clipboard allows;
    card "copy APA"
  - Attach PDF on refs: /api/references/<f>/pdf (PDF only), pdf_file +
    pdf_sha256, Holding -> pdf when unset; card 📄 PDF; pdf_file can only
    name a stored attachment
  - Synthesis estimates (#26): history in canonical/history/
    synthesis_history.json; estimate = median x1.2 for model x mode x size
    bucket after 3 runs; shown next to Run synthesis; "took X (estimated Y)"
  - What I did next (#43): dated lines in the session view, appended to the
    session file under "## What I did next"
  - Session view: title escaped; file name no longer pasted into onclick

v1.8.26 changes (even: security audit):
  - Merge duplicates (#25): Fix "possible duplicate" -> Compare and merge.
    Field-by-field picks (sections: keep / other / both); the other ref's
    key and aliases become cite_key_aliases on the kept ref and keep
    exporting (BibTeX entry + CSL item per alias; Raj: alias), cited_via
    pointers repointed, other file to Trash. Aliases settable ONLY by merge
  - Export validation (#2, #3): CSL errors no longer inserted into the
    array (an id-less object can stop a citation processor loading the
    file); /api/export/report names every failed ref; Export panel shows
    exported / aliases / secondary / FAILED with links
  - Ingest reasons (#4): placeholder titles rejected with a reason,
    placeholder fields emptied + needs review + reported; duplicates within
    the same import caught; duplicate reasons are the real match rule
  - Identifiers: Handles (hdl.handle.net / hdl:) stored in standard form,
    count as a persistent ID (no "no DOI"), card label HDL; 10.-prefix
    Handles stored as DOIs. Find DOI searches CrossRef + OpenAlex +
    Semantic Scholar; records without a DOI fill blank fields + s2_id /
    openalex_id. ORCIDs captured from CrossRef/OpenAlex (author_orcids).
    "No DOI exists" records doi_checked (which indexes, when)
  - Security: aliases only via merge; alias keys legal, no trailing
    punctuation; s2_id/openalex_id word characters only; new routes
    filename-validated; all new UI text via textContent

v1.8.25 changes (odd: dead route audit, no new orphans):
  - Capture cleanup ("tidy scanned notes"): 🧹 Clean up on note cards makes
    a NEW note (cleaned_from, original copied, Cleanup record section); the
    source note never changes. Pass 1 rules: repeated scan pages removed,
    broken lines rejoined (incl. hyphenation), bullets, [scan p. N] and
    [nb p. N] anchors, [book p. N] marks. Pass 2: OCR names close to a
    library author surname (Battista -> Battiste), unticked, with the ref.
    Pass 3 (optional, background): local model word corrections, unticked,
    [?] if unsure; anything that adds or rewrites more than a word or two is
    rejected. Routes /api/notes/<f>/cleanup/{preview,preview-state,model,apply}
  - Year mismatch: Fix offers "change the year" or "keep it" (key_year_ok,
    per-ref, stops the warning); alternatives grouped, both ticked = refused
  - Suggest keywords (local model) in Fix: from title + abstract, prefers
    library terms, nothing ticked; keywords_source "model" when accepted
  - Scan page jump on notes with an original (select -> #page=N)
  - _read_refs_light returns all frontmatter (was cite_key only: library
    vocabulary and author lists were silently empty in 1.8.24)
  - Fix apply verifies its writes; entities decoded until stable (from
    1.8.24.1204-2243)

v1.8.24.1204-2235 patch:
  - Name suffixes (Jr., Sr., II, III, IV): "Allen, J. L., Jr." is one
    person, not a comma list (Ford 2025 false positive). Exports were also
    wrong: BibTeX now "Allen, Jr., J. L." (Last, Jr, First), CSL gets
    "suffix": "Jr."

v1.8.24.1204-2232 patch:
  - DOI lookup failover (Raj: "CrossRef lookup failed: HTTP Error 404 <-
    fail overs?"): CrossRef first, then doi.org content negotiation (CSL
    JSON), which answers for every registration agency (DataCite, mEDRA,
    JaLC...). Both 404 = the DOI is not registered: says so plainly. History
    and Fix name the source that answered

v1.8.24.1204-2220 patch:
  - Card actions: DOI/URL links (<a>) sat off the mid line of the buttons;
    one box model for both, row centred (app.css)

v1.8.24.1204-2217 patch:
  - Web refs with no URL (Raj: "a problem"): Fix offers URLs found in the
    ref's own notes as a pick, plus Search the web (DuckDuckGo, new tab)
    and paste-and-save in the panel

v1.8.24.1204-2215 patch:
  - CrossRef entities decoded inside lookup_doi (title, journal, publisher),
    so Enrich from DOI, Find DOI, DOI import and Fix can never write &amp;
    back (Raj: "the doi button brings back &amp;"); Search Index abstracts
    decoded too

v1.8.24 changes (even: security audit):
  - Fix button + holding pen. Per-issue fixers return proposals, never
    edits (Raj: "never a write on its own"). Source data and rule cleanups
    arrive ticked, guesses unticked, choices wait for a pick. Apply goes
    through update_reference; history lines end "(Fix: <source>)".
    Rejected proposals are remembered per ref. canonical/pen/ (backed up).
    Card 🔧 Fix, header 🔧 Fix shown (batch over current filter) and
    🔧 Review (N). Routes: /api/fix/<ref>, /api/fix/batch, /api/pen,
    /api/pen/apply, /api/pen/reject
  - Fixers: OpenAlex keywords; Open Library subject headings for books
    (edition record ticked, work-level only library terms ticked); list-text
    and ;-separated keywords to commas; CrossRef blank fields; URL cleanup,
    "other" placeholder, https://; &amp; decoded (title, journal, publisher,
    authors, annotation, abstract); JATS stripped; model preamble; pasted
    citation split; author list splits; institution braces; "others";
    legal cite key (unticked, Zettlr warning); thesis genre pick
  - ISBN field: edit/add panels, import (BibTeX isbn, RIS SN, CSV, CrossRef),
    export (biblatex isbn, CSL ISBN), same ISBN = duplicate, invalid ISBN
    audit. Find ISBN: Open Library work, then edition
  - Cited via: search picker (author, year, title or key) with the resolved
    ref shown; the old datalist matched key prefixes only
  - Audit: cite key year-segment and placeholder rules removed (Raj: a key
    needs no year); a key containing a DIFFERENT year stays as review
  - JATS and &amp; stripped at the source (CrossRef lookup, Re-fetch, create)
  - Re-fetch from DOI renamed Enrich from DOI, with what it fills shown
  - Security: newlines stripped from edit-route values (frontmatter key
    forging); new routes path- or id-validated; Open Library ids regex-
    checked; pen apply only writes server-stored proposals; all source text
    rendered with textContent. Removed _write_delta_legacy_unused.
    Unchanged: no authentication, listens on all interfaces

v1.8.23.1204-2148 patch:
  - Blank keywords field says how to fill it (grey placeholder by DOI and
    type: Re-fetch from DOI / type your own / Find DOI first); Add Reference
    keywords placeholder explains the OpenAlex fetch on save; Re-fetch
    tooltip now names OpenAlex keywords (Raj: no UI hidden in layers)

v1.8.23.1204-2146 patch:
  - Ref card: a secondary ref with empty cited_via no longer copies an
    "as cited in" pointing at an unrelated ref (empty key matched the
    first ref with no stored cite_key)

v1.8.23.1204-2134 patch:
  - Re-fetch from DOI also asks OpenAlex for keywords when keywords are
    blank (CrossRef subject is journal-level, usually empty); tagged
    openalex, logged in edit history; only on the researcher's click

v1.8.23 changes:
  - Backups run on the server: delta zip every 30 min of files changed since
    the last backup (marker file), live unzipped mirror (backup dir /live)
    every 10 min; no longer depend on an open browser tab; footer status.
    Captures and attachments now included (captures were never backed up)
  - Secondary citations left out of BibTeX/CSL export by default (setting);
    ref card copies the APA "as cited in" form; chain-never-read audit rule
  - Attach original: OCR uploads kept in canonical/attachments with sha256;
    notes link to their original; "Attach original" for existing notes
  - Scanner junk text layers detected; such PDFs go to OCR

v1.8.22.1204-2040 patch:
  - Audit reasons shown on the ref card (not only in a hover tooltip)
  - Find DOI: CrossRef bibliographic search, researcher picks, DOI saved
    through the edit route then Re-fetch fills blank fields
  - doi_none: "No DOI exists for this work" stops the no-DOI warning

v1.8.22.1204-2035 patch:
  - File-name cite keys (no stored key) no longer flagged or highlighted;
    they are the normal, stable key for most of the library

v1.8.22 changes:
  - Audit: unsplit author lists, junk keywords, "others" tokens, HTML
    entities, web refs with no URL, cite key rules (illegal characters,
    placeholders, missing year, no stored key, duplicate keys = critical)
  - Dupe detection returns duplicate vs review: volume guard (Truth vols),
    DOI match needs agreeing titles, same-URL tier, years-one-apart and
    same-title-different-author as review
  - Cite keys: new keys Pandoc-legal and unique; existing keys never changed
    by the app; ref card shows the exported key (click to copy); clearing
    the key in the edit panel regenerates it
  - Web refs: accessed field, @online with url + urldate, CSL accessed,
    biblatex date fallback for year
  - Entities decoded on export and on create; "others" dropped on create;
    exporters expand PubMed comma lists (output only)
  - Trash: deleting a ref or note moves it to canonical/trash; restore;
    explicit delete forever / empty
  - Security audit: slug renames can no longer overwrite another file;
    model output, session text and index results escaped before rendering

v1.8.21.1204-1633 patch (from the first live audit):
  - "other" placeholder in DOI/URL flagged as placeholder, not as a bad URL
  - "citation fields blank" replaces the "enrichment failed?" label
  - "no keywords" is info-level: own filter chip, no badge colour
  - BibTeX author split on " and " never splits inside braces
  - Surname-Initials names ("Henning G") hinted in audit, exported correctly
  - Pasted-citation titles flagged; dupe check reads surnames in either order
  - Authors field explains the { } institution convention, with a wrap button

v1.8.21 changes:
  - Edit modal type-wipe fixed: full type list, unlisted values kept, server
    refuses to overwrite a stored source_type with an empty one
  - Edit history records prior values (short fields inline, long sections in
    canonical/history/); frontmatter edits are now actually logged
  - Keywords: normalised on create, keywords_source tag, OpenAlex fallback,
    plain-text model themes go to keywords_proposed, "no keywords" audit rule
  - Institutional authors ({Name}), URL cleaning, report/thesis types + genre
  - Export banner counts by reason and opens the flagged refs; no-DOI and
    enrichment-failed audit rules; audit flags computed live
  - Secondary citation flag + cited_via; parent_session on follow-ups
  - DOI normaliser in dupe checks and exports; fallback BibTeX parser fixed
  - open-access Holding value; startup message prints APP_VERSION

v1.8.20 changes:
  - Cite key: LaTeX escape stripping + BibTeX cite key passthrough on import
  - Ingest: rejection reasons surfaced to researcher (not silent)
  - Dupe detection: first-5-title-words tightening for no-DOI matches
  - Export: three-phase pipeline with per-record error handling
  - url_doi: sanitise 'None' string on read
  - Docstring pass on high-priority functions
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

TRASH_DIR = CANONICAL_DIR / "trash"
_TRASH_KINDS = {"references": None, "notes": None}   # filled after NOTES_DIR is known
for _k in _TRASH_KINDS:
    (TRASH_DIR / _k).mkdir(parents=True, exist_ok=True)

# ─── Version ──────────────────────────────────────────────────────────────────
APP_VERSION = "1.8.32.1216-1642"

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

def save_settings(data):
    SETTINGS_PATH.write_text(json.dumps(data, indent=2))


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

    # Single keywords field — replaces separate tags + themes.
    # Plain comma-separated: enactment, polyvagal theory, embodied cognition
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
    # directly and tagged (source-supplied tier, Raj's call Dec 2).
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
                   ("abstract_source", re.sub(r"[\r\n]+", " ", str(data.get("abstract_source") or "")).strip()[:60]
                    if str(data.get("abstract") or "").strip() else ""),
                   # v1.8.31: APA 7 elements (CrossRef supplies some of them)
                   ("editors", _normalise_author_tokens(re.sub(r"[\r\n]+", " ", str(data.get("editors") or "")))),
                   ("authors_are_editors", "true" if str(data.get("authors_are_editors") or "").strip().lower() == "true" else ""),
                   ("event_title", re.sub(r"[\r\n]+", " ", str(data.get("event_title") or "")).strip()[:200]),
                   ("event_place", re.sub(r"[\r\n]+", " ", str(data.get("event_place") or "")).strip()[:120]),
                   ("event_date", _norm_event_date(str(data.get("event_date") or ""))),
                   ("article_number", re.sub(r"[\r\n]+", " ", str(data.get("article_number") or "")).strip()[:40]),
                   ("original_year", str(data.get("original_year") or "").strip() if re.fullmatch(r"\d{3,4}", str(data.get("original_year") or "").strip()) else "")):
        if _v:
            _extra_fm += f"{_k}: {_v}\n"

    # Persistent audit flags — computed at write time so queries/filters need no re-scan
    _audit_issues   = _audit_ref(data)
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
source_type: {(str(data.get("source_type") or "").strip() or "other")}
url_doi: {_url_doi}
journal: {_journal}
volume: {_volume}
issue: {_issue}
pages: {_pages}
publisher: {_publisher}
verification_status: {data.get("verification_status", "surfaced")}
reading_status: {data.get("reading_status", "unread")}
physical_holding: {data.get("physical_holding", "none")}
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
"""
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
    except Exception:
        return ""


def _set_section(body: str, heading: str, text: str) -> str:
    """Replace (or add) the text of '## heading' in a ref body."""
    marker = "## " + heading
    if marker in body:
        before, rest = body.split(marker, 1)
        after = ("\n## " + rest.split("\n## ", 1)[1]) if "\n## " in rest else ""
        return before + marker + "\n" + text.strip() + "\n" + after
    return body.rstrip() + "\n\n" + marker + "\n" + text.strip() + "\n"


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
    except Exception:
        return ""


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
    marker = "## " + heading
    if marker in body:
        raw = body.split(marker, 1)[1].split("\n## ")[0].strip()
        if raw and not raw.startswith("<!--"):
            return raw
    return ""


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
    log_marker = "## Edit History"
    if log_marker in body:
        return body.rstrip() + "\n" + edit_line + "\n"
    return body.rstrip() + "\n\n" + log_marker + "\n" + edit_line + "\n"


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
            out.append(meta)
        except Exception:
            pass
    return out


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


def write_canonical_session(prompt: str, responses: dict, synthesis: str = "", project: str = "", notes: str = "", writing: str = "", parent_session: str = "", why: str = "", library_keys: list = None, library_ran: bool = False, synth_flags: list = None, attr_flags: list = None) -> Path:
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
    # v1.8.28 (Raj): the researcher's reason for running the session, asked
    # when the prompt is fired (replaces the after-the-fact "What I did next").
    why_block = f"\n## Why I ran this\n{why.strip()}\n" if (why or "").strip() else ""
    # v1.8.29: what the council was given from the library, and the claim check
    if library_keys:
        why_block += "\n## Library context supplied\n" + "\n".join(f"- @{k}" for k in library_keys) + "\n"
    elif library_ran:
        why_block += "\n## Library context supplied\n- none: the library check found no matching source (the models were told)\n"
    check_block = ("\n## Synthesis check\n" + "\n".join(
        (f"- ⚠ \"{f.get('term','')}\": {f.get('note','')}" if isinstance(f, dict)
         else f"- ⚠ the synthesis mentions \"{f}\"; no model response contains it") for f in synth_flags) + "\n") if synth_flags else ""
    if attr_flags:
        check_block += "\n## Attribution check\n" + "\n".join(
            f"- {a.get('model', '').capitalize()}: {a.get('cite', '')} — {a.get('note', '')}" for a in attr_flags) + "\n"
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
{parent_line}---

## Prompt
{prompt}
{why_block}
## Responses
{response_blocks}

## Synthesis
{synth_block}
{check_block}"""
    filepath = SESSIONS_DIR / filename
    try:
        filepath.write_text(canonical, encoding="utf-8")
    except Exception as e:
        import sys
        print(f"SESSION WRITE FAILED: {e}", file=sys.stderr, flush=True)
        raise
    return filepath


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
                    body = parts[2]
                    def extract_section(body, heading):
                        if "## " + heading in body:
                            raw = body.split("## " + heading)[1].split("\n## ")[0].strip()
                            if raw and not raw.startswith("<!--"):
                                return raw
                        return ""
                    meta["abstract"]             = extract_section(body, "Abstract")
                    meta["annotation"]          = extract_section(body, "Annotation")
                    meta["argument_connection"] = extract_section(body, "Argument Connection")
                    meta["user_notes"]           = extract_section(body, "Your Notes")
                    meta["connections"]          = extract_section(body, "Connections")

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
        _rank = {"critical": 3, "warning": 2, "noise": 1}
        for meta in refs:
            iss = _audit_ref(meta) + link_issues.get(meta.get("_filename", ""), [])
            w = max((_rank.get(i["severity"], 0) for i in iss), default=0)
            meta["audit_worst"]  = {3: "critical", 2: "warning", 1: "noise", 0: "clean"}[w]
            meta["audit_issues"] = json.dumps(iss)
    except Exception:
        pass
    return refs


def call_ollama(model_str: str, prompt: str, unload_after: bool = True, num_predict: int = -1) -> str:
    """Send a non-streaming prompt to the local Ollama instance and return the response text.

    When unload_after is True (default), sets keep_alive=0 so the model is
    evicted from VRAM immediately -- prevents memory pressure when cycling
    through the council.  num_predict caps token output (-1 = model default).
    """
    import urllib.request as _ur
    payload = json.dumps({
        "model":      model_str,
        "prompt":     prompt,
        "stream":     False,
        "keep_alive": 0 if unload_after else "5m",
        "options":    {"num_predict": num_predict} if num_predict > 0 else {}
    }).encode()
    req = _ur.Request(f"{OLLAMA_BASE}/api/generate", data=payload, headers={"Content-Type": "application/json"})
    with _ur.urlopen(req, timeout=300) as r:
        return json.loads(r.read()).get("response", "")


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
    response_block = "\n\n".join(
        f"[{model.upper()}]\n{strip_think(text)}"
        for model, text in responses.items() if text
    )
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
        return strip_think(raw)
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
        "annotation": ["annotation", "notes"],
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
    "article": "journal article", "book": "book", "inbook": "chapter",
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
# decodes them to the characters (Côté, Müller, Françoise), so titles and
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
        note       = f"<!-- [import] BibTeX note field — review and edit -->\n\n{note_raw}" if note_raw else ""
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
            "keywords":     _kw,
            "keywords_source": "file" if _kw else "",
            "accessed":     entry.get("urldate", ""),
            "date":         entry.get("date", ""),
            "needs_review": truncated,
            "editors":      editors,
        }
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
        note       = f"<!-- [import] BibTeX note field — review and edit -->\n\n{note_raw}" if note_raw else ""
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
            "keywords":     _kw,
            "keywords_source": "file" if _kw else "",
            "accessed":     field("urldate"),
            "date":         field("date"),
            "needs_review": truncated,
            "editors":      editors,
        }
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
        elif tag in ("AU","A1","A2"): authors.append(val)
        elif tag in ("PY","Y1"): current["year"] = val[:4]
        elif tag == "DO": current["url_doi"] = val
        elif tag == "UR": current.setdefault("url_doi", val)
        elif tag in ("JO","JF","T2"): current.setdefault("journal", val)
        elif tag == "VL": current["volume"] = val
        elif tag == "IS": current["issue"] = val
        elif tag == "SP": current["_sp"] = val
        elif tag == "EP": current["pages"] = current.get("_sp", "") + "–" + val if current.get("_sp") else val
        elif tag == "PB": current["publisher"] = val
        elif tag == "SN" and _norm_isbn(val): current.setdefault("isbn", _norm_isbn(val))   # SN is ISSN for journals; only ISBNs pass
        elif tag == "AB": current["abstract"] = val   # v1.8.30: was the annotation
        elif tag == "KW": current["keywords"] = (current.get("keywords","") + ", " + val).strip(", ")
        elif tag == "N1": current["argument_connection"] = val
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
        date_parts = msg.get("published-print", msg.get("published", msg.get("published-online", {})))
        if date_parts and date_parts.get("date-parts"):
            year = str(date_parts["date-parts"][0][0])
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
    """Merge one key into settings (the general POST replaces the whole file)."""
    data = request.json or {}
    st = load_settings() or {}
    st["export_secondary"] = bool(data.get("include", False))
    save_settings(st)
    return jsonify({"status": "saved", "export_secondary": st["export_secondary"]})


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
    save_settings(data)
    return jsonify({"status": "saved"})

@app.route("/api/references", methods=["GET"])
def get_references():
    # v1.8.31: APA issues and where each ref is cited, worked out on read
    try:
        return jsonify(_apa_annotate(read_all_references()))
    except Exception as e:
        print(f"[marginalia] APA annotate failed: {e}")
        return jsonify(read_all_references())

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
        "isbn":   _norm_isbn(ref.get("isbn") or ""),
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
        return ("duplicate", "same ISBN")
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
    if not authors or authors.startswith("<!--"):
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

    # No DOI (scholarly types only; web refs, trade books etc. are exempt)
    # doi_none: the researcher confirmed no DOI exists (old article, thesis,
    # report). The warning stops; the confirmation shows in the edit panel.
    doi_none = str(ref.get("doi_none") or "").strip().lower() == "true"
    # v1.8.26: a Handle (hdl.handle.net) is a persistent ID like a DOI.
    is_hdl = _norm_handle(url_doi)[0] == "hdl"
    if stype in scholarly and not doi_bare and not doi_none and not is_hdl:
        flag("url_doi", "warning", "no DOI")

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
        # v1.8.24 (Raj: "why does a cite key need a year?"): it doesn't. A key
        # is an identifier; Pandoc needs it legal and unique, nothing more.
        # The year-segment and placeholder rules (v1.8.22) flagged ~25 keys
        # whose only fix, renaming, breaks Zettlr documents. Removed.
        # Kept (Raj, Dec 4): a key that CONTAINS a year different from the
        # record's year. The key stays; the mismatch may mean the stored year
        # is wrong (or online-first vs print year). A key with no year is fine.
        yr = str(ref.get("year") or "").strip()[:4]
        key_years = re.findall(r"(?<!\d)(1[5-9]\d{2}|20\d{2})(?!\d)", ek)
        if re.match(r"^\d{4}$", yr) and key_years and yr not in key_years and str(ref.get("key_year_ok") or "") != "true":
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
# Raj, Dec 12, lit review feedback: "we need to be strict on apa 7".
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
    if re.fullmatch(r"[A-Z]s", core):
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
    return {"words": words, "phrases": phrases, "user": user, "dict": _apa_dict_proper()}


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


_APA_PROXY_RE = re.compile(r"cyber\.usask\.ca|ezproxy|proxy\.|proquest\.com|scribd\.com|resolver\.scholarsportal|"
                           r"\.idm\.oclc\.org|libproxy", re.I)
_APA_PRESENTATION = {"conference presentation", "keynote", "talk", "poster"}
_APA_JOURNAL = {"journal", "journal article"}


def _apa_check(ref: dict, ctx: dict) -> list:
    """APA 7 issues for one reference: {field, cls, reason}.
    cls: prints (prints wrong), missing (APA element absent), case."""
    out = []
    def add(field, cls, reason):
        out.append({"field": field, "cls": cls, "reason": reason})
    g = lambda k: str(ref.get(k) or "").strip()
    stype = g("source_type").lower()
    title = g("title")
    url = g("url_doi")

    # ── Case ───────────────────────────────────────────────────────────────
    if title and _apa_title_style(title) == "title":
        pred = _apa_title_out(title, ctx)
        low = _apa_lowered_words(title, ctx)
        reason = f"prints in sentence case: \"{pred}\""
        if low:
            reason += " — check these are not names: " + ", ".join(low[:6])
        add("title", "case", reason)
    jn = g("journal")
    if stype in _APA_JOURNAL and jn:
        lowsig = [w for w in _APA_TOKEN_RE.findall(jn)[1:] if w[:1].islower() and w.lower() not in _APA_SMALL]
        if lowsig:
            add("journal", "case", f"journal name not in title case (APA keeps the journal's own capitals): \"{jn}\"")

    # ── Prints wrong ───────────────────────────────────────────────────────
    if title.endswith(":"):
        add("title", "prints", "title ends with a colon — looks cut off")
    if re.search(r"\.\s+[A-Z][\w&.' ]{0,40}\b(Press|Publishing|Publishers|Books|Verlag|Routledge|Sage|Wiley|Springer|Methuen|Autonomedia)\.?$", title):
        add("title", "prints", "the publisher is pasted into the title — move it to Publisher")
    if re.search(r"``|''|\s{2,}", title):
        add("title", "prints", "stray markup or double spaces in the title")
    a = g("authors")
    if re.search(r"\(eds?\.?\)", a, re.I):
        add("authors", "prints", "an editor is stored as an author with \"(Ed.)\" — prints \"(Ed. ).\"; use Authors are editors")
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
        miss = [n for n, k in (("book title (Journal / Venue)", "journal"), ("editors", "editors"),
                               ("pages", "pages"), ("publisher", "publisher")) if not g(k)]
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
                    + " (or the proceedings in Journal / Venue)")
    elif stype in _APA_PRESENTATION:
        miss = [n for n, k in (("conference name", "event_title"), ("place", "event_place"),
                               ("conference dates", "event_date")) if not g(k)]
        if miss:
            add("event", "missing", "presentation missing " + ", ".join(miss))
    elif stype == "report" and not pub:
        add("publisher", "missing", "report with no issuing organization (Publisher)")
    return out


# Severity by use: (not cited, cited in a Writing file)
_APA_SEV = {"prints": ("warning", "critical"), "missing": ("info", "warning"), "case": ("info", "warning")}
_APA_RANK = {"critical": 3, "warning": 2, "noise": 1, "info": 0}


def _apa_level(issues: list, cited: bool) -> list:
    return [dict(i, severity=_APA_SEV.get(i["cls"], ("info", "info"))[1 if cited else 0]) for i in issues]


def _apa_worst(issues: list) -> str:
    if not issues:
        return ""
    return max((i["severity"] for i in issues), key=lambda s: _APA_RANK.get(s, 0))


def _apa_annotate(refs: list) -> list:
    """Adds apa, apa_worst and cited_in to each ref dict (read time only)."""
    ctx = _apa_keep_context(refs)
    cited = _cited_in_writing(refs=refs)
    for r in refs:
        fn = r.get("_filename", "")
        c = cited.get(fn, [])
        r["cited_in"] = c
        r["apa"] = _apa_level(_apa_check(r, ctx), bool(c))
        r["apa_title"] = _apa_title_out(str(r.get("title") or ""), ctx)
        r["apa_worst"] = _apa_worst(r["apa"])
    return refs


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
        keys, unknown = [], []
        for k in _CITE_AT_RE.findall(body):
            k = k.rstrip(".:")
            if k in keys or k in unknown:
                continue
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
        raw = _body.get("words", "") if isinstance(_body, dict) else ""   # v1.8.32 audit: non-object body
        items = raw if isinstance(raw, list) else re.split(r"[\n,;]+", str(raw))
        clean = []
        for w in items:
            w = re.sub(r"\s+", " ", str(w)).strip()[:60]
            if w and re.fullmatch(r"[\wÀ-ÖØ-öø-ÿĀ-ž'’\-\. ]+", w) and w not in clean:
                clean.append(w)
        st["apa_keep_words"] = clean[:500]
        save_settings(st)
    ctx = _apa_keep_context()
    return jsonify({"words": st.get("apa_keep_words") or [], "learned": sorted(_apa_learned_keep(read_all_references())),
                    "seed": _APA_SEED_KEEP, "word_list": bool(ctx["dict"])})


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

    severity_rank = {"critical": 0, "warning": 1, "noise": 2, "info": 3}
    results = []

    all_refs = list(read_all_references())

    # ── Field-quality audit ────────────────────────────────────────────────
    issue_map = {}   # filename → list of issues
    link_issues = _audit_cited_via(all_refs)
    # v1.8.31: APA 7 checks, quiet (info) unless a Writing file cites the ref
    try:
        _apa_annotate(all_refs)
    except Exception:
        pass
    for ref in all_refs:
        fname  = ref.get("_filename", "")
        apa = [{"field": "APA " + i["field"], "severity": i["severity"],
                "reason": i["reason"] + (" (cited in " + ", ".join(ref.get("cited_in") or []) + ")" if ref.get("cited_in") else "")}
               for i in (ref.get("apa") or [])]
        issues = _audit_ref(ref) + link_issues.get(fname, []) + apa
        if issues:
            issue_map[fname] = issues

    # ── Dedup audit (passive discovery) ───────────────────────────────────
    # For each ref, check it against all subsequent refs in the list.
    # _is_likely_duplicate(rec, list) returns the first matching ref or None.
    # We call it with a single-element list so we get a precise pairwise signal.
    # Only flags pairs once; surfaces both members with a cross-reference.
    feats = [_dupe_features(r) for r in all_refs]
    for i, ref_a in enumerate(all_refs):
        fa = ref_a.get("_filename", "")
        for j in range(i + 1, len(all_refs)):
            ref_b = all_refs[j]
            fb = ref_b.get("_filename", "")
            res = _dupe_compare(feats[i], feats[j])
            if res is None:
                continue
            kind, reason = res
            prefix = "possible duplicate" if kind == "duplicate" else "review: possible duplicate"
            issue_map.setdefault(fa, []).append({
                "field": "library", "severity": "warning",
                "reason": f"{prefix} of {fb} ({reason})",
            })
            issue_map.setdefault(fb, []).append({
                "field": "library", "severity": "warning",
                "reason": f"{prefix} of {fa} ({reason})",
            })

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
            _issues     = _audit_ref(meta)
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
    if request.files:
        file = request.files.get("file")
        if not file:
            return jsonify({"error": "No file received"}), 400
        project  = (request.form.get("project") or "").strip()
        filename = file.filename.lower()
        text = file.read().decode("utf-8", errors="replace")
        if filename.endswith(".csv"):    fmt, records = "csv",     parse_csv_import(text)
        elif filename.endswith(".bib"):  fmt, records = "bibtex",  parse_bibtex_import(text)
        elif filename.endswith(".ris"):  fmt, records = "ris",     parse_ris_import(text)
        else: return jsonify({"error": f"Unsupported file type: {filename}"}), 400
    elif request.is_json:
        body = request.json
        fmt     = body.get("format", "").lower()
        text    = body.get("text", "")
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
            continue
        try:
            rec.setdefault("verification_status", "imported")
            rec.setdefault("reading_status", "unread")
            rec.setdefault("physical_holding", "none")
            if project and not rec.get("connections"):
                rec["connections"] = f"{project} | imported"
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

    return jsonify({"format": fmt, "imported": len(imported), "skipped": len(skipped),
                     "errors": parse_errors, "rejection_reasons": rejection_reasons, "warnings": import_warnings,
                     "files": imported, "project": project})


@app.route("/api/doi-lookup", methods=["POST"])
def doi_lookup():
    doi = request.json.get("doi", "")
    if not doi: return jsonify({"error": "No DOI provided"}), 400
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
# Dec 10 diagnosis on Solaris: the free-tier key gets HTTP 503 "high demand"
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


def call_model(model, prompt, num_predict=-1):
    # Researcher context block — loaded from settings, set once by the researcher.
    # Tells the council who they're talking to and what kind of response is useful.
    # Without this block the council defaults to assistant mode regardless of synthesis mode.
    settings = load_settings()
    researcher_context = settings.get("researcher_context", "").strip()
    disposition = settings.get("disposition", "balance")
    disposition_instructions = {
        "build":     "Your role is generative — build on the researcher's ideas, extend connections, find supporting threads. Be constructive and expansive.",
        "balance":   "Your role is balanced — engage honestly with the argument, note both where it holds and where it needs work.",
        "challenge": "Your role is adversarial — find the weakest point in the argument and press it. Surface what's missing. Do not validate.",
    }
    disposition_text = disposition_instructions.get(disposition, disposition_instructions["balance"])

    word_count_map = {
        75:  "Respond in approximately 50 words or less.",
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


def _ddg_snippets(query: str, max_results: int = 5) -> list[str]:
    """
    Fetch DuckDuckGo Lite search snippets without an API key.
    Uses POST to lite.duckduckgo.com/lite/ — returns results where the
    html.duckduckgo.com GET endpoint bot-detects and returns a blank page.
    Class name on this endpoint is 'result-snippet' (hyphen, not underscore).
    Returns a list of plain-text snippet strings (may be empty on failure).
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
        return []

    # lite endpoint uses class="result-snippet" (hyphen)
    snippets = re.findall(r'class=["\']result-snippet["\'][^>]*>(.*?)</(?:td|span|a)>', body, re.DOTALL)
    if not snippets:
        app.logger.warning(f"RAG _ddg_snippets: no snippets found in DDG Lite response (body len={len(body)})")
    clean = []
    for s in snippets[:max_results]:
        s = re.sub(r"<[^>]+>", " ", s)
        s = html.unescape(s).strip()
        s = re.sub(r"\s+", " ", s)
        if s:
            clean.append(s)
    return clean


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
            return jsonify({"error": f"the search helper model {slm_model} is not installed on Solaris (ollama pull {slm_model})"}), 500
        if "connection" in es.lower() or "refused" in es.lower():
            return jsonify({"error": "Ollama is not answering on Solaris"}), 500
        return jsonify({"error": "the search helper model failed: " + es[:120]}), 500

    if not slm_query:
        return jsonify({"error": f"the search helper model {slm_model} returned no search words"}), 500

    # Step 2: Fetch DDG snippets
    snippets = _ddg_snippets(slm_query, max_results=5)
    if not snippets:
        return jsonify({"error": f"the web search found nothing for: {slm_query[:80]}"}), 502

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
    req_disposition = data.get("disposition", "").strip()
    if req_disposition in ("build", "balance", "challenge"):
        s = load_settings(); s["disposition"] = req_disposition; save_settings(s)
    full_prompt     = data.get("full_prompt", prompt)
    # v1.8.21: follow-up linkage. Only a plain session filename that exists.
    parent_session  = (data.get("parent_session") or "").strip()
    if parent_session and ("/" in parent_session or "\\" in parent_session or ".." in parent_session
                           or not parent_session.endswith(".md") or not (SESSIONS_DIR / parent_session).exists()):
        parent_session = ""
    why = re.sub(r"[ \t]+", " ", str(data.get("why") or "")).strip()[:1000]

    # ── Minimal session save — fires immediately before any model calls ────────
    # The prompt is the research gesture. If the stream dies (timeout, disconnect,
    # crash), the spark is captured and the session exists for review and re-fire.
    # Responses and synthesis are written back progressively as they arrive.
    early_session_path = None
    try:
        early_session_path = write_canonical_session(
            full_prompt, {}, "",
            project=project_tag, writing=writing_tag, parent_session=parent_session, why=why,
                        library_keys=None, library_ran=False, synth_flags=None
        )
    except Exception as e:
        import sys
        print(f"EARLY SESSION WRITE FAILED: {e}", file=sys.stderr, flush=True)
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
    lib_text, lib_keys, lib_meta = _grounding_block(lib_files, lib_ran, full_prompt, project_tag or writing_tag)
    if lib_text:
        prompt_local = lib_text + "\n\n" + prompt_local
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
                return result, None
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
                fut = bg.submit(call_model, m, prompt_cloud, num_predict)
                cloud_futs[m] = fut
                fut.add_done_callback(lambda f, m=m: _late_done(m, f))
            bg.shutdown(wait=False)

        for model in local_ordered:
            for e in drain():
                yield e
            yield json.dumps({"event": "start", "model": model}) + "\n"
            time.sleep(0.05)
            yield json.dumps({"event": "heartbeat"}) + "\n"
            _, result, error, _, _ = call_model(model, prompt_local, num_predict)
            if result:
                results[model] = result
                yield json.dumps({"event": "result", "model": model, "text": result}) + "\n"
            else:
                errors[model] = error or "No response"
                yield json.dumps({"event": "error", "model": model, "error": errors[model]}) + "\n"
        for e in drain():
            yield e

        # Fewer than two answers: synthesis needs the cloud ones, so wait.
        while len(results) < 2 and any(m not in emitted for m in cloud_futs):
            concurrent.futures.wait([f for m, f in cloud_futs.items() if m not in emitted],
                                    timeout=10, return_when=concurrent.futures.FIRST_COMPLETED)
            yield json.dumps({"event": "heartbeat"}) + "\n"
            for e in drain():
                yield e

        pending = [m for m in cloud_futs if m not in emitted]
        for m in pending:
            yield json.dumps({"event": "background", "model": m,
                              "message": "Still trying in the background — the synthesis went ahead without it."}) + "\n"

        synthesis = ""
        synth_flags = []
        attr_flags = []
        if len(results) > 1:
            yield json.dumps({"event": "synthesis_start"}) + "\n"
            synthesis = run_synthesis(prompt, results, synthesis_model=synthesis_model, synth_mode=synth_mode)
            yield json.dumps({"event": "synthesis", "text": synthesis}) + "\n"
            # v1.8.29: terms the synthesis attributes to models that none of them said
            synth_flags = _synthesis_claim_check(synthesis, results, full_prompt)
            yield json.dumps({"event": "synthesis_check", "flags": synth_flags}) + "\n"
        # v1.8.30: citations in the responses that the library cannot back
        attr_flags = _attribution_check(results, lib_meta)
        if attr_flags:
            yield json.dumps({"event": "attribution_check", "flags": attr_flags}) + "\n"

        session_filename = None
        with lock:
            if results or early_session_path:
                try:
                    if early_session_path and early_session_path.exists():
                        updated_path = write_canonical_session(
                            full_prompt, results, synthesis,
                            project=project_tag, writing=writing_tag, parent_session=parent_session, why=why,
                            library_keys=lib_keys, library_ran=lib_ran, synth_flags=synth_flags,
                            attr_flags=attr_flags
                        )
                        if updated_path and updated_path != early_session_path:
                            early_session_path.unlink(missing_ok=True)
                        session_filename = (updated_path or early_session_path).name
                        state["session_path"] = updated_path or early_session_path
                    elif results:
                        saved_path = write_canonical_session(
                            full_prompt, results, synthesis,
                            project=project_tag, writing=writing_tag, parent_session=parent_session, why=why,
                            library_keys=lib_keys, library_ran=lib_ran, synth_flags=synth_flags,
                            attr_flags=attr_flags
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
        if not new_content:
            return body
        marker = "## " + heading
        if marker in body:
            before = body.split(marker)[0]
            rest   = body.split(marker)[1]
            after  = ("\n## " + rest.split("\n## ", 1)[1]) if "\n## " in rest else ""
            return before + marker + "\n" + new_content + "\n" + after
        else:
            return body.rstrip() + "\n\n" + marker + "\n" + new_content + "\n"

    def ensure_sections(body):
        for section in ["Connections", "Abstract", "Annotation", "Argument Connection", "Your Notes", "Edit History", "Status History"]:
            if "## " + section not in body:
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
                    ("user_notes", "Your Notes"), ("connections", "Connections")]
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
               "genre","secondary_citation","cited_via","accessed","doi_none","isbn","key_year_ok",
               "cite_key_aliases","s2_id","openalex_id","author_orcids","pdf_file","pdf_sha256",
               "weights","abstract_source",
               # v1.8.31: APA 7 elements
               "editors","authors_are_editors","event_title","event_place","event_date",
               "article_number","original_year"]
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
            if field == "authors" and val:
                val = _normalise_author_tokens(val)
            if field == "cite_key":
                _old_key = (old_meta.get("cite_key") or "").strip()
                if val != _old_key:
                    _others = _existing_cite_keys() - {_export_cite_key(dict(old_meta, _filename=ref_filename))[0]}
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
                _hk, _hv = _norm_handle(val)
                if _hk:
                    val = _hv
                _d = _norm_doi(val)
                val = _d or ((_clean_url(val) or val) if val.startswith("http") else val)
            if field in ("secondary_citation", "doi_none", "key_year_ok", "authors_are_editors"):
                val = "true" if val.lower() in ("true", "1", "yes") else ""
            if field == "editors" and val:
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
            if field == "isbn" and val:
                # An invalid ISBN is kept as typed; the audit flags it.
                val = _norm_isbn(val) or val
            old_val = str(old_meta.get(field, "") or "").strip()
            if val != old_val:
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
        _iss = _audit_ref(_aref)
        _rank = {"critical": 3, "warning": 2, "noise": 1}
        _w = max((_rank.get(i["severity"], 0) for i in _iss), default=0)
        meta["audit_worst"]  = {3: "critical", 2: "warning", 1: "noise", 0: "clean"}[_w]
        meta["audit_issues"] = json.dumps(_iss)
    except Exception:
        pass

    # Use "is not None and v != \"\"" rather than "if v" to preserve falsy values
    # like needs_review: false and reading_status: unread which are meaningful
    fm_lines = "\n".join(f"{k}: {v}" for k, v in meta.items() if v is not None and v != "")
    new_file = f"---\n{fm_lines}\n---\n{body}"
    filepath.write_text(new_file, encoding="utf-8")
    return jsonify({"status": "updated", "filename": ref_filename})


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
    log_marker = "## Status History"
    log_line   = f"- {old_status} → **{new_status}** [{timestamp}]"
    if log_marker in body:
        body = body.rstrip() + "\n" + log_line + "\n"
    else:
        body = body.rstrip() + "\n\n" + log_marker + "\n" + log_line + "\n"

    fm_lines = "\n".join(f"{k}: {v}" for k, v in meta.items() if v is not None and v != "")
    filepath.write_text(f"---\n{fm_lines}\n---\n{body}", encoding="utf-8")
    return jsonify({"status": "updated", "verification_status": new_status})


# ─── Projects ─────────────────────────────────────────────────────────────────

@app.route("/api/projects", methods=["GET"])
def get_projects():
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
                    if "## Framing" in body:
                        raw = body.split("## Framing")[1].split("\n## ")[0].strip()
                        meta["framing"] = raw if not raw.startswith("<!--") else ""
                    # Parse Research Onion section
                    if "## Research Onion" in body:
                        onion_raw = body.split("## Research Onion")[1].split("\n## ")[0]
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
                    if meta["slug"] not in seen_slugs:
                        seen_slugs.add(meta["slug"])
                        projects.append(meta)
        except Exception:
            pass
    return jsonify(projects)


@app.route("/api/projects/<project_slug>", methods=["PUT"])
def update_project(project_slug):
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
            meta[field] = data[field]
    new_slug = normalise_slug_project(data.get("slug", "").strip()) if data.get("slug") else ""
    if new_slug and new_slug != safe:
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
        if "## Framing" in body:
            before = body.split("## Framing")[0]
            rest   = body.split("## Framing")[1]
            after  = ("\n## " + rest.split("\n## ",1)[1]) if "\n## " in rest else ""
            body   = before + "## Framing\n" + data["framing"] + "\n" + after
        else:
            body = body.rstrip() + "\n\n## Framing\n" + data["framing"] + "\n"
    # Save Research Onion data
    if "research_onion" in data:
        onion_block = "```json\n" + json.dumps(data["research_onion"], indent=2) + "\n```"
        if "## Research Onion" in body:
            before = body.split("## Research Onion")[0]
            rest   = body.split("## Research Onion")[1]
            after  = ("\n## " + rest.split("\n## ",1)[1]) if "\n## " in rest else ""
            body   = before + "## Research Onion\n" + onion_block + "\n" + after
        else:
            body = body.rstrip() + "\n\n## Research Onion\n" + onion_block + "\n"
    fm_lines = "\n".join(f"{k}: {v}" for k, v in meta.items() if v)
    new_filepath.write_text(f"---\n{fm_lines}\n---\n{body}", encoding="utf-8")
    if new_filepath != filepath:
        filepath.unlink()
    return jsonify({"status": "updated", "slug": new_slug or safe})


@app.route("/api/projects", methods=["POST"])
def create_project():
    data = request.json or {}
    label = data.get("label", "").strip()
    raw_slug = data.get("slug", "").strip() or "_".join(label.lower().split()[:4])
    slug = normalise_slug_project(raw_slug)
    if not slug:
        return jsonify({"error": "Project slug required"}), 400
    filename = slug + ".md"
    filepath = PROJECTS_DIR / filename
    framing  = data.get("framing", "")
    abstract = data.get("abstract", "")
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
    refs = [r for r in read_all_references()
            if any(project_name in line.split("|")[0].strip()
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
                    items.append(meta)
        except Exception:
            pass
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
    for field in ["title", "type", "project", "status", "abstract"]:
        if field in data:
            meta[field] = data[field]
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
    fm_lines = "\n".join(f"{k}: {v}" for k, v in meta.items() if v)
    new_filepath.write_text(f"---\n{fm_lines}\n---\n{parts[2]}", encoding="utf-8")
    if new_filepath != filepath:
        filepath.unlink()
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
    canonical = f"""---
title: {title}
slug: {slug}
type: {data.get("type", "other")}
project: {data.get("project", "")}
status: drafting
abstract: {data.get("abstract", "")}
created_at: {datetime.now(timezone.utc).isoformat()}
updated_at: {datetime.now(timezone.utc).isoformat()}
---

## Argument

## Connected References

## Notes

"""
    filepath.write_text(canonical, encoding="utf-8")
    return jsonify({"status": "created", "filename": filename, "slug": slug})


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
    Point Zettlr at http://100.126.14.57:5001/api/export/bibtex as the citation library.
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
    all_refs = read_all_references()
    _apa_ctx = _apa_keep_context(all_refs)   # v1.8.31: APA titles, proper nouns braced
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
            stype = (ref.get("source_type","") or "").lower()
            genre = (ref.get("genre","") or "").strip()
            entry_type = type_map.get(stype, "misc")
            if stype == "thesis" and "master" in genre.lower():
                entry_type = "mastersthesis"
            # Phase 3: serialize
            # Institutional authors keep their single brace pair inside the
            # braced field: author = {{University of Saskatchewan}}.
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
            pub_field = {"techreport": "institution", "mastersthesis": "school", "phdthesis": "school"}.get(entry_type, "publisher")
            # v1.8.31: a chapter's or a paper's container is a book title
            # (booktitle), not a journal; an article number prints as
            # "Article e0123" (Pandoc's BibTeX reader drops eid).
            _cont_field = "booktitle" if entry_type in ("incollection", "inproceedings") else "journal"
            for bib_field, ref_key in [(_cont_field,"journal"),("volume","volume"),("number","issue"),("pages","pages"),(pub_field,"publisher")]:
                val = _decode_entities((ref.get(ref_key,"") or "").strip())
                if bib_field == "booktitle" and val:
                    val = _apa_bib_title(val, _apa_ctx)
                if val:
                    fields.append(f"  {bib_field:<9} = {{{val}}}")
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
            if _norm_isbn(ref.get("isbn") or ""):
                fields.append(f"  isbn      = {{{_norm_isbn(ref['isbn'])}}}")
            if genre and entry_type == "techreport":
                fields.append(f"  type      = {{{genre}}}")
            via = (ref.get("cited_via","") or "").strip()
            if str(ref.get("secondary_citation","")).strip().lower() == "true" and via:
                fields.append(f"  note      = {{as cited in {via}}}")
            if ref.get("keywords"):
                fields.append(f"  keywords  = {{{ref['keywords']}}}")
            elif ref.get("tags"):
                fields.append(f"  keywords  = {{{ref['tags']}}}")
            if ref.get("annotation"):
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
    _last_export["bibtex"] = dict(_acct, total=len(all_refs), at=datetime.now(timezone.utc).isoformat())
    # Build output with error header if needed
    header = ""
    if errors:
        header = "% Marginalia BibTeX export errors:\n"
        for err in errors:
            header += f"%   {err}\n"
        header += f"% Exported {len(lines)} of {len(all_refs)} references\n\n"
    bib_content = header + "\n\n".join(lines)
    from flask import Response
    return Response(bib_content, mimetype="application/x-bibtex",
                    headers={"Content-Disposition": "inline; filename=marginalia.bib"})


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
            # {University of Saskatchewan} → one literal name, never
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
    On Tailscale: point Zettlr at http://100.126.14.57:5001/api/export/csl-json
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
    all_refs = read_all_references()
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
            if _norm_isbn(ref.get("isbn") or ""):
                item["ISBN"] = _norm_isbn(ref["isbn"])
            _stype = (ref.get("source_type","") or "").lower()
            csl_field_map = {
                "journal":   "container-title",
                "publisher": "publisher",
                "volume":    "volume",
                "issue":     "issue",
                "pages":     "page",
                "edition":   "edition",
            }
            if _stype == "report":
                # A report number is not an issue ("Issues UCB/EECS-…", Dec 3).
                csl_field_map["issue"] = "number"
            for internal, csl_key in csl_field_map.items():
                val = _decode_entities((ref.get(internal,"") or "").strip())
                if val:
                    item[csl_key] = val
            if (ref.get("genre","") or "").strip():
                item["genre"] = ref["genre"].strip()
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
            _via = (ref.get("cited_via","") or "").strip()
            if str(ref.get("secondary_citation","")).strip().lower() == "true" and _via:
                item["note"] = f"as cited in {_via}"
            kw = ref.get("keywords","").strip()
            if kw:
                item["keyword"] = kw
            if ref.get("abstract","").strip():
                item["abstract"] = ref["abstract"].strip()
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
# Raj, Dec 12: "zettlr won't look into marginalia. I need a local file".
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


def _csl_icloud_suggestion() -> str:
    d = Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
    return str(d / "Marginalia" / "marginalia.json") if d.is_dir() else ""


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
        old_hash = hashlib.sha256(dest.read_bytes()).hexdigest() if dest.exists() else ""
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
                    "synced_at": _CSL_SYNC["at"], "items": _CSL_SYNC["items"],
                    "suggested": _csl_icloud_suggestion()})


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
    {filename, title, reasons}. Reasons: "no DOI", "citation fields blank",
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
            if r == "no DOI":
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

    ref_summaries = []
    for ref in refs:
        if ref.get("title"):
            entry = f"[{ref.get('authors','Unknown')} {ref.get('year','')}] {ref.get('title','')}"
            if ref.get("keywords"):
                entry += f" — keywords: {ref.get('keywords')}"
            filepath = REFERENCES_DIR / ref.get("_filename", "")
            if filepath.exists():
                text = filepath.read_text(encoding="utf-8")
                parts = text.split("---", 2)
                if len(parts) >= 3:
                    body = parts[2].strip()
                    # Annotation — the researcher's interpretive reading
                    if "## Annotation" in body:
                        ann = body.split("## Annotation")[1].split("\n## ")[0].strip()
                        if ann and not ann.startswith("<!--"):
                            entry += f"\nAnnotation: {ann[:300]}"
                    # Your Notes — the researcher's voice, thinking in progress
                    if "## Your Notes" in body:
                        notes = body.split("## Your Notes")[1].split("\n## ")[0].strip()
                        if notes and not notes.startswith("<!--"):
                            entry += f"\nResearcher notes: {notes[:200]}"
                    # Argument Connection — how it plugs into the argument
                    if "## Argument Connection" in body:
                        arg = body.split("## Argument Connection")[1].split("\n## ")[0].strip()
                        if arg and not arg.startswith("<!--"):
                            entry += f"\nArgument connection: {arg[:200]}"
            ref_summaries.append(entry)

    library_text = "\n\n".join(ref_summaries)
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
                if len(pp) >= 3 and "## Framing" in pp[2]:
                    raw = pp[2].split("## Framing")[1].split("\n## ")[0].strip()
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

    try:
        synthesis = call_ollama(model_str, lens_prompt)
        return jsonify({"synthesis": synthesis, "ref_count": len(refs), "project": project})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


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
        meta["project"] = data["project"].strip()
    if "writing" in data:
        meta["writing"] = data["writing"].strip()
    if "hidden" in data:
        meta["hidden"] = "true" if data["hidden"] else "false"
    if "tags" in data:
        meta["tags"] = data["tags"].strip()
    if "title" in data:
        meta["title"] = data["title"].strip()

    fm_lines = "\n".join(f"{k}: {v}" for k, v in meta.items())
    filepath.write_text(f"---\n{fm_lines}\n---\n{parts[2]}", encoding="utf-8")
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
        return jsonify({"synthesis": result})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/sessions/synthesis", methods=["POST"])
def sessions_synthesis():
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
                if len(pp) >= 3 and "## Framing" in pp[2]:
                    raw = pp[2].split("## Framing")[1].split("\n## ")[0].strip()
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
                if len(pp) >= 3 and "## Framing" in pp[2]:
                    raw = pp[2].split("## Framing")[1].split("\n## ")[0].strip()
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
    existing_annotation = ""
    if "## Annotation" in existing_body:
        existing_annotation = existing_body.split("## Annotation")[1].split("##")[0].strip()
        if existing_annotation.startswith("<!--"):
            existing_annotation = ""

    # Annotated bibliography style: citation + 3-5 sentences covering argument,
    # methodology/approach, and significance to the researcher's work.
    # Output must be plain prose — no headers, no bullet points, no bold labels.
    # "AI draft — edit before relying on this" label is added by the frontend.
    abstract_block = ""
    if "## Abstract" in existing_body:
        raw_abstract = existing_body.split("## Abstract")[1].split("\n## ")[0].strip()
        if raw_abstract and not raw_abstract.startswith("<!--"):
            abstract_block = f"\nAbstract: {strip_jats(raw_abstract)[:800]}"

    annotation_prompt = f"""Write an annotated bibliography entry for the following academic source. The annotation must be 3-5 sentences of plain prose — no headers, no bullet points, no bold labels, no preamble.

The annotation should cover: (1) what the source argues or demonstrates, (2) its theoretical or methodological approach, (3) why it matters to a PhD researcher studying embodied learning, community-building, performance anxiety, and intellectual risk-taking in first-year undergraduates.

Source:
{authors} ({year}). {title}.
Themes: {themes}{abstract_block}

Output the annotation only. Plain prose, 3-5 sentences. No label, no preamble, no \"This source argues\" opener if it can be avoided — begin with the substance."""

    results = {}
    for model in models:
        try:
            _, result, error, _, _ = call_model(model, annotation_prompt)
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

    if "## Annotation" in existing_body:
        before = existing_body.split("## Annotation")[0]
        after_parts = existing_body.split("## Annotation")[1].split("\n## ", 1)
        after = ("\n## " + after_parts[1]) if len(after_parts) > 1 else ""
        new_body = before + "## Annotation\n" + new_annotation + after
    else:
        new_body = existing_body + "\n## Annotation\n" + new_annotation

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
        "source_type":         data.get("source_type", "journal-article"),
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
    marker = "## Abstract"
    if marker in body:
        before = body.split(marker, 1)[0]
        rest   = body.split(marker, 1)[1]
        after  = ("\n## " + rest.split("\n## ", 1)[1]) if "\n## " in rest else ""
        new_body = before + marker + "\n" + abstract_section + "\n" + after
    else:
        # No Abstract section exists yet (older reference, pre-this-build).
        # Insert it right after Connections if present, else just append.
        if "## Connections" in body:
            before = body.split("## Connections", 1)[0]
            rest   = body.split("## Connections", 1)[1]
            conn_content, _, after = rest.partition("\n## ")
            after = ("## " + after) if after else ""
            new_body = (before + "## Connections" + conn_content.rstrip() + "\n\n"
                        + marker + "\n" + abstract_section + "\n\n" + after)
        else:
            new_body = body.rstrip() + "\n\n" + marker + "\n" + abstract_section + "\n"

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
    is empty/blank -- never clobbers human edits.  Year is the exception: it
    is always updated to the CrossRef published-print value when available,
    because the original import may have used the wrong date field.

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

    updated_fields = []

    # Fields that update on force OR when blank
    refetch_fields = {
        "title": _decode_entities(result.get("title", "") or ""),
        "authors": result.get("authors", ""),
        "year": result.get("year", ""),
        "journal": _decode_entities(result.get("journal", "") or ""),
        "volume": result.get("volume", ""),
        "issue": result.get("issue", ""),
        "pages": result.get("pages", ""),
        "publisher": _decode_entities(result.get("publisher", "") or ""),
        "isbn": result.get("isbn", ""),
        "author_orcids": result.get("author_orcids", ""),
        "keywords": normalise_keywords(result.get("keywords", "") or ""),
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
                if field_name == "keywords":
                    meta["keywords_source"] = "crossref" if result.get("_source", "CrossRef") == "CrossRef" else "doi.org"
                    if "keywords_source" not in meta_keys:
                        meta_keys.append("keywords_source")

    # v1.8.23.x: CrossRef `subject` is journal-level and usually empty, so
    # refs created before the v1.8.21 OpenAlex fallback never got keywords.
    # Blank keywords only (junk lists are left for the Fix review); runs
    # only on the researcher's Re-fetch click. Source tier, tagged.
    if not meta.get("keywords", "").strip():
        _oa = normalise_keywords(_fetch_openalex_keywords(doi) or "")
        if _oa:
            history_entries.append(f"keywords: \"\" → {_fm_value(_oa)} (OpenAlex re-fetch)")
            meta["keywords"] = _oa
            meta["keywords_source"] = "openalex"
            for _k in ("keywords", "keywords_source"):
                if _k not in meta_keys:
                    meta_keys.append(_k)
            updated_fields.append("keywords")

    # v1.8.30: abstract, blank only (never replaced, even with Override:
    # an abstract may have been typed or chosen). CrossRef / doi.org first,
    # then OpenAlex. Goes in Abstract, where the library check can use it.
    new_body = parts[2]
    if not _extract_section_text(new_body, "Abstract"):
        _ab, _absrc = (result.get("abstract") or "").strip(), (result.get("abstract_source") or result.get("_source") or "CrossRef")
        if not _ab:
            _ab = _fetch_openalex_abstract(doi)
            _absrc = "OpenAlex" if _ab else ""
        if _ab:
            new_body = _set_section(new_body, "Abstract", _ab)
            meta["abstract_source"] = _absrc
            if "abstract_source" not in meta_keys:
                meta_keys.append("abstract_source")
            history_entries.append(f"abstract (was empty; from {_absrc} re-fetch)")
            updated_fields.append("abstract")

    # Fix url_doi if it was blank or mangled
    if result.get("url_doi") and (force or not meta.get("url_doi", "").strip()):
        if result["url_doi"] != meta.get("url_doi", "").strip():
            history_entries.append(f"url_doi: {_fm_value(meta.get('url_doi',''))} → {_fm_value(result['url_doi'])} ({result.get('_source', 'CrossRef')} re-fetch)")
            meta["url_doi"] = result["url_doi"]
            updated_fields.append("url_doi")

    if not updated_fields:
        return jsonify({"status": "no_changes", "file": filepath.name, "message": "All fields already populated"})

    meta["updated_at"] = datetime.now(timezone.utc).isoformat()
    if "updated_at" not in meta_keys:
        meta_keys.append("updated_at")

    new_meta_block = "\n".join(f"{k}: {meta[k]}" for k in meta_keys if k in meta)
    new_text = f"---\n{new_meta_block}\n---{_append_edit_history(new_body, history_entries)}"
    filepath.write_text(new_text, encoding="utf-8")

    return jsonify({
        "status": "refetched",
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
            "physical_holding":  "pdf",
            "holding_location":  str(pdf_path),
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
            meta[field] = data[field]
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
    filepath.write_text(f"---\n{fm_lines}\n---\n{body}", encoding="utf-8")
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
_backup_state = {"mirror_at": None, "delta_at": None, "mirror_files": 0, "last_error": ""}


def _backup_folders() -> list:
    return [REFERENCES_DIR, SESSIONS_DIR, NOTES_DIR, PROJECTS_DIR, WRITING_DIR,
            HISTORY_DIR, TRASH_DIR, CAPTURES_DIR, ATTACH_DIR, PEN_DIR]


def _get_backup_marker():
    p = BACKUP_DIR / _BACKUP_MARKER
    try:
        return datetime.fromisoformat(p.read_text().strip())
    except Exception:
        return None


def _set_backup_marker(dt):
    try:
        (BACKUP_DIR / _BACKUP_MARKER).write_text(dt.isoformat())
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
    with zipfile.ZipFile(zippath, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in changed:
            zf.write(f, f.relative_to(CANONICAL_DIR))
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
    import shutil
    mirror = BACKUP_DIR / _MIRROR_DIR_NAME
    mirror.mkdir(parents=True, exist_ok=True)
    readme = mirror / "README.txt"
    if not readme.exists():
        readme.write_text(_MIRROR_README, encoding="utf-8")
    wanted = set()
    copied = 0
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
        st = f.stat()
        if dst.exists():
            dt = dst.stat()
            if dt.st_size == st.st_size and int(dt.st_mtime) == int(st.st_mtime):
                continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dst)
        copied += 1
    for d in list(mirror.rglob("*")):
        if d.is_file() and d.name != "README.txt":
            rel = str(d.relative_to(mirror))
            if rel not in wanted:
                d.unlink()
    for d in sorted((x for x in mirror.rglob("*") if x.is_dir()), key=lambda x: len(str(x)), reverse=True):
        try:
            d.rmdir()   # only succeeds when empty
        except OSError:
            pass
    _backup_state["mirror_at"] = datetime.now(timezone.utc).isoformat()
    _backup_state["mirror_files"] = len(wanted)
    return copied


def _backup_worker():
    """Background loop: mirror every 10 minutes, delta every 30."""
    import time
    tick = 0
    while True:
        try:
            if tick % 10 == 0:
                _mirror_sync()
            _csl_sync_write()   # v1.8.32: Zettlr's local file, when the library changed
            if tick % 30 == 0 and tick > 0:
                _write_delta()
            _backup_state["last_error"] = ""
        except Exception as e:
            _backup_state["last_error"] = str(e)[:200]
        tick += 1
        time.sleep(60)


@app.route("/api/backup/status", methods=["GET"])
def backup_status():
    m = _get_backup_marker()
    return jsonify({
        "backup_dir": str(BACKUP_DIR),
        "mirror_at": _backup_state["mirror_at"],
        "mirror_files": _backup_state["mirror_files"],
        "last_backup_marker": m.isoformat() if m else None,
        "last_error": _backup_state["last_error"],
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
# Raj, Dec 4: "never a write on its own." Every fixer returns PROPOSALS; the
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


def _ol_book_subjects(isbn: str) -> dict:
    """{subjects, level, work, error} for an ISBN.

    Edition record first: its subjects usually come from the library
    catalogue record for that printing (the clean LC set). Work level is
    the fallback: subjects merged from every edition and language.
    """
    d = _norm_isbn(isbn)
    if not d:
        return {"subjects": [], "level": "", "work": "", "error": "no valid ISBN"}
    try:
        ed = _ol_get(f"/isbn/{d}.json")
    except Exception as e:
        return {"subjects": [], "level": "", "work": "", "error": f"Open Library: {e}"}
    works = [w.get("key", "") for w in (ed.get("works") or []) if isinstance(w, dict)]
    wk = works[0] if works else ""
    pubs = [str(x).strip() for x in (ed.get("publishers") or []) if str(x).strip()]   # v1.8.32
    subj = _ol_subjects_clean(ed.get("subjects"))
    if subj:
        return {"subjects": subj, "level": "edition", "work": wk, "error": "", "publishers": pubs}
    if re.match(r"^/works/OL\d{1,12}W$", wk):
        try:
            w = _ol_get(wk + ".json")
            return {"subjects": _ol_subjects_clean(w.get("subjects")), "level": "work", "work": wk, "error": "",
                    "publishers": pubs}
        except Exception as e:
            return {"subjects": [], "level": "", "work": wk, "error": f"Open Library: {e}", "publishers": pubs}
    return {"subjects": [], "level": "", "work": wk, "error": "", "publishers": pubs}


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
        langs = [str(l.get("key", "")).rsplit("/", 1)[-1] for l in (e.get("languages") or []) if isinstance(l, dict)]
        eds.append({"isbn": isbn, "title": e.get("title", ""), "publishers": "; ".join(e.get("publishers") or []),
                    "date": str(e.get("publish_date") or ""), "languages": ", ".join(langs),
                    "format": str(e.get("physical_format") or ""), "pages": e.get("number_of_pages") or "",
                    "subjects": len(e.get("subjects") or [])})
    # English editions with an ISBN first, then the rest; newest last.
    eds.sort(key=lambda x: (not x["isbn"], "eng" not in x["languages"], x["date"][-4:]))
    return jsonify({"work": work_id, "editions": eds})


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


def _run_fixers(ref: dict, vocab: set = None, network: bool = True) -> list:
    """Proposals for one ref. Reads the ref; never writes anything."""
    props = []
    def add(field, kind, proposed="", source="rule", ticked=False, note="", candidates=None, keywords_source="", group="",
            abstract_source=""):
        props.append({"id": f"{field}:{len(props)}", "field": field, "kind": kind, "group": group,
                      "current": str(ref.get(field, "") or "") if field and not field.startswith("_") else "",
                      "proposed": proposed, "source": source, "ticked": bool(ticked), "note": note,
                      "candidates": candidates or [], "keywords_source": keywords_source,
                      "abstract_source": abstract_source})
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
    reasons = [(i.get("field", ""), i.get("reason", "")) for i in issues if isinstance(i, dict)]
    def has(sub, field=None):
        return [r for f, r in reasons if sub in r and (field is None or f == field)]

    stype = (ref.get("source_type") or "").strip().lower()
    doi = _norm_doi(ref.get("url_doi") or "")
    isbn = _norm_isbn(ref.get("isbn") or "")
    book = stype in ("book", "chapter")
    kw = (ref.get("keywords") or "").strip()
    junk = _keywords_junk(kw)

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
                add("keywords", "set", oa, "OpenAlex", True,
                    "OpenAlex keywords for this DOI (fixed vocabulary, matched to title and abstract).",
                    keywords_source="openalex")
                filled = True
        if not filled and book and isbn and network:
            res = _ol_isbn(isbn)
            if res["subjects"]:
                vocab = vocab if vocab is not None else _library_vocab()
                cands = []
                for s in res["subjects"]:
                    in_lib = normalise_keywords(s) in vocab
                    cands.append({"value": s, "ticked": res["level"] == "edition" or in_lib, "in_library": in_lib})
                add("keywords", "choose", "", f"Open Library ({res['level']})", True,
                    ("Library catalogue subject headings for this edition." if res["level"] == "edition" else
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
        _basis = (ref.get("abstract") or "").strip() or (ref.get("annotation") or "").strip()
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
    if _apa_ctx and _t and _apa_title_style(_t) == "title" and not has("pasted citation"):
        _sc = _apa_title_out(_t, _apa_ctx)
        _low = _apa_lowered_words(_t, _apa_ctx)
        if _sc and _sc != _t:
            add("title", "set", _sc, "rule: APA sentence case", False,
                "APA titles are in sentence case; Zettlr prints this one that way already. Storing it saves you "
                "checking it each time. Names stay capitalized only if Marginalia knows them"
                + (": check " + ", ".join(_low[:6]) + "." if _low else ".")
                + " Fix any it missed in Edit after saving; Marginalia learns from titles you correct.")
    _u = (ref.get("url_doi") or "").strip()
    _m = re.search(r"doi-org\.[\w.-]*(?:cyber\.usask\.ca|proxy[\w.-]*)/(10\.\d{4,9}/\S+)", _u, re.I)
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
            "\"(Ed.)\" in the author field prints as \"(Ed. ).\". Remove it here, then tick Authors are editors in Edit.")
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
    for i in _apa_missing:
        if i["field"] == "publisher" and _pub_proposed:
            continue
        if i["field"] in ("event", "chapter") or (i["field"] == "publisher" and not doi):
            add("_apa", "info", note="APA 7: " + i["reason"] + ". Add it in Edit."
                + (" Find ISBN can fill it from the edition you read." if i["field"] == "publisher" and book and not isbn else ""))
    if has("no DOI", "url_doi") and str(ref.get("doi_none") or "") != "true":
        add("url_doi", "action", "find_doi", note="Search CrossRef for this work's DOI, or mark that none exists.")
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
        # v1.8.24 patch (Raj: "type web without urls are a problem"). APA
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
                f"Tick this instead if {m.group(2)} is right: the key keeps its year (renaming breaks documents) and this warning stops. Tick one, not both.")
        break
    if has("thesis has no genre"):
        add("genre", "pick", "", "rule", False, "Which kind of thesis?", candidates=["Master's thesis", "PhD thesis"])
    for r in has("possible duplicate of"):
        m = re.search(r"possible duplicate of (.+?\.md)", r)
        if m:
            add("_library", "action", "merge", note=r.replace("review: ", ""), candidates=[m.group(1)])
        else:
            add("_library", "info", note=r.replace("review: ", ""))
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
    seen, out = set(), []
    for p in props:
        k = (p["field"], p["kind"], p["proposed"]) if p["kind"] in ("action", "info") and p["field"] != "_library" else p["id"]
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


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
    items = []
    for p in sorted(PEN_DIR.glob("*.json")):
        try:
            e = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not (REFERENCES_DIR / e.get("ref", "")).exists():
            continue
        if e.get("proposals"):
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
    for a in data.get("accept") or []:
        p = by_id.get(a.get("id"))
        if not p or p["kind"] not in ("set", "choose", "pick"):
            continue
        if p["field"] in fields_seen:
            return jsonify({"error": f"two changes to {p['field']} ticked; untick one"}), 409
        if p.get("group") and p["group"] in fields_seen:
            return jsonify({"error": "two alternatives for the same issue are ticked (e.g. change the year AND keep it); untick one"}), 409
        fields_seen.add(p["field"])
        if p.get("group"):
            fields_seen.add(p["group"])
        if p["kind"] == "set":
            val = p["proposed"]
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
    # v1.8.24 patch (Raj: "it did on one and not the other"): check the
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
    basis = (ref.get("abstract") or "").strip() or (ref.get("annotation") or "").strip()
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
        cands.append({"value": s, "ticked": False, "in_library": normalise_keywords(s) in vocab})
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
# Raj, Dec 4: the losing ref's key is kept as an alias, so documents that
# already cite it still resolve. The losing file goes to Trash (restorable).

_MERGE_FIELDS = ["title", "authors", "year", "source_type", "url_doi", "journal", "volume", "issue", "pages",
                 "publisher", "isbn", "genre", "keywords", "verification_status", "reading_status",
                 "physical_holding", "holding_location", "accessed", "author_orcids", "s2_id", "openalex_id"]
_MERGE_SECTIONS = ["abstract", "annotation", "user_notes", "argument_connection", "connections"]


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
    keep, drop = (a, b) if _merge_score(a) >= _merge_score(b) else (b, a)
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
            payload[f] = (kv + "\n\n" if kv else "") + f"(merged from {drop['_filename']})\n" + dv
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
    pdf_file + pdf_sha256, and Holding becomes "pdf" when it was unset.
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
    if (ref.get("physical_holding") or "none").strip().lower() in ("", "none"):
        payload["physical_holding"] = "pdf"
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
# Raj, Dec 10 (6Rs council run): the council invented frameworks and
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
    # "6Rs", "four R's", "7Rs": numbered-R frameworks are one family, so a
    # question about one finds the others (Raj's 6Rs run vs Kirkness's 4Rs).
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
    # consecutive content-word pairs ("indigenous methods", "intellectual risk")
    cw = [w.lower() for w in words if w.lower() not in _STOP and len(w) >= 4]
    for a, b in zip(cw, cw[1:]):
        bg = f"{a} {b}"
        if bg not in terms:
            terms.append(bg)
    return terms[:40]


def _named_terms(prompt: str) -> list:
    """v1.8.30: the specific things a prompt names — the ones a model can
    invent an origin for. Quoted phrases, numbered-R frameworks (by number)
    and acronyms. [{"label": "6Rs", "kind": "rs", "n": 6} | {"label", "kind": "text"}]"""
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


# v1.8.30 (Raj, Dec 10): "Your notes" often hold pasted text. His own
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


def _ref_texts(r: dict) -> dict:
    """The texts of a ref that the library check and grounding use."""
    kw = " ".join(t.replace("-", " ") for t in normalise_keywords(r.get("keywords") or "").split(",")) \
        if not _keywords_junk(r.get("keywords") or "") else ""
    notes = _split_notes(r.get("user_notes") or "")
    return {"keywords": kw, "title": _decode_entities(r.get("title") or ""),
            "own": notes["own"], "pasted": notes["pasted"], "library": notes["library"],
            "abstract": (r.get("abstract") or "").strip()}


_FIELD_PTS = (("keywords", 3.0), ("title", 2.0), ("own", 2.0), ("library", 1.5))
_FIELD_LABEL = {"keywords": "keywords", "title": "title", "own": "your notes", "library": "library description"}


def _library_check(prompt: str, project: str = "", writing: str = "", limit: int = 8) -> dict:
    """v1.8.30 scoring. Per term only the best field counts (broad words no
    longer stack across keywords + title + notes), each term is weighted by
    how rare it is in the library (a word in 40 refs says little, one in two
    says a lot), and terms the prompt names specifically (6Rs, a quoted
    phrase, an acronym) weigh most."""
    import math
    terms = _prompt_terms(prompt)
    named = _named_terms(prompt)
    if not terms:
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
        abs_hits = [t for t in terms if t not in hits and _term_in(t, tx["abstract"])]
        rows.append((r, tx, hits, abs_hits))
    n = max(1, len(refs))
    norm = math.log(n + 1)

    def idf(t):
        return max(0.15, math.log((n + 1) / (df[t] + 1)) / norm) * 2

    named_rs = {nt["n"] for nt in named if nt["kind"] == "rs"}
    named_txt = [nt["label"].lower() for nt in named if nt["kind"] == "text"]
    # v1.8.32: a work the prompt names by its author ("Freire's dialectic")
    # is the anchor. Its refs are matched and ticked even with nothing else
    # in common; when there is an anchor, refs that match only on general
    # words start unticked (the Dec 15 run sent Varela, Murakami and Odell
    # for a question about Freire because the prompt quoted "reality").
    q = _final_block(prompt)
    q_years = set(re.findall(r"\b(1[5-9]\d\d|20\d\d)\b", q))
    def _anchor(r):
        fams = []
        for nm in _csl_names(str(r.get("authors") or "")) + _csl_names(str(r.get("editors") or "")):
            f = str(nm.get("family") or "").strip(" {}").split()[-1:] or [""]
            fams.append(f[0])
        for f in fams:
            if len(f) < 3 or not f[:1].isupper() or f.lower() in _STOP:
                continue
            if not re.search(r"(?<![\w])" + re.escape(f) + r"(?:['’]s)?(?![\w])", q):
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
            why["abstract"] = abs_hits[:5]
        if named_rs and named_rs & _rs_numbers(" ".join(tx[f] for f in ("title", "keywords", "own", "library", "abstract"))):
            score += 4   # names the exact framework asked about
        if score < 3:
            continue
        fname = r["_filename"]
        weight = weights.get(fname, "")
        if scope and any(scope == l.split("|")[0].strip() for l in (r.get("conn_list") or [])):
            score += 1
        if weight == "anchor":
            score += 3
        elif weight == "support":
            score += 1
        useful = bool(tx["abstract"] or tx["own"] or tx["library"])
        if useful:
            score += 1   # can actually ground something: rank above title-only refs
        ann = (r.get("annotation") or "").strip()
        thin = []
        if not tx["abstract"]:
            thin.append("no abstract — 🔧 Fix can look for one" if (_norm_doi(r.get("url_doi") or "") or r.get("isbn")) else "no abstract")
        if not tx["own"]:
            thin.append("no notes from you — add a line in Edit (only you can)")
        if tx["pasted"]:
            thin.append("your notes hold pasted model or web text (Claude: / Gemini / 'net / web) — not sent")
        if not tx["abstract"] and ann and not _ai_like(ann) and _norm_doi(r.get("url_doi") or ""):
            thin.append("the AI annotation may be the publisher's abstract (older DOI imports put it there) — 🔧 Fix can check and copy it")
        elif not useful and ann:
            thin.append("only an AI annotation — model text, not sent")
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
                    "anchor": bool(anchor),
                    "specific": any(" " in t or t in named_txt or t == "§rs-framework" for t in hits)})
    out.sort(key=lambda m: -m["score"])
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
    # Named terms: does ANY ref in the library mention them?
    named_out = []
    for nt in named:
        found = [rw[0].get("export_key", "") for rw in rows
                 if _named_in(nt, " ".join(rw[1][f] for f in ("title", "keywords", "own", "library", "abstract")))]
        item = {"label": nt["label"], "found": len(found), "keys": found[:5]}
        if nt["kind"] == "rs" and not found:
            others = sorted({x for rw in rows for x in _rs_numbers(" ".join(rw[1][f] for f in ("title", "keywords", "own", "library", "abstract")))})
            item["others"] = [f"{x}Rs" for x in others]
        named_out.append(item)
    return {"terms": terms, "matches": out[:limit], "named": named_out}


def _grounding_block(files: list, check_ran: bool, prompt: str = "", scope: str = "") -> tuple:
    """([LIBRARY CONTEXT] text for the models, keys supplied, meta per ref).

    v1.8.30: own notes, library descriptions and abstracts are content; pasted
    model/web text in the notes is never sent. Refs with none of these go
    under RELATED TITLES with an instruction not to cite them for specific
    claims. Named terms the prompt uses that no supplied text contains are
    stated to the models.
    """
    refs = {r["_filename"]: r for r in read_all_references()}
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
        has_content = bool(tx["abstract"] or tx["own"] or tx["library"])
        meta_out.append({"key": key, "file": f, "surnames": _all_surnames(r.get("authors") or ""),
                         "year": str(r.get("year") or ""), "title_only": not has_content})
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
        if tx["own"]:
            block.append("  Researcher's own notes: " + re.sub(r"\s+", " ", tx["own"])[:800])
        parts.append("\n".join(block))
        sent_text.append(" ".join(tx[k] for k in ("title", "keywords", "abstract", "library", "own")))
    if parts or titles:
        text = ("[LIBRARY CONTEXT — sources from the researcher's own library, chosen by the researcher]\n"
                "Ground your answer in these sources where they are relevant and cite them by @key. "
                "If you state something that is not in these sources, say it comes from general knowledge. "
                "Do not invent frameworks, terms, lists or attributions. If a named framework is not described "
                "in these sources and you are unsure of its origin or contents, say so plainly.")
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
        text += "\n[END LIBRARY CONTEXT]"
        return text, keys, meta_out
    if check_ran:
        return ("[LIBRARY CHECK — the researcher's library has no source matching this question. "
                "Mark claims you cannot verify as unverified, and do not attribute frameworks, terms "
                "or lists to authors unless you are sure.]"), [], []
    return "", [], []


def _all_surnames(authors: str) -> list:
    """Lowercase surnames of every author ("Kirkness, V. J.; Barnhardt, R." → [kirkness, barnhardt])."""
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


@app.route("/api/library-check", methods=["POST"])
def library_check_route():
    """Matches for a prompt (no model, writes nothing)."""
    d = request.json or {}
    prompt = str(d.get("prompt") or "")[:8000]
    if not prompt.strip():
        return jsonify({"terms": [], "matches": []})
    return jsonify(_library_check(prompt, str(d.get("project") or ""), str(d.get("writing") or "")))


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
# Raj, Dec 10: "mark the heavier weight sources … notes can only go so far".
# Weight = how much a source carries for a project or writing piece:
# anchor / support / context. Separate from stance (supports / critiques),
# set only by the researcher (A/S/C chip), never proposed by a fixer or a
# model. Stored as one internal frontmatter line, never exported:
#   weights: phd_core=anchor, chapter-2=support, *=context   (* = default)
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
        for k in [r.get("export_key", "")] + _aliases(r):
            if k:
                key_to_file[k] = r["_filename"]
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
