"""Shared finding / report model."""
import json

ERROR, WARN, INFO = "ERROR", "WARN", "INFO"
_ORDER = {ERROR: 0, WARN: 1, INFO: 2}


def compact_pages(pages):
    """[1,2,3,7,9,10] -> '1-3, 7, 9-10'."""
    pages = sorted(set(pages))
    out, i = [], 0
    while i < len(pages):
        j = i
        while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
            j += 1
        out.append(str(pages[i]) if i == j else "%d-%d" % (pages[i], pages[j]))
        i = j + 1
    s = ", ".join(out)
    return s if len(s) <= 160 else s[:157] + "..."


class Finding(object):
    def __init__(self, severity, code, message, pages=None, fix=None):
        self.severity, self.code, self.message = severity, code, message
        self.pages = sorted(set(pages)) if pages else []
        self.fix = fix

    def as_dict(self):
        return {"severity": self.severity, "code": self.code, "message": self.message,
                "pages": self.pages, "fix": self.fix}


class Report(object):
    def __init__(self, title, subject, ruleset=None):
        self.title, self.subject, self.ruleset = title, subject, ruleset
        self.facts = []
        self.findings = []

    def fact(self, text):
        self.facts.append(text)

    def add(self, severity, code, message, pages=None, fix=None):
        self.findings.append(Finding(severity, code, message, pages, fix))

    def count(self, severity):
        return sum(1 for f in self.findings if f.severity == severity)

    @property
    def errors(self):
        return self.count(ERROR)

    def exit_code(self, strict=False):
        return 1 if self.errors or (strict and self.count(WARN)) else 0

    def to_text(self, verbose_fix=True):
        head = "%s: %s" % (self.title, self.subject)
        if self.ruleset:
            head += "   (ruleset %s)" % self.ruleset
        lines = [head, "=" * min(len(head), 100)]
        lines += self.facts
        if self.facts:
            lines.append("")
        for f in sorted(self.findings, key=lambda f: (_ORDER[f.severity], f.code)):
            pg = "  [pages %s]" % compact_pages(f.pages) if f.pages else ""
            lines.append("%-5s %s: %s%s" % (f.severity, f.code, f.message, pg))
            if f.fix and verbose_fix and f.severity != INFO:
                lines.append("        fix: " + f.fix)
        lines.append("")
        lines.append("Result: %d error(s), %d warning(s), %d note(s)  ->  %s" % (
            self.count(ERROR), self.count(WARN), self.count(INFO),
            "FAIL" if self.errors else ("PASS with warnings" if self.count(WARN) else "PASS")))
        return "\n".join(lines)

    def to_json(self):
        return json.dumps({"title": self.title, "subject": self.subject, "ruleset": self.ruleset,
                           "facts": self.facts, "findings": [f.as_dict() for f in self.findings],
                           "errors": self.count(ERROR), "warnings": self.count(WARN)}, indent=2)
