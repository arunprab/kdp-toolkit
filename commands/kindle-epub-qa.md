---
description: QA a Kindle EPUB (fixed-layout aware) and optionally write alt text
argument-hint: <book.epub> [--epubcheck /path/to/epubcheck.jar]   (add "alt text" to also write image descriptions)
allowed-tools: Bash(python3:*), Bash(pip3:*), Read, Write, Edit
---

QA an EPUB for Kindle, following the `kindle-epub-qa` skill's workflow.

Arguments: $ARGUMENTS

1. If no EPUB path is given, ask for it.
2. Check deps (`python3 -c "import pypdf, PIL"`; install from `${CLAUDE_PLUGIN_ROOT}/requirements.txt` if missing).
3. Run `PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m kdp_toolkit epub-qa <the epub path and any flags>` and summarise errors, warnings, notes with page numbers and fixes.
4. If the user asked for alt text (or the check shows many generic/missing alt texts and they agree), run the alt-text workflow from the skill (export, view each image, write descriptions, apply to a NEW `-alt.epub`, re-check).
