---
name: kindle-epub-qa
description: QA a Kindle EPUB (especially fixed-layout children's/picture/activity books) before KDP upload - detects inline-SVG images Kindle silently drops, missing viewport/fonts/cover/TOC, broken links, remote resources, bad image formats, and missing or generic alt text; can have Claude write real alt text by looking at each image. Use when the user wants an EPUB checked for Kindle/KDP, images or text vanish in Kindle Previewer, or wants accessibility/alt text for an EPUB.
---

# Kindle EPUB QA (+ alt text)

## Check

```bash
PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m kdp_toolkit epub-qa "<book.epub>"
```
(`--json`, `--strict`.) Deps: `pypdf`/`Pillow` per `${CLAUDE_PLUGIN_ROOT}/requirements.txt`. Report errors first (with page numbers), then warnings, then notes, each with the fix.

Optional extra validator: only if the user already has `epubcheck`, pass `--epubcheck /path/to/epubcheck.jar` (or the command). Do not download and run jars yourself.

## Write alt text (value-add)

1. Export the worklist and images:
   ```bash
   PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m kdp_toolkit alt-export "<book.epub>" -o alt.json --images-dir alt_images
   ```
2. Open `alt.json`. For **each** item, view `image_file` with the Read tool (it displays images), use `page_title`/`page_text` for context, and set `alt`:
   - <= 125 characters, describes what a reader who cannot see the image needs; no "Image of..."; child-appropriate for kids' books; no invented facts not visible in the image or page text.
   - Purely decorative images: set `"decorative": true` and leave `alt` empty.
   - Many images (50+): work in batches and tell the user how many remain; do not skip silently.
3. Apply to a NEW file (never overwrite the original):
   ```bash
   PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m kdp_toolkit alt-apply "<book.epub>" alt.json -o "<book>-alt.epub"
   ```
4. Re-run `epub-qa` on the new file and show the before/after counts. Show 3-5 sample descriptions to the user for a quality check.

## Notes

- `KINDLE_SVG_IMAGE_HREF` is the classic cause of "images missing in Kindle Previewer": inline SVG `<image href>` without `xlink:href`. The robust fix is HTML `<img>` with absolutely positioned elements (what the `pdf-to-kindle` converter emits).
- This tool cannot run Kindle Previewer; tell the user to preview on the target device profiles before uploading.
