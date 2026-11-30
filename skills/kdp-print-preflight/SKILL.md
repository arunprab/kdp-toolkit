---
name: kdp-print-preflight
description: Check a print-ready interior PDF against Amazon KDP print rules before upload - trim size and bleed, page-count limits, inside/outside margins by page count, embedded fonts, image resolution, transparency, minimum font size, annotations/bookmarks. Use when the user is preparing a paperback or hardcover for KDP, asks "will KDP accept this PDF", "check my margins/gutter/fonts", or hits a KDP upload error for a PDF.
---

# KDP print-PDF preflight

Runs `kdp-toolkit preflight` (bundled Python, needs `pypdf` + `Pillow`; `pdftotext` from poppler is optional and makes text-margin checks exact).

## Steps

1. Get the PDF path. Work out (ask only for what you cannot infer):
   - **binding** `paperback` | `hardcover`
   - **ink** `bw` | `standard` | `premium` (colour) and **paper** `white` | `cream`
   - **trim**/**bleed**: auto-detected from the page size; pass `--trim WxH` and `--bleed`/`--no-bleed` only if detection is wrong.
2. Deps: `python3 -c "import pypdf, PIL"`; if it fails, `pip3 install -r "${CLAUDE_PLUGIN_ROOT}/requirements.txt"`.
3. Run:
   ```bash
   PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m kdp_toolkit preflight "<file.pdf>" --binding paperback --ink bw --paper white
   ```
   (`--json` for machine-readable, `--strict` to fail on warnings.) Large books take ~10-60 s.
4. Report tersely, most severe first: errors (will be rejected / must fix), warnings (likely problems), notes. For each give the page ranges and the concrete fix. Distinguish **estimated** margin findings from exact ones.
5. Do **not** modify or "fix" the user's PDF unless asked; propose changes to the generator/source instead (e.g. embed TrueType fonts, raise the inside margin to the table value for the page count, increase image resolution).
6. Close by saying the rules are a snapshot (ruleset date is printed) and the result must still be confirmed in KDP's Print Previewer.

## Notes

- Inside (gutter) margin depends on page count (24-150: 0.375", 151-300: 0.5", 301-500: 0.625", 501-700: 0.75", 701-828: 0.875"); changing the page count can change the requirement.
- "Font declared but unused" (ReportLab's default Helvetica) is a warning, not an error; fonts actually used for text but not embedded are errors.
- Colour content in a black-and-white interior is reported because KDP converts it to greyscale.
- Never claim a PDF "will pass KDP"; say it "passes these checks".
