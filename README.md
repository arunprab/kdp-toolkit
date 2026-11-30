# kdp-toolkit

*By Arunkumar*

Two checkers for people publishing on Kindle Direct Publishing, usable as a **CLI**, as **Claude Code skills**, or as
**slash commands** (one plugin):

| Tool | For | Command |
|------|-----|---------|
| **`kdp-print-preflight`** | print-ready **interior PDFs** (paperback / hardcover) | `/kdp-print-preflight book.pdf` |
| **`kindle-epub-qa`** | **Kindle EPUBs**, especially fixed-layout picture/activity books, plus **alt text written by Claude** | `/kindle-epub-qa book.epub` |

It sits next to [`pdf-to-kindle`](https://github.com/arunprab/pdf-to-kindle) (which *makes* a fixed-layout EPUB from a
PDF): convert with that, then check with this.

> **Not affiliated with Amazon.** Kindle and KDP are trademarks of Amazon.com, Inc. The rules are a dated snapshot of
> KDP's public help pages (ruleset date is printed in every report). A pass here is *not* a guarantee KDP accepts the
> file: always confirm in **KDP Print Previewer** / **Kindle Previewer**.

---

## Quick start

```bash
cd kdp-toolkit
pip3 install -r requirements.txt          # pypdf + Pillow   (optional: poppler for exact text margins)

python3 -m kdp_toolkit preflight my-interior.pdf --binding paperback --ink bw --paper white
python3 -m kdp_toolkit epub-qa  my-book.epub
```

Exit code is `1` when there are errors (or warnings with `--strict`), so both fit in CI. `--json` gives machine-readable output.

### As a Claude Code plugin

```text
/plugin marketplace add /path/to/kdp-toolkit
/plugin install kdp-toolkit@kdp-toolkit-local
```

