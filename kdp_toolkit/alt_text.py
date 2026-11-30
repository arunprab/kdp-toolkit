"""Alt-text workflow for EPUB images: export -> (Claude/human writes descriptions) -> apply.

`export` extracts every image that lacks real alt text into a folder next to a JSON worklist
that carries page context; `apply` writes the finished descriptions back into a NEW EPUB,
editing only the <img alt="..."> attributes (everything else is copied byte-for-byte).
"""
import html
import json
import os
import re
import zipfile
from xml.etree import ElementTree as ET

from .epub_qa import GENERIC_ALT, NS, Book, local
from .common import Report

IMG_TAG = re.compile(r"<img\b[^>]*?/?>", re.I | re.S)


def _page_text(root):
    parts = []
    for e in root.iter():
        if local(e.tag) in ("style", "script", "title"):
            continue
        if e.text and e.text.strip():
            parts.append(e.text.strip())
        if e.tail and e.tail.strip():
            parts.append(e.tail.strip())
    return " ".join(parts)


def export(epub_path, out_json, images_dir, include_all=False):
    bk = Book(epub_path)
    rep = Report("alt", "x")
    if not bk.load_opf(rep):
        raise SystemExit("cannot read EPUB package")
    os.makedirs(images_dir, exist_ok=True)
    items, seen = [], {}
    for idx, sid in enumerate(bk.spine, 1):
        it = bk.manifest.get(sid)
        if not it or it["path"] not in bk.names or "xhtml" not in (it["type"] or ""):
            continue
        raw = bk.read(it["path"]).decode("utf-8")
        try:
            root = ET.fromstring(raw.encode("utf-8"))
        except ET.ParseError:
            continue
        title = root.find(".//x:title", NS)
        text = _page_text(root)[:400]
        for n, tag in enumerate(IMG_TAG.findall(raw)):
            m_src = re.search(r'\bsrc="([^"]*)"', tag)
            m_alt = re.search(r'\balt="([^"]*)"', tag)
            if not m_src or m_src.group(1).startswith(("http://", "https://")):
                continue
            alt = html.unescape(m_alt.group(1)) if m_alt else None
            needs = alt is None or bool(GENERIC_ALT.match(alt.strip())) or alt.strip().lower().startswith("illustration")
            if not needs and not include_all:
                continue
            ip = bk.resolve(it["path"], m_src.group(1))
            if ip not in bk.names:
                continue
            if ip not in seen:
                dest = os.path.join(images_dir, os.path.basename(ip))
                with open(dest, "wb") as fh:
                    fh.write(bk.read(ip))
                seen[ip] = dest
            items.append({"id": "p%03d-i%d" % (idx, n), "page": it["path"], "page_number": idx, "img_index": n,
                          "image_file": os.path.abspath(seen[ip]), "current_alt": alt,
                          "page_title": (title.text or "").strip() if title is not None else "",
                          "page_text": text, "alt": "", "decorative": False})
    doc = {"epub": os.path.abspath(epub_path),
           "instructions": ("For each item: open image_file, look at it, and write a concise alt text (<=125 chars) describing what a reader "
                            "who cannot see it needs to know, using page_title/page_text for context. Do not start with 'Image of'. "
                            "For purely decorative images set decorative=true instead. Leave alt empty to skip an item."),
           "items": items}
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2, ensure_ascii=False)
    return len(items)


def _set_alt(tag, alt):
    esc = html.escape(alt, quote=True)
    if re.search(r'\balt="[^"]*"', tag):
        return re.sub(r'\balt="[^"]*"', lambda m: 'alt="%s"' % esc, tag, count=1)
    return re.sub(r"\s*/?>$", lambda m: ' alt="%s"%s' % (esc, "/>" if m.group(0).strip().startswith("/") else ">"), tag, count=1)


def apply(epub_path, json_path, out_path):
    with open(json_path, encoding="utf-8") as fh:
        doc = json.load(fh)
    todo = {}
    for it in doc["items"]:
        alt = "" if it.get("decorative") else (it.get("alt") or "").strip()
        if it.get("decorative") or alt:
            todo.setdefault(it["page"], {})[it["img_index"]] = alt
    if os.path.abspath(out_path) == os.path.abspath(epub_path):
        raise SystemExit("refusing to overwrite the input EPUB; choose a different output path")
    applied = 0
    zin = zipfile.ZipFile(epub_path)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename in todo:
                text = data.decode("utf-8")
                state = {"n": -1}

                def repl(m, wanted=todo[info.filename], st=state):
                    st["n"] += 1
                    nonlocal applied
                    if st["n"] in wanted:
                        applied += 1
                        return _set_alt(m.group(0), wanted[st["n"]])
                    return m.group(0)
                data = IMG_TAG.sub(repl, text).encode("utf-8")
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            zout.writestr(zi, data)
    return applied
