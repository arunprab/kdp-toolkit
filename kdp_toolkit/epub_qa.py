"""Kindle-oriented EPUB QA (fixed-layout aware).

Not a replacement for epubcheck or Kindle Previewer: it adds the Kindle/KDP-specific
pitfalls those don't tell you about (e.g. inline-SVG images that Kindle silently drops),
and can optionally run an epubcheck YOU already have (--epubcheck).
"""
import io
import os
import posixpath
import re
import shutil
import subprocess
import zipfile
from xml.etree import ElementTree as ET

from .common import ERROR, INFO, WARN, Report

NS = {"opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/",
      "x": "http://www.w3.org/1999/xhtml", "svg": "http://www.w3.org/2000/svg",
      "xl": "http://www.w3.org/1999/xlink", "ocf": "urn:oasis:names:tc:opendocument:xmlns:container"}
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
OK_IMG = {"image/jpeg", "image/png", "image/gif", "image/svg+xml"}
GENERIC_ALT = re.compile(r"^(image|illustration|picture|photo|graphic|figure|cover|page \d+)?[\s,.:;-]*$", re.I)
MAX_MB = 650


def local(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _px(style, prop):
    m = re.search(r"(?:^|;)\s*%s\s*:\s*([\d.]+)px" % prop, style or "")
    return float(m.group(1)) if m else None


class Book(object):
    """Parsed EPUB: zip + OPF facts, with helpers the checks share."""

    def __init__(self, path):
        self.path = path
        self.z = zipfile.ZipFile(path)
        self.names = set(self.z.namelist())
        self.opf_path = None
        self.opf = None
        self.manifest = {}      # id -> dict(href, type, props, path)
        self.spine = []
        self.meta = []          # (name/property, value)
        self.base = ""

    def read(self, name):
        return self.z.read(name)

    def load_opf(self, rep):
        try:
            c = ET.fromstring(self.read("META-INF/container.xml"))
            self.opf_path = c.find(".//ocf:rootfile", NS).get("full-path")
        except Exception:
            rep.add(ERROR, "NO_CONTAINER", "META-INF/container.xml is missing or invalid.")
            return False
        try:
            self.opf = ET.fromstring(self.read(self.opf_path))
        except Exception as exc:
            rep.add(ERROR, "OPF_INVALID", "Package document %s is missing or not well-formed XML: %s" % (self.opf_path, exc))
            return False
        self.base = posixpath.dirname(self.opf_path)
        for it in self.opf.findall("opf:manifest/opf:item", NS):
            href = it.get("href", "")
            self.manifest[it.get("id")] = {"href": href, "type": it.get("media-type"), "props": (it.get("properties") or "").split(),
                                           "path": posixpath.normpath(posixpath.join(self.base, href.split("#")[0]))}
        self.spine = [r.get("idref") for r in self.opf.findall("opf:spine/opf:itemref", NS)]
        for m in self.opf.findall("opf:metadata/opf:meta", NS):
            self.meta.append((m.get("property") or m.get("name"), (m.text or m.get("content") or "").strip()))
        return True

    def meta_value(self, key):
        return next((v for k, v in self.meta if k == key), None)

    def dc(self, tag):
        e = self.opf.find("opf:metadata/dc:" + tag, NS)
        return (e.text or "").strip() if e is not None else None

    def resolve(self, from_path, href):
        href = href.split("#")[0].split("?")[0]
        if not href:
            return from_path
        return posixpath.normpath(posixpath.join(posixpath.dirname(from_path), href))


def _image_size(data):
    try:
        from PIL import Image
        return Image.open(io.BytesIO(data)).size
    except Exception:
        return None


def check_epub(path, epubcheck=None):
    rep = Report("Kindle EPUB QA", os.path.basename(path))
    size_mb = os.path.getsize(path) / 1e6
    try:
        bk = Book(path)
    except zipfile.BadZipFile:
        rep.add(ERROR, "NOT_A_ZIP", "File is not a valid EPUB/ZIP archive.")
        return rep
    first = bk.z.namelist()[0]
    if first != "mimetype" or bk.z.getinfo("mimetype").compress_type != zipfile.ZIP_STORED or bk.read("mimetype") != b"application/epub+zip":
        rep.add(ERROR, "MIMETYPE", "The first ZIP entry must be an uncompressed 'mimetype' containing application/epub+zip.")
    if size_mb > MAX_MB:
        rep.add(ERROR, "FILE_TOO_LARGE", "File is %.0f MB; KDP's limit is %d MB." % (size_mb, MAX_MB))
    if not bk.load_opf(rep):
        return rep

    # ---- metadata -------------------------------------------------------------------
    for tag, code in (("title", "NO_TITLE"), ("creator", "NO_AUTHOR"), ("language", "NO_LANGUAGE"), ("identifier", "NO_IDENTIFIER")):
        if not bk.dc(tag):
            rep.add(ERROR if tag != "creator" else WARN, code, "dc:%s is missing in the package metadata." % tag)
    lang = bk.dc("language")
    if lang and not re.match(r"^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$", lang):
        rep.add(WARN, "BAD_LANGUAGE", "dc:language '%s' is not a valid BCP-47 code." % lang)
    if bk.opf.get("version", "").startswith("3") and not bk.meta_value("dcterms:modified"):
        rep.add(ERROR, "NO_MODIFIED", "EPUB 3 requires <meta property=\"dcterms:modified\">.")
    if not bk.dc("description"):
        rep.add(INFO, "NO_DESCRIPTION", "No dc:description (KDP asks for the description separately anyway).")

    fxl = bk.meta_value("rendition:layout") == "pre-paginated"
    rep.fact("EPUB %s, %s, %d spine pages, %.1f MB" % (bk.opf.get("version", "?"), "FIXED-LAYOUT" if fxl else "reflowable", len(bk.spine), size_mb))

    # ---- manifest integrity ---------------------------------------------------------
    for it in bk.manifest.values():
        if it["path"] not in bk.names and not it["href"].startswith(("http://", "https://")):
            rep.add(ERROR, "MANIFEST_MISSING", "Manifest item not in the archive: %s" % it["href"])
        if it["href"].startswith(("http://", "https://")):
            rep.add(ERROR, "EXTERNAL_RESOURCE", "Remote resource in manifest: %s (Kindle needs everything inside the book)." % it["href"])
    unknown = [s for s in bk.spine if s not in bk.manifest]
    if unknown:
        rep.add(ERROR, "SPINE_UNKNOWN", "Spine references unknown ids: %s" % ", ".join(unknown[:5]))
    in_manifest = {i["path"] for i in bk.manifest.values()}
    orphans = [n for n in bk.names if n.startswith(bk.base + "/" if bk.base else "") and not n.endswith("/") and n not in in_manifest
               and n != bk.opf_path and not n.startswith("META-INF/")]
    if orphans:
        rep.add(INFO, "ORPHAN_FILES", "%d file(s) in the archive are not listed in the manifest (e.g. %s)." % (len(orphans), orphans[0]))

    # ---- navigation -----------------------------------------------------------------
    nav = next((i for i in bk.manifest.values() if "nav" in i["props"]), None)
    toc_targets = []
    if nav is None:
        rep.add(ERROR, "NO_NAV", "No EPUB 3 navigation document (manifest item with properties=\"nav\").", fix="Add nav.xhtml with a toc <nav>.")
    else:
        try:
            nroot = ET.fromstring(bk.read(nav["path"]))
            tocnav = None
            for n_ in nroot.iter("{%s}nav" % NS["x"]):
                if any(v == "toc" for k, v in n_.attrib.items() if local(k) == "type"):
                    tocnav = n_
            links = [a.get("href") for a in (tocnav.iter("{%s}a" % NS["x"]) if tocnav is not None else [])]
            if not links:
                rep.add(ERROR, "EMPTY_TOC", "The navigation document has no table-of-contents links.")
            for h in links:
                tp = bk.resolve(nav["path"], h)
                toc_targets.append(tp)
                if tp not in bk.names:
                    rep.add(ERROR, "TOC_BROKEN_LINK", "TOC link points to a missing file: %s" % h)
            rep.fact("Table of contents: %d entries" % len(links))
        except Exception as exc:
            rep.add(ERROR, "NAV_INVALID", "Navigation document is not well-formed: %s" % exc)
    if not any(i["type"] == "application/x-dtbncx+xml" for i in bk.manifest.values()):
        rep.add(INFO, "NO_NCX", "No NCX file; KDP uses the EPUB 3 nav, but an NCX helps older Kindle software.")

    # ---- cover ----------------------------------------------------------------------
    cover = next((i for i in bk.manifest.values() if "cover-image" in i["props"]), None)
    if cover is None:
        cid = bk.meta_value("cover")
        cover = bk.manifest.get(cid) if cid else None
    if cover is None:
        rep.add(WARN, "NO_COVER", "No cover image declared (properties=\"cover-image\").")
    elif cover["path"] in bk.names:
        sz = _image_size(bk.read(cover["path"]))
        if sz and max(sz) < 1000:
            rep.add(WARN, "COVER_SMALL", "Cover is %dx%d px; KDP asks for at least 1000 px on the longest side (2560x1600 ideal)." % sz)
        elif sz and (max(sz) < 2500):
            rep.add(INFO, "COVER_BELOW_IDEAL", "Cover is %dx%d px (KDP ideal is 2560x1600)." % sz)

    # ---- pages ----------------------------------------------------------------------
    css_texts = {}
    for it in bk.manifest.values():
        if it["type"] == "text/css" and it["path"] in bk.names:
            css_texts[it["path"]] = bk.read(it["path"]).decode("utf-8", "replace")
    embedded_fonts = {}
    bad_font_fmt = []
    for cp, css in css_texts.items():
        for m in re.finditer(r"@font-face\s*{([^}]*)}", css, re.S):
            src = re.search(r"url\(\s*['\"]?([^)'\"]+)", m.group(1))
            if not src:
                continue
            fp = posixpath.normpath(posixpath.join(posixpath.dirname(cp), src.group(1)))
            if src.group(1).startswith(("http://", "https://")):
                rep.add(ERROR, "EXTERNAL_RESOURCE", "Remote font in CSS: %s" % src.group(1))
            elif fp not in bk.names:
                rep.add(ERROR, "FONT_MISSING", "@font-face file not in the archive: %s" % src.group(1))
            else:
                embedded_fonts[fp] = True
                if fp.lower().endswith((".woff", ".woff2")):
                    bad_font_fmt.append(fp)
        for u in re.findall(r"url\(\s*['\"]?(https?://[^)'\"]+)", css):
            rep.add(ERROR, "EXTERNAL_RESOURCE", "Remote resource in CSS: %s" % u)
    if bad_font_fmt:
        rep.add(WARN, "FONT_FORMAT", "WOFF/WOFF2 fonts (%s); Kindle is most reliable with TTF/OTF." % posixpath.basename(bad_font_fmt[0]))
    rep.fact("Embedded fonts: %d" % len(embedded_fonts))

    pages = [bk.manifest[s] for s in bk.spine if s in bk.manifest]
    svg_bad, svg_any, scripts, no_viewport, viewports = [], [], [], [], {}
    media = []
    no_alt, generic_alt, text_pages, image_only = [], [], 0, []
    low_res, upscaled, ext_imgs = [], [], []
    broken_links, broken_frags, bad_xml, no_lang, no_title = [], [], [], [], []
    img_refs = set()
    ids_by_doc, frag_links = {}, []
    all_text_chars = 0
    for idx, it in enumerate(pages, 1):
        p = it["path"]
        if p not in bk.names:
            continue
        try:
            root = ET.fromstring(bk.read(p))
        except ET.ParseError as exc:
            bad_xml.append((idx, str(exc)))
            continue
        if not it["type"] or "xhtml" not in it["type"]:
            continue
        if not root.get("lang") and not any(v for k, v in root.attrib.items() if local(k) == "lang"):
            no_lang.append(idx)
        title = root.find(".//x:title", NS)
        if title is None or not (title.text or "").strip():
            no_title.append(idx)
        vp = None
        for m in root.iter("{%s}meta" % NS["x"]):
            if m.get("name") == "viewport":
                vp = m.get("content")
        if fxl:
            if not vp:
                no_viewport.append(idx)
            else:
                viewports.setdefault(re.sub(r"\s+", "", vp), []).append(idx)
        vw = None
        if vp:
            m = re.search(r"width=(\d+)", vp)
            vw = float(m.group(1)) if m else None
        ids_by_doc[p] = {e.get("id") for e in root.iter() if e.get("id")}
        textlen, has_img = 0, 0
        for e in root.iter():
            t = local(e.tag)
            if t == "svg":
                svg_any.append(idx)
            elif t == "image" and e.tag.startswith("{%s}" % NS["svg"]):
                if e.get("href") is not None and e.get(XLINK_HREF) is None:
                    svg_bad.append(idx)
            elif t == "script":
                scripts.append(idx)
            elif t in ("video", "audio"):
                media.append(idx)
            elif t == "img":
                has_img += 1
                src = e.get("src") or ""
                if src.startswith(("http://", "https://")):
                    ext_imgs.append(idx)
                    continue
                ip = bk.resolve(p, src)
                img_refs.add(ip)
                if ip not in bk.names:
                    rep.add(ERROR, "IMG_MISSING", "Page %d references a missing image: %s" % (idx, src))
                    continue
                alt = e.get("alt")
                if alt is None:
                    no_alt.append(idx)
                elif GENERIC_ALT.match(alt.strip()) or alt.strip().lower().startswith("illustration"):
                    generic_alt.append(idx)
                sz = _image_size(bk.read(ip))
                dw = _px(e.get("style"), "width")
                if sz and dw and dw > 0:
                    ratio = sz[0] / dw
                    if ratio < 1.0:
                        upscaled.append(idx)
                    elif ratio < 1.5:
                        low_res.append(idx)
            elif t == "a" and e.get("href"):
                h = e.get("href")
                if h.startswith(("http://", "https://", "mailto:")):
                    continue
                tp = bk.resolve(p, h)
                if tp not in bk.names:
                    broken_links.append(idx)
                elif "#" in h:
                    frag_links.append((idx, tp, h.split("#", 1)[1]))
            elif t == "link" and (e.get("href") or "").startswith(("http://", "https://")):
                rep.add(ERROR, "EXTERNAL_RESOURCE", "Page %d links remote stylesheet %s" % (idx, e.get("href")))
            if e.text and t not in ("style", "script", "title"):
                textlen += len(e.text.strip())
            if e.tail:
                textlen += len(e.tail.strip())
        all_text_chars += textlen
        if textlen > 20:
            text_pages += 1
        elif has_img and idx > 1:
            image_only.append(idx)

    for idx, msg in bad_xml:
        rep.add(ERROR, "XHTML_INVALID", "Page %d is not well-formed XML: %s" % (idx, msg), [idx])
    if svg_bad:
        rep.add(ERROR, "KINDLE_SVG_IMAGE_HREF", "Inline SVG <image> uses plain href (no xlink:href): Kindle's converter drops these images, "
                "so they vanish in Kindle Previewer.", svg_bad, "Use HTML <img src=...> (best for Kindle) or at least xlink:href.")
    elif svg_any:
        rep.add(WARN, "INLINE_SVG", "Inline <svg> used on %d page(s); Kindle's support for inline SVG is limited, especially text/fonts in SVG." % len(set(svg_any)),
                svg_any, "Prefer positioned HTML (<div>/<img>) for fixed layout.")
    if scripts:
        rep.add(WARN, "SCRIPTS", "<script> elements found; Kindle ignores scripts.", scripts)
    if media:
        rep.add(WARN, "MEDIA", "Audio/video elements found; not supported in standard Kindle books.", media)
    if ext_imgs:
        rep.add(ERROR, "EXTERNAL_RESOURCE", "Images loaded from remote URLs; embed them in the book.", ext_imgs)
    if no_lang:
        rep.add(WARN, "NO_PAGE_LANG", "Pages without a lang attribute.", no_lang)
    if no_title:
        rep.add(WARN, "NO_PAGE_TITLE", "Pages with an empty <title>.", no_title)
    for pth, ids in ids_by_doc.items():
        pass
    for idx, tp, frag in frag_links:
        if frag and frag not in ids_by_doc.get(tp, {frag}):
            broken_frags.append(idx)
    if broken_links:
        rep.add(ERROR, "BROKEN_LINK", "Internal links to missing files.", broken_links)
    if broken_frags:
        rep.add(WARN, "BROKEN_FRAGMENT", "Links to ids that do not exist.", broken_frags)

    # ---- fixed-layout specifics -----------------------------------------------------
    if fxl:
        if no_viewport:
            rep.add(ERROR, "NO_VIEWPORT", "Fixed-layout pages need <meta name=\"viewport\" content=\"width=W, height=H\">.", no_viewport)
        if len(viewports) > 1:
            rep.add(WARN, "VIEWPORT_MIXED", "Pages declare different viewports (%s); use one size." % ", ".join(sorted(viewports)))
        elif viewports:
            rep.fact("Viewport: %s" % next(iter(viewports)))
        if not any(k == "original-resolution" for k, _ in bk.meta):
            rep.add(INFO, "NO_ORIGINAL_RESOLUTION", "No <meta name=\"original-resolution\"> (Amazon uses it for fixed-layout sizing).")
        if not embedded_fonts and text_pages:
            rep.add(WARN, "FONTS_NOT_EMBEDDED", "Fixed-layout text but no embedded fonts: devices will substitute fonts and lines may wrap/overflow.",
                    fix="Embed TTF/OTF fonts you are licensed to embed via @font-face.")
        if image_only:
            rep.add(INFO, "IMAGE_ONLY_PAGES", "%d page(s) are a single image with no text (not selectable/searchable; weaker accessibility)." % len(image_only), image_only)
    if upscaled:
        rep.add(WARN, "IMAGE_UPSCALED", "Image(s) have fewer pixels than their display box (blurry on screen).", upscaled)
    if low_res:
        rep.add(INFO, "IMAGE_LOW_DENSITY", "Image(s) are less than 1.5x their display size; may look soft on high-density Kindle screens.", low_res)

    # ---- image files ----------------------------------------------------------------
    nimg = 0
    for it in bk.manifest.values():
        if it["type"] and it["type"].startswith("image/"):
            nimg += 1
            if it["type"] not in OK_IMG:
                rep.add(ERROR, "IMAGE_FORMAT", "Unsupported image type %s (%s); use JPEG or PNG." % (it["type"], it["href"]))
            elif it["type"] == "image/svg+xml":
                rep.add(INFO, "SVG_FILE", "Standalone SVG image %s; KDP converts these but support varies." % it["href"])
            if it["path"] in bk.names and bk.z.getinfo(it["path"]).file_size > 10 * 1e6:
                rep.add(WARN, "IMAGE_HUGE", "Image %s is %.1f MB; consider compressing." % (it["href"], bk.z.getinfo(it["path"]).file_size / 1e6))
    unused_imgs = [i["href"] for i in bk.manifest.values() if i["type"] and i["type"].startswith("image/")
                   and i["path"] not in img_refs and "cover-image" not in i["props"]]
    if unused_imgs and fxl:
        rep.add(INFO, "UNUSED_IMAGES", "%d image file(s) are not referenced by any page (e.g. %s)." % (len(unused_imgs), unused_imgs[0]))
    rep.fact("Images: %d files" % nimg)

    # ---- accessibility ---------------------------------------------------------------
    if no_alt:
        rep.add(WARN, "ALT_MISSING", "%d <img> element(s) have no alt attribute." % len(no_alt), no_alt,
                "Add alt text (use `kdp-toolkit alt-export` / `alt-apply` to have Claude write it); use alt=\"\" for purely decorative images.")
    if generic_alt:
        rep.add(INFO, "ALT_GENERIC", "%d image(s) have empty/generic alt text (e.g. 'Illustration, ...'); real descriptions help readers using screen readers." % len(generic_alt), generic_alt)
    if not any(k and k.startswith("schema:accessMode") for k, _ in bk.meta):
        rep.add(INFO, "NO_A11Y_META", "No schema.org accessibility metadata (accessMode, accessibilityFeature, ...).")
    if text_pages == 0 and fxl:
        rep.add(WARN, "NO_TEXT", "No readable text found in any page (image-only book).")

    if epubcheck:
        _run_epubcheck(path, epubcheck, rep)
    return rep


def _run_epubcheck(path, tool, rep):
    cmd = ["java", "-jar", tool, path] if tool.lower().endswith(".jar") else [tool, path]
    if not (shutil.which(cmd[0]) or os.path.exists(cmd[0])):
        rep.add(WARN, "EPUBCHECK_NOT_FOUND", "Could not run %s." % cmd[0])
        return
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=300)
    except Exception as exc:
        rep.add(WARN, "EPUBCHECK_FAILED", "epubcheck did not run: %s" % exc)
        return
    out = (r.stdout + r.stderr).decode("utf-8", "replace")
    errs = [l for l in out.splitlines() if l.startswith("ERROR") or l.startswith("FATAL")]
    warns = [l for l in out.splitlines() if l.startswith("WARNING")]
    for l in errs[:15]:
        rep.add(ERROR, "EPUBCHECK", l[:220])
    for l in warns[:10]:
        rep.add(WARN, "EPUBCHECK", l[:220])
    if not errs and not warns:
        rep.add(INFO, "EPUBCHECK_OK", "epubcheck reported no errors or warnings.")
