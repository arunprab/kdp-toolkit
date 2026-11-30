---
description: Preflight a print PDF against Amazon KDP print rules
argument-hint: <file.pdf> [--binding paperback|hardcover] [--ink bw|standard|premium] [--paper white|cream] [--trim 6x9] [--bleed]
allowed-tools: Bash(python3:*), Bash(pip3:*), Read
---

Run the KDP print preflight on a PDF, following the `kdp-print-preflight` skill's workflow.

Arguments: $ARGUMENTS

1. If no PDF path is given, ask for it. Infer binding/ink/paper from the arguments; ask only if truly ambiguous.
2. Check deps (`python3 -c "import pypdf, PIL"`; install from `${CLAUDE_PLUGIN_ROOT}/requirements.txt` if missing).
3. Run `PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m kdp_toolkit preflight $ARGUMENTS`.
4. Summarise: errors first (page ranges + fix), then warnings, then notes. Do not edit the PDF. Remind the user the ruleset is a dated snapshot and KDP Print Previewer is the final check.
