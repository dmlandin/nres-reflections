#!/usr/bin/env python3
"""
build_reflections_search.py
---------------------------
Extracts reflections from one or more NRES Reflection Book PDFs and bakes
them into a single self-contained HTML file that can be pasted into a
Google Sites HTML embed.

Usage:
    python build_reflections_search.py <pdf_file_or_folder> [...] -o output.html

Example:
    python build_reflections_search.py ./pdfs -o reflections_search.html

The output HTML is fully self-contained: search index inlined as JSON,
Fuse.js loaded from CDN, no external data files needed.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from html import escape

try:
    import pdfplumber
except ImportError:
    print("Missing dependency. Install with: pip install pdfplumber", file=sys.stderr)
    sys.exit(1)


SUBMITTED_BY_RE = re.compile(
    r'Submitted\s+by\s*:?\s*\n?\s*([^\n]+?)\s*$',
    re.MULTILINE | re.IGNORECASE,
)
CONT_MARKER_RE = re.compile(r'\(\s*cont\.?\s*\)\s*$', re.IGNORECASE)

# Fallback: some pages in Volume I forget the "Submitted by" prefix entirely
# and just put the submitter's bare name on the final line. We accept those
# only when the page also contains the ∞ divider (strong structural signal
# this is a real reflection page, not a cover/intro).
DIVIDER = '∞'
BARE_NAME_RE = re.compile(
    r'^([A-Z][A-Za-z\'\-\.]+(?:\s+[A-Z][A-Za-z\'\-\.]+){0,3})\s*$'
)
SPLIT_RE = re.compile(r'What\s+does\s+this\s+reflection\s+mean\s+to\s+you\s*\??', re.IGNORECASE)
VOLUME_RE = re.compile(r'Volume[_\s\-]*([IVXLCDM]+|\d+)', re.IGNORECASE)


def detect_volume(pdf_path: Path, pdf_title: str = "") -> str:
    """Guess volume label from filename or PDF title metadata."""
    for candidate in (pdf_path.stem, pdf_title):
        if not candidate:
            continue
        m = VOLUME_RE.search(candidate)
        if m:
            return m.group(1).upper()
    return "?"


def clean_text(s: str) -> str:
    """Collapse whitespace, strip form feeds."""
    s = s.replace("\x0c", " ")
    s = re.sub(r'[ \t]+', ' ', s)
    s = re.sub(r'\n{3,}', '\n\n', s)
    return s.strip()


def extract_from_pdf(pdf_path: Path) -> list[dict]:
    """Return a list of reflection dicts from one PDF.

    Handles multi-page reflections by merging pages that end with a
    "(cont.)" marker into the next page. The page number recorded is
    the first page of the reflection.
    """
    reflections = []
    with pdfplumber.open(pdf_path) as pdf:
        pdf_title = (pdf.metadata or {}).get("Title", "")
        volume = detect_volume(pdf_path, pdf_title)

        pending_text = ""
        pending_start_page = None

        for page_num, page in enumerate(pdf.pages, start=1):
            raw = (page.extract_text() or "").strip()
            if not raw:
                continue

            # If this page is a continuation of a prior page, append it
            if pending_text:
                combined = pending_text + "\n" + raw
                start_page = pending_start_page
            else:
                combined = raw
                start_page = page_num

            # Does THIS page end with (cont.)? If so, defer to next page.
            if CONT_MARKER_RE.search(combined):
                pending_text = CONT_MARKER_RE.sub("", combined).strip()
                pending_start_page = start_page
                continue

            # Otherwise process as a complete reflection (if it is one)
            pending_text = ""
            pending_start_page = None

            m = SUBMITTED_BY_RE.search(combined)
            submitter = None
            body = combined

            if m:
                submitter = m.group(1).strip().rstrip('.').rstrip()
                body = SUBMITTED_BY_RE.sub("", combined).strip()
            elif DIVIDER in combined:
                # Fallback: page has the ∞ divider but no "Submitted by"
                # label (rare — seen in a few Vol I pages). Accept the last
                # non-empty line if it looks like a bare name.
                lines = [l.rstrip() for l in combined.splitlines() if l.strip()]
                if lines:
                    candidate = lines[-1].strip().rstrip('.').rstrip()
                    if candidate != DIVIDER and BARE_NAME_RE.match(candidate):
                        submitter = candidate
                        # Strip the name line from the body
                        body = "\n".join(lines[:-1]).strip()

            if not submitter:
                continue  # cover / intro / blank — not a reflection

            if submitter.endswith(DIVIDER):
                submitter = submitter[:-1].strip()

            parts = SPLIT_RE.split(body, maxsplit=1)
            if len(parts) == 2:
                quote = clean_text(parts[0])
                response = clean_text(parts[1])
            else:
                quote = clean_text(body)
                response = ""

            reflections.append({
                "page": start_page,
                "source": pdf_path.name,
                "volume": volume,
                "submitter": submitter,
                "quote": quote,
                "response": response,
            })
    return reflections


def collect_pdfs(paths: list[str]) -> list[Path]:
    """Expand folder arguments to PDF file lists."""
    result = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            result.extend(sorted(p.glob("*.pdf")))
        elif p.is_file() and p.suffix.lower() == ".pdf":
            result.append(p)
        else:
            print(f"Warning: skipping {raw} (not a PDF or folder)", file=sys.stderr)
    return result


def build_html(reflections: list[dict], title: str = "Reflections Search") -> str:
    """Produce a self-contained HTML file with the index embedded."""
    index_json = json.dumps(reflections, ensure_ascii=False, separators=(",", ":"))
    volumes = sorted({r["volume"] for r in reflections})
    volume_options = "\n".join(
        f'<option value="{escape(v)}">Volume {escape(v)}</option>' for v in volumes
    )
    count = len(reflections)

    return HTML_TEMPLATE.replace("__TITLE__", escape(title)) \
        .replace("__COUNT__", str(count)) \
        .replace("__VOLUME_OPTIONS__", volume_options) \
        .replace("__INDEX_JSON__", index_json)


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<script src="https://cdn.jsdelivr.net/npm/fuse.js@7.0.0/dist/fuse.min.js"></script>
<style>
  :root {
    --bg: #faf7f2;
    --surface: #ffffff;
    --ink: #2a2622;
    --ink-soft: #6b655e;
    --accent: #7a5a3a;
    --accent-soft: #f0e6d8;
    --border: #e6dfd3;
    --highlight: #fff4c9;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  body {
    font-family: "Georgia", "Iowan Old Style", "Palatino", serif;
    background: var(--bg);
    color: var(--ink);
    line-height: 1.55;
    padding: 28px 20px 60px;
  }
  .wrap { max-width: 820px; margin: 0 auto; }
  header { text-align: center; margin-bottom: 26px; }
  h1 {
    margin: 0 0 6px;
    font-size: 28px;
    font-weight: 400;
    letter-spacing: 0.02em;
  }
  .tagline { color: var(--ink-soft); font-style: italic; font-size: 15px; }
  .controls {
    display: flex;
    gap: 10px;
    margin-bottom: 20px;
    flex-wrap: wrap;
  }
  #q {
    flex: 1 1 240px;
    padding: 12px 14px;
    font-size: 16px;
    font-family: inherit;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    color: var(--ink);
    transition: border-color 0.15s;
  }
  #q:focus { outline: none; border-color: var(--accent); }
  #volume {
    padding: 12px 14px;
    font-size: 15px;
    font-family: inherit;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    color: var(--ink);
    cursor: pointer;
  }
  .meta-row {
    display: flex;
    justify-content: space-between;
    font-size: 13px;
    color: var(--ink-soft);
    margin-bottom: 14px;
    padding: 0 2px;
  }
  .results { display: flex; flex-direction: column; gap: 12px; }
  .card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 16px 18px;
    cursor: pointer;
    transition: border-color 0.15s, box-shadow 0.15s;
  }
  .card:hover {
    border-color: var(--accent);
    box-shadow: 0 2px 8px rgba(122, 90, 58, 0.08);
  }
  .card-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 12px;
    margin-bottom: 8px;
  }
  .submitter {
    font-weight: 600;
    font-size: 15px;
    color: var(--ink);
  }
  .locator {
    font-size: 12px;
    color: var(--ink-soft);
    white-space: nowrap;
    font-family: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
  }
  .snippet {
    font-size: 15px;
    color: var(--ink);
    display: -webkit-box;
    -webkit-line-clamp: 3;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }
  .card.expanded .snippet { -webkit-line-clamp: unset; overflow: visible; }
  .card.expanded { background: var(--accent-soft); }
  .expanded-body { display: none; margin-top: 12px; font-size: 15px; }
  .card.expanded .expanded-body { display: block; }
  .expanded-body .quote {
    border-left: 3px solid var(--accent);
    padding: 2px 14px;
    margin: 0 0 12px;
    font-style: italic;
    color: var(--ink);
    white-space: pre-wrap;
  }
  .expanded-body .response-label {
    font-size: 12px;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--ink-soft);
    margin: 0 0 4px;
    font-style: normal;
  }
  .expanded-body .response {
    white-space: pre-wrap;
    margin: 0;
  }
  mark {
    background: var(--highlight);
    color: inherit;
    padding: 0 2px;
    border-radius: 2px;
  }
  .empty {
    text-align: center;
    color: var(--ink-soft);
    padding: 40px 20px;
    font-style: italic;
  }
  footer {
    text-align: center;
    color: var(--ink-soft);
    font-size: 12px;
    margin-top: 40px;
    padding-top: 20px;
    border-top: 1px solid var(--border);
  }
  footer a {
    color: var(--accent);
    text-decoration: none;
    border-bottom: 1px dotted var(--accent);
  }
  footer a:hover { border-bottom-style: solid; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>Reflections Library</h1>
    <div class="tagline">A searchable collection of our favorite reflections</div>
  </header>

  <div class="controls">
    <input id="q" type="search" placeholder="Search by keyword, topic, author, or submitter…" autocomplete="off" autofocus>
    <select id="volume">
      <option value="">All volumes</option>
      __VOLUME_OPTIONS__
    </select>
  </div>

  <div class="meta-row">
    <span id="count">__COUNT__ reflections indexed</span>
    <span id="hint">Tap a result to read the full reflection</span>
  </div>

  <div id="results" class="results"></div>

  <footer>Built from the NRES Reflection Books · Click any card to expand · <a href="https://github.com/dmlandin/nres-reflections/issues/new" target="_blank" rel="noopener">Report a bug or request a feature</a></footer>
</div>

<script>
const DATA = __INDEX_JSON__;

const fuse = new Fuse(DATA, {
  keys: [
    { name: "quote", weight: 0.55 },
    { name: "response", weight: 0.30 },
    { name: "submitter", weight: 0.15 },
  ],
  includeScore: true,
  threshold: 0.2,           // tighter: favors real word matches over character-scatter
  distance: 200,            // how far into a field a match can be
  ignoreLocation: true,     // match anywhere in the field
  minMatchCharLength: 3,
  useExtendedSearch: false,
});

const qEl = document.getElementById("q");
const volEl = document.getElementById("volume");
const resultsEl = document.getElementById("results");
const countEl = document.getElementById("count");

function escapeHtml(s) {
  return (s || "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[c]);
}

function escapeRegExp(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// Build a single regex that matches any whole query word (case-insensitive),
// tolerating simple suffix variations (e.g. fear -> fears, fearful).
function buildHighlightRegex(query) {
  const words = query
    .split(/\s+/)
    .map(w => w.replace(/[^\p{L}\p{N}'-]/gu, ""))
    .filter(w => w.length >= 3);
  if (!words.length) return null;
  const pattern = words.map(w => escapeRegExp(w) + "\\w{0,4}").join("|");
  return new RegExp("(" + pattern + ")", "giu");
}

// Find a good snippet window — centered on the first match if there is one,
// otherwise the start of the field.
function buildSnippet(item, regex) {
  const source = item.quote || item.response || "";
  if (!source) return "";
  const radius = 120;
  const max = 260;

  let start = 0, end = Math.min(source.length, max);
  if (regex) {
    regex.lastIndex = 0;
    const m = regex.exec(source);
    if (m) {
      start = Math.max(0, m.index - radius);
      end = Math.min(source.length, m.index + m[0].length + radius);
    }
  }
  let snippet = source.slice(start, end).replace(/\s+/g, " ").trim();
  if (start > 0) snippet = "…" + snippet;
  if (end < source.length) snippet = snippet + "…";

  // Escape, then reapply highlighting (regex runs on the escaped string —
  // safe because our regex only matches word characters, which HTML-escape
  // to themselves).
  let out = escapeHtml(snippet);
  if (regex) {
    regex.lastIndex = 0;
    out = out.replace(regex, "<mark>$1</mark>");
  }
  return out;
}

function renderResults(items, query) {
  if (!items.length) {
    resultsEl.innerHTML = '<div class="empty">No reflections match that search.</div>';
    countEl.textContent = "0 results";
    return;
  }
  countEl.textContent = items.length + (items.length === 1 ? " result" : " results");
  const regex = query ? buildHighlightRegex(query) : null;
  const html = items.map((result, idx) => {
    const item = result.item || result;
    const snippet = buildSnippet(item, regex);
    const locator = `Vol ${escapeHtml(item.volume)} · p.${item.page}`;
    return `
      <div class="card" data-idx="${idx}">
        <div class="card-head">
          <span class="submitter">${escapeHtml(item.submitter)}</span>
          <span class="locator">${locator}</span>
        </div>
        <div class="snippet">${snippet}</div>
        <div class="expanded-body">
          ${item.quote ? `<div class="quote">${escapeHtml(item.quote)}</div>` : ""}
          ${item.response ? `<div class="response-label">Reflection</div><div class="response">${escapeHtml(item.response)}</div>` : ""}
        </div>
      </div>`;
  }).join("");
  resultsEl.innerHTML = html;
}

function currentFilteredData() {
  const v = volEl.value;
  return v ? DATA.filter(r => r.volume === v) : DATA;
}

function runSearch() {
  const query = qEl.value.trim();
  const filtered = currentFilteredData();
  if (!query) {
    // Show a sample — first 25 entries — when no query
    renderResults(filtered.slice(0, 25).map(item => ({ item })), "");
    countEl.textContent = filtered.length + " reflections indexed" + (volEl.value ? " (filtered)" : "");
    return;
  }
  // Rebuild Fuse index on filtered data if volume selected
  const activeFuse = volEl.value
    ? new Fuse(filtered, fuse.options)
    : fuse;
  const results = activeFuse.search(query).slice(0, 60);
  renderResults(results, query);
}

resultsEl.addEventListener("click", (e) => {
  const card = e.target.closest(".card");
  if (card) card.classList.toggle("expanded");
});

let debounce;
qEl.addEventListener("input", () => {
  clearTimeout(debounce);
  debounce = setTimeout(runSearch, 120);
});
volEl.addEventListener("change", runSearch);

runSearch(); // initial render
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="Build a self-contained reflections search page from PDF files.")
    ap.add_argument("inputs", nargs="+", help="PDF file(s) or folder(s) containing PDFs")
    ap.add_argument("-o", "--output", default="reflections_search.html", help="Output HTML file")
    ap.add_argument("--json-out", default=None, help="Optional: also write the raw search index as JSON")
    args = ap.parse_args()

    pdfs = collect_pdfs(args.inputs)
    if not pdfs:
        print("No PDFs found.", file=sys.stderr)
        sys.exit(1)

    all_reflections = []
    for pdf in pdfs:
        print(f"Processing {pdf.name} …", file=sys.stderr)
        refs = extract_from_pdf(pdf)
        print(f"  extracted {len(refs)} reflections", file=sys.stderr)
        all_reflections.extend(refs)

    # Sort by volume, then submitter
    all_reflections.sort(key=lambda r: (r["volume"], r["submitter"].lower()))

    html = build_html(all_reflections)
    Path(args.output).write_text(html, encoding="utf-8")
    print(f"\nWrote {args.output} ({len(html):,} bytes, {len(all_reflections)} reflections).", file=sys.stderr)

    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(all_reflections, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"Wrote {args.json_out}.", file=sys.stderr)


if __name__ == "__main__":
    main()