Then ask in plain language (*"will KDP accept this PDF as a 6×9 paperback?"*, *"check this EPUB and write alt text for
the pictures"*) or run `/kdp-print-preflight …` / `/kindle-epub-qa …`.

---

## 1. Print preflight

```bash
python3 -m kdp_toolkit preflight book.pdf [--binding paperback|hardcover] [--ink bw|standard|premium]
                                  [--paper white|cream] [--trim 6x9] [--bleed | --no-bleed] [--json] [--strict]
```

Trim size and bleed are **auto-detected** from the page size (trim, or trim + 0.125″ on the outside edge and +0.25″ in height).

Example, on the small sample PDF from `pdf-to-kindle` (3 pages, Helvetica not embedded):

```
KDP print preflight: sample.pdf   (ruleset 2026-11-29)
Detected: 3 pages, 6.000 x 9.000 in page (trim 6x9, no bleed), paperback black & white, white paper, 0.1 MB
Required margins for 3 pages: inside 0.375 in, top/bottom/outside 0.250 in (from the PDF page edge)
Fonts: 3 (0 embedded, 3 used-but-not-embedded)

ERROR FONT_NOT_EMBEDDED: Fonts used for text but not embedded: Helvetica, Helvetica-Bold, Helvetica-Oblique.  [pages 2-3]
ERROR PAGES_TOO_FEW: 3 pages; minimum for this configuration is 24.
WARN  COLOUR_IN_BW: Colour content found but the interior is set to black & white ink; KDP prints it in greyscale.  [pages 1-3]
WARN  IMAGE_LOW_RES: 1 image(s) below 300 ppi at placed size (lowest 210 ppi); they may print soft.  [pages 2]
...
Result: 2 error(s), 3 warning(s), 3 note(s)  ->  FAIL
```

| Check | Code(s) | Severity | Rule |
|-------|---------|----------|------|
| One page size, matches a KDP trim (± bleed) | `PAGE_SIZE_MIXED`, `TRIM_UNSUPPORTED`, `TRIM_CUSTOM`, `BLEED_MISMATCH` | error / info | hardcover: 5 trims; paperback: common + custom range |
| Page count for binding/ink/paper | `PAGES_TOO_FEW`, `PAGES_TOO_MANY`, `PAGES_ODD`, `OPTION_UNAVAILABLE` | error / info | e.g. paperback 24–828 (B&W white), hardcover 75–550 |
| **Inside (gutter) margin by page count**, outside/top/bottom | `MARGIN_INSIDE`, `MARGIN_OUTSIDE/TOP/BOTTOM`, `IMAGE_IN_MARGIN` | error / warn | 0.375″ (24–150 p) … 0.875″ (701–828 p); 0.25″ (0.375″ with bleed) |
| Fonts embedded | `FONT_NOT_EMBEDDED`, `FONT_DECLARED_UNUSED`, `FONT_SUBSET` | error / warn / info | embed all fonts |
| Minimum text size | `FONT_TOO_SMALL` | warn | ≥ 7 pt |
| Image resolution | `IMAGE_LOW_RES` | warn | ≥ 300 ppi at placed size |
| Transparency | `TRANSPARENCY` | warn | flatten |
| Things KDP asks you to remove | `ANNOTATIONS`, `BOOKMARKS`, `FORM_FIELDS`, `METADATA`, `ENCRYPTED` | warn / info / error | no security, comments, bookmarks |
| Colour vs ink | `COLOUR_IN_BW`, `NO_COLOUR` | warn / info | B&W prints greyscale; colour costs more |
| File size | `FILE_TOO_LARGE` | error | 650 MB |

How it measures: **fonts, images, sizes, colours and transparency** come from the PDF's content streams (pypdf only).
**Text margins** use exact word boxes from `pdftotext -bbox` when poppler is installed; if that tool is missing or crashes
on the file, those pages fall back to an estimate from font widths, which only reports clear violations and never as an error.
Vector graphics (rules, boxes, drawings) are not included in the margin check.

Page 1 is treated as a right-hand page, so odd pages have their inside edge on the left and even pages on the right.

---

## 2. Kindle EPUB QA

```bash
python3 -m kdp_toolkit epub-qa book.epub [--epubcheck /path/to/epubcheck.jar] [--json] [--strict]
```

| Area | Codes | Notes |
|------|-------|-------|
| **Images vanish in Kindle** | `KINDLE_SVG_IMAGE_HREF` (error), `INLINE_SVG` (warn) | Inline SVG `<image href>` without `xlink:href` is dropped by Kindle's converter; use HTML `<img>` |
| Fixed layout | `NO_VIEWPORT`, `VIEWPORT_MIXED`, `FONTS_NOT_EMBEDDED`, `IMAGE_ONLY_PAGES`, `NO_ORIGINAL_RESOLUTION` | viewport per page, one size, fonts embedded |
| Package | `NO_TITLE`, `NO_AUTHOR`, `NO_LANGUAGE`, `NO_IDENTIFIER`, `NO_MODIFIED`, `MIMETYPE`, `MANIFEST_MISSING`, `SPINE_UNKNOWN` | structure and required metadata |
| Navigation | `NO_NAV`, `EMPTY_TOC`, `TOC_BROKEN_LINK`, `BROKEN_LINK`, `BROKEN_FRAGMENT` | nav document + links |
| Cover | `NO_COVER`, `COVER_SMALL`, `COVER_BELOW_IDEAL` | ≥ 1000 px longest side (2560×1600 ideal) |
| Resources | `EXTERNAL_RESOURCE`, `IMAGE_FORMAT`, `IMAGE_UPSCALED`, `IMAGE_LOW_DENSITY`, `IMAGE_HUGE`, `FONT_FORMAT`, `FONT_MISSING`, `SCRIPTS`, `MEDIA` | everything must be inside the book; JPEG/PNG; TTF/OTF fonts |
| Accessibility | `ALT_MISSING` (warn), `ALT_GENERIC` (info), `NO_A11Y_META`, `NO_PAGE_LANG` | see alt text below |
| Size | `FILE_TOO_LARGE` | 650 MB |

It can also merge the output of an **epubcheck you already have** (`--epubcheck`). It never downloads or installs one.

### Alt text with Claude

```bash
python3 -m kdp_toolkit alt-export book.epub -o alt.json --images-dir alt_images   # images lacking real alt + page context
#  Claude (or you) views each image and fills "alt" (≤125 chars) or sets "decorative": true
python3 -m kdp_toolkit alt-apply  book.epub alt.json -o book-alt.epub              # writes a NEW epub
python3 -m kdp_toolkit epub-qa    book-alt.epub
```

`alt-apply` changes only the `alt="…"` attributes (everything else is copied byte for byte), escapes the text, and refuses to
overwrite the input. In Claude Code the `kindle-epub-qa` skill runs the whole loop: it looks at each exported image and
writes the descriptions.

---

## Real-world results (why it exists)

Running the tool on files made for this project's sibling repos surfaced real issues, e.g.:

- a 110-page 6×9 children's-book PDF: **Helvetica used but not embedded** (KDP would reject for print) and images at
  105–210 ppi;
- a 536-page 8.25×11 puzzle-book PDF: tiny text (5–6.6 pt, 1.9 pt in a decorative infographic) below KDP's 7 pt guidance, and a
  colour, 123 ppi, transparent logo on page 1 in a black-and-white interior;
- an EPUB whose images disappeared in Kindle Previewer: inline SVG `<image href>` (now `KINDLE_SVG_IMAGE_HREF`).

---

## Limits

- Rules are a snapshot (`kdp_toolkit/rules.py`, `RULESET`); KDP changes them and some numbers vary by trim size.
- Cover files, spine width and cover templates are out of scope (KDP's cover calculator covers them).
- It reads PDF content streams, not rendered pixels: complex vector art, patterns and shadings are not analysed for colour/margins.
- Not checked: bleed content actually extending past the trim, crop marks, PDF/X conformance, text-as-outlines, hyperlinks' targets in print.
- EPUB QA is heuristic for Kindle behaviour; it cannot run Kindle Previewer.

## Keeping the rules current

Edit `kdp_toolkit/rules.py` (all numbers and trim lists live there, with the source URLs), bump `RULESET`, run the tests.

## Project layout

```
kdp-toolkit/
├── .claude-plugin/        plugin.json, marketplace.json, icon.png
├── skills/                kdp-print-preflight/, kindle-epub-qa/   (SKILL.md each)
├── commands/              kdp-print-preflight.md, kindle-epub-qa.md
├── kdp_toolkit/
│   ├── rules.py           KDP numbers + sources (edit here when KDP changes)
│   ├── print_preflight.py PDF analysis + findings
│   ├── epub_qa.py         EPUB analysis + findings
│   ├── alt_text.py        export / apply alt text
│   ├── common.py          Finding/Report model, page-range formatting
│   └── cli.py
└── tests/                 13 tests (generated PDFs/EPUBs; reportlab needed for PDF tests)
```

```bash
pip3 install -r requirements-dev.txt && python3 -m unittest discover -s tests -v
```

## License

MIT, © 2026 Arunkumar. `tests/fixtures/LiberationSans-Regular.ttf` is Liberation Sans (SIL OFL 1.1).
