"""KDP print-PDF preflight.

Checks an interior PDF against KDP's published print rules (see rules.py): trim size / bleed,
page count, fonts embedded, image resolution, transparency, minimum font size, margins and
gutter, plus things KDP says to remove (annotations, bookmarks, encryption).

Text margins need `pdftotext` (poppler) for exact word boxes; without it that one check is
skipped and reported as such. Everything else uses only pypdf.
"""
import math
import os
import re
import shutil
import subprocess

from pypdf import PdfReader
from pypdf.generic import ContentStream

from . import rules
from .common import ERROR, INFO, WARN, Report

TOL = 0.011   # inch tolerance for size matching / margin rounding


def _ob(x):
    return x.get_object() if hasattr(x, "get_object") else x


def _mul(m, n):
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F)


def _font_embedded(fd):
    fd = _ob(fd)
    sub = str(fd.get("/Subtype"))
    if sub == "/Type3":
        return True
    if sub == "/Type0":
        try:
            return _font_embedded(_ob(fd["/DescendantFonts"])[0])
        except Exception:
            return False
    desc = fd.get("/FontDescriptor")
    if desc is None:
        return False
    desc = _ob(desc)
    return any(k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3"))


def _is_color_space(cs):
    cs = _ob(cs)
    if cs is None:
        return False
    name = str(cs) if not isinstance(cs, list) else str(_ob(cs[0]))
    if name in ("/DeviceRGB", "/DeviceCMYK", "/CalRGB", "/Lab"):
        return True
    if name == "/ICCBased":
        try:
            return int(_ob(_ob(cs[1])["/N"])) >= 3
        except Exception:
            return False
    if name == "/Indexed":
        try:
            return _is_color_space(cs[1])
        except Exception:
            return False
    return False


def _font_metrics(fd):
    """(first_char, widths|None, default_width, is_cid) used to estimate string width."""
    fd = _ob(fd)
    if str(fd.get("/Subtype")) == "/Type0":
        return (0, None, 500.0, True)
    first = int(fd.get("/FirstChar", 0))
    widths = [float(_ob(w)) for w in _ob(fd["/Widths"])] if "/Widths" in fd else None
    dw = 500.0
    desc = fd.get("/FontDescriptor")
    if desc is not None and "/MissingWidth" in _ob(desc):
        dw = float(_ob(desc)["/MissingWidth"])
    return (first, widths, dw, False)


def _text_width(metrics, raw, fs):
    first, widths, dw, cid = metrics
    if cid:
        return (len(raw) / 2.0) * 0.5 * fs
    tot = 0.0
    for b in raw:
        tot += widths[b - first] if widths and first <= b < first + len(widths) else dw
    return tot / 1000.0 * fs


def _raw(s):
    ob = getattr(s, "original_bytes", None)
    return bytes(ob) if ob is not None else str(s).encode("latin1", "replace")


def _walk(cs, res, ctm0, info, reader, depth=0):
    res = _ob(res) or {}
    fontmap, metrics = {}, {}
    for k, v in (_ob(res.get("/Font")) or {}).items():
        fd = _ob(v)
        base = str(fd.get("/BaseFont", k)).lstrip("/")
        info["fonts"][base] = (_font_embedded(fd), bool(re.match(r"^[A-Z]{6}\+", base)))
        fontmap[str(k)] = base
        metrics[str(k)] = _font_metrics(fd)
    xobjs = _ob(res.get("/XObject")) or {}
    gstates = _ob(res.get("/ExtGState")) or {}
    ctm, stack = ctm0, []
    fsize, curfont = 0.0, None
    tm = tlm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    lead = 0.0

    def show(strings):
        nonlocal tm
        raws = [_raw(x) for x in strings if not isinstance(x, (int, float)) and not hasattr(x, "as_numeric") and type(x).__name__ != "NumberObject" and type(x).__name__ != "FloatObject"]
        if not any(r.strip() for r in raws):
            # still advance nothing; whitespace-only
            return
        info["text"] = True
        if curfont:
            info["fonts_used"].add(fontmap.get(curfont))
        m = _mul(tm, ctm)
        eff = fsize * abs(m[3])
        if eff > 0:
            info["min_font"] = eff if info["min_font"] is None else min(info["min_font"], eff)
        mt = metrics.get(curfont, (0, None, 500.0, False))
        adv = 0.0
        for x in strings:
            if isinstance(x, (int, float)) or type(x).__name__ in ("NumberObject", "FloatObject"):
                adv -= float(x) / 1000.0 * fsize
            else:
                adv += _text_width(mt, _raw(x), fsize)
        # bounding box in user space (bottom-left origin): baseline-0.22em .. baseline+0.78em
        pts = [(tm[0] * x + tm[2] * y + tm[4], tm[1] * x + tm[3] * y + tm[5]) for x, y in
               ((0, -0.22 * fsize), (adv, -0.22 * fsize), (0, 0.78 * fsize), (adv, 0.78 * fsize))]
        pts = [(ctm[0] * x + ctm[2] * y + ctm[4], ctm[1] * x + ctm[3] * y + ctm[5]) for x, y in pts]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        info["text_boxes"].append((min(xs), min(ys), max(xs), max(ys)))
        tm = _mul((1, 0, 0, 1, adv, 0), tm)

    for ops, op in cs.operations:
        op = op.decode() if isinstance(op, bytes) else op
        if op == "q":
            stack.append(ctm)
        elif op == "Q":
            if stack:
                ctm = stack.pop()
        elif op == "cm":
            ctm = _mul(tuple(float(v) for v in ops), ctm)
        elif op in ("rg", "RG"):
            r, g, b = (float(v) for v in ops)
            if abs(r - g) > 0.02 or abs(g - b) > 0.02:
                info["color"] = True
        elif op in ("k", "K"):
            c, m, y, _k = (float(v) for v in ops)
            if max(c, m, y) > 0.02:
                info["color"] = True
        elif op == "BT":
            tm = tlm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        elif op == "Tf":
            curfont, fsize = str(ops[0]), abs(float(ops[1]))
        elif op == "TL":
            lead = float(ops[0])
        elif op == "Tm":
            tm = tlm = tuple(float(v) for v in ops)
        elif op in ("Td", "TD"):
            if op == "TD":
                lead = -float(ops[1])
            tlm = _mul((1, 0, 0, 1, float(ops[0]), float(ops[1])), tlm); tm = tlm
        elif op == "T*":
            tlm = _mul((1, 0, 0, 1, 0, -lead), tlm); tm = tlm
        elif op == "Tj":
            show([ops[0]])
        elif op == "TJ":
            show(list(ops[0]))
        elif op in ("'", '"'):
            tlm = _mul((1, 0, 0, 1, 0, -lead), tlm); tm = tlm
            show([ops[-1]])
        elif op in ("f", "F", "f*", "B", "B*", "b", "b*", "S", "s"):
            info["paint"] = True
        elif op == "gs":
            g = _ob(gstates.get(str(ops[0])))
            if g is not None:
                for key in ("/ca", "/CA"):
                    if key in g and float(g[key]) < 1:
                        info["transparency"] = True
                if "/SMask" in g and str(g["/SMask"]) != "/None":
                    info["transparency"] = True
                if "/BM" in g and str(_ob(g["/BM"])) not in ("/Normal", "/Compatible"):
                    info["transparency"] = True
        elif op == "Do":
            xo = xobjs.get(str(ops[0]))
            if xo is None:
                continue
            xo = _ob(xo)
            sub = str(xo.get("/Subtype"))
            if sub == "/Image":
                pts = [(ctm[0] * x + ctm[2] * y + ctm[4], ctm[1] * x + ctm[3] * y + ctm[5]) for x, y in ((0, 0), (1, 0), (0, 1), (1, 1))]
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                is_color = _is_color_space(xo.get("/ColorSpace"))
                if "/SMask" in xo or "/Mask" in xo:
                    info["transparency"] = True
                info["paint"] = True
                if is_color:
                    info["color"] = True
                info["images"].append({"bbox": (min(xs), min(ys), max(xs), max(ys)), "w_px": int(xo.get("/Width", 0)),
                                       "h_px": int(xo.get("/Height", 0)), "w_pt": math.hypot(ctm[0], ctm[1]),
                                       "h_pt": math.hypot(ctm[2], ctm[3])})
            elif sub == "/Form" and depth < 3:
                m = tuple(float(v) for v in xo["/Matrix"]) if "/Matrix" in xo else (1, 0, 0, 1, 0, 0)
                try:
                    _walk(ContentStream(xo, reader), xo.get("/Resources", res), _mul(m, ctm), info, reader, depth + 1)
                except Exception:
                    pass


def _scan(reader, page):
    info = {"fonts": {}, "fonts_used": set(), "images": [], "color": False, "text": False, "paint": False,
            "min_font": None, "transparency": False, "text_boxes": []}
    c = page.get_contents()
    if c is not None:
        _walk(ContentStream(c, reader), page.get("/Resources"), (1, 0, 0, 1, 0, 0), info, reader)
    return info


_WORD_RE = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">|<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">')


def _bbox_run(exe, pdf_path, first=None, last=None):
    cmd = [exe, "-bbox"] + (["-f", str(first), "-l", str(last)] if first else []) + [str(pdf_path), "-"]
    out = subprocess.run(cmd, capture_output=True, check=True, timeout=600).stdout.decode("utf-8", "replace")
    res, pno = {}, (first or 1) - 1
    for m in _WORD_RE.finditer(out):
        if m.group(1):
            pno += 1
            res[pno] = [1e9, 1e9, -1e9, -1e9]
        else:
            b = res[pno]
            b[0], b[1] = min(b[0], float(m.group(3))), min(b[1], float(m.group(4)))
            b[2], b[3] = max(b[2], float(m.group(5))), max(b[3], float(m.group(6)))
    return {k: tuple(v) for k, v in res.items() if v[2] > -1e8}


def _word_boxes(pdf_path, n):
    """({page_no: (minx, miny, maxx, maxy)} in points from pdftotext -bbox, pages that failed).
    pdftotext can crash on odd PDFs, so retry in chunks and then page by page."""
    exe = shutil.which("pdftotext")
    if not exe:
        return {}, list(range(1, n + 1))
    res = {}
    try:
        res = _bbox_run(exe, pdf_path)
    except Exception:
        for lo in range(1, n + 1, 25):
            hi = min(n, lo + 24)
            try:
                res.update(_bbox_run(exe, pdf_path, lo, hi))
            except Exception:
                for pg in range(lo, hi + 1):
                    try:
                        res.update(_bbox_run(exe, pdf_path, pg, pg))
                    except Exception:
                        pass
    return res, [pg for pg in range(1, n + 1) if pg not in res]


def _match(size, trims):
    for w, h in trims:
        if abs(size[0] - w) < TOL and abs(size[1] - h) < TOL:
            return (w, h), False
        if abs(size[0] - (w + rules.BLEED_W)) < TOL and abs(size[1] - (h + rules.BLEED_H)) < TOL:
            return (w, h), True
    return None, None


def preflight(pdf_path, binding="paperback", ink="bw", paper="white", trim=None, bleed=None):
    pdf_path = str(pdf_path)
    rep = Report("KDP print preflight", os.path.basename(pdf_path), rules.RULESET)
    reader = PdfReader(pdf_path)
    if reader.is_encrypted:
        try:
            ok = reader.decrypt("")
        except Exception:
            ok = 0
        rep.add(ERROR, "ENCRYPTED", "The PDF is encrypted / password protected; KDP requires an unlocked file.",
                fix="Re-export the PDF without security settings.")
        if not ok:
            return rep
    n = len(reader.pages)
    size_mb = os.path.getsize(pdf_path) / 1e6
    if size_mb > rules.MAX_FILE_MB:
        rep.add(ERROR, "FILE_TOO_LARGE", "File is %.0f MB; KDP's conversion limit is %d MB." % (size_mb, rules.MAX_FILE_MB))

    # ---- page size / trim / bleed ------------------------------------------------
    sizes = {}
    for i, p in enumerate(reader.pages):
        w, h = float(p.mediabox.width) / 72.0, float(p.mediabox.height) / 72.0
        sizes.setdefault((round(w, 3), round(h, 3)), []).append(i + 1)
    main_size = max(sizes, key=lambda k: len(sizes[k]))
    if len(sizes) > 1:
        odd = [pg for k, v in sizes.items() if k != main_size for pg in v]
        rep.add(ERROR, "PAGE_SIZE_MIXED", "Pages have different sizes (%s); KDP needs one size throughout. Most pages are %.3f x %.3f in." % (
            ", ".join("%.3fx%.3f" % k for k in sizes), main_size[0], main_size[1]), odd, "Make every page the same trim (+ bleed) size.")
    trims = list(rules.HARDCOVER_TRIMS if binding == "hardcover" else rules.PAPERBACK_COMMON)
    if trim:
        trims = [trim] + trims
    found, has_bleed = _match(main_size, trims)
    if bleed is not None and found is None and trim:
        found, has_bleed = trim, bleed
    if found is None:
        if binding == "paperback" and rules.PAPERBACK_CUSTOM[0][0] - TOL <= main_size[0] <= rules.PAPERBACK_CUSTOM[1][0] + TOL \
                and rules.PAPERBACK_CUSTOM[0][1] - TOL <= main_size[1] <= rules.PAPERBACK_CUSTOM[1][1] + TOL:
            found, has_bleed = main_size, False
            rep.add(INFO, "TRIM_CUSTOM", "Page size %.3f x %.3f in is not a common trim but is inside KDP's custom paperback range; "
                    "(if this includes bleed, pass --trim WxH --bleed)." % main_size)
        else:
            found, has_bleed = main_size, False
            rep.add(ERROR, "TRIM_UNSUPPORTED", "Page size %.3f x %.3f in matches no KDP %s trim size%s." % (
                main_size[0], main_size[1], binding, " (with or without 0.125in bleed)"),
                    fix="Use one of: " + ", ".join("%gx%g" % t for t in trims[:12]))
    elif bleed is not None and bleed != has_bleed:
        rep.add(WARN, "BLEED_MISMATCH", "You said bleed=%s but the page size looks like %s bleed." % (bleed, "with" if has_bleed else "without"))
    rep.fact("Detected: %d pages, %.3f x %.3f in page (trim %gx%g, %s bleed), %s %s, %s paper, %.1f MB" % (
        n, main_size[0], main_size[1], found[0], found[1], "with" if has_bleed else "no", binding,
        {"bw": "black & white", "standard": "standard colour", "premium": "premium colour"}[ink], paper, size_mb))

    # ---- page count ---------------------------------------------------------------
    key = (binding, ink, paper)
    if key not in rules.PAGE_LIMITS:
        rep.add(ERROR, "OPTION_UNAVAILABLE", "%s with %s ink on %s paper is not a KDP option (per the bundled ruleset)." % (binding, ink, paper))
        lim = (24, 828)
    else:
        lim = rules.PAGE_LIMITS[key]
    if n < lim[0]:
        rep.add(ERROR, "PAGES_TOO_FEW", "%d pages; minimum for this configuration is %d." % (n, lim[0]), fix="Add pages (e.g. notes pages).")
    if n > lim[1]:
        rep.add(ERROR, "PAGES_TOO_MANY", "%d pages; maximum for this configuration is %d." % (n, lim[1]), fix="Reduce page count or change trim/paper/ink.")
    if n % 2:
        rep.add(INFO, "PAGES_ODD", "Odd page count (%d): KDP rounds up to an even number by adding a blank page." % n)
    gutter = rules.inside_margin_for(n)
    out_min = rules.OUTSIDE_MARGIN[bool(has_bleed)]
    rep.fact("Required margins for %d pages: inside %.3f in, top/bottom/outside %.3f in (from the PDF page edge)" % (n, gutter, out_min))

    # ---- per-page scan ------------------------------------------------------------
    scans = [_scan(reader, p) for p in reader.pages]
    fonts = {}
    used_names = set()
    for i, s in enumerate(scans):
        used_names |= {u for u in s["fonts_used"] if u}
        for name, (emb, sub) in s["fonts"].items():
            fonts.setdefault(name, [emb, sub, []])[2].append(i + 1)
    bad_used = {k: v for k, v in fonts.items() if not v[0] and k in used_names}
    bad_unused = {k: v for k, v in fonts.items() if not v[0] and k not in used_names}
    if bad_used:
        pages = [pg for k, v in bad_used.items() for i, s in enumerate(scans) for pg in [i + 1] if k in s["fonts_used"] and s["fonts"].get(k)]
        rep.add(ERROR, "FONT_NOT_EMBEDDED", "Fonts used for text but not embedded: %s." % ", ".join(sorted(bad_used)), pages,
                "Embed all fonts (use TrueType/OpenType fonts instead of the PDF base-14 fonts, or export with 'embed fonts').")
    if bad_unused:
        rep.add(WARN, "FONT_DECLARED_UNUSED", "Non-embedded font(s) declared but never used to draw text: %s (typical ReportLab default 'Helvetica'). "
                "Most validators ignore these, but some flag them; removing the declaration is safest." % ", ".join(sorted(bad_unused)),
                sorted({pg for v in bad_unused.values() for pg in v[2]}), "Strip unused font resources (e.g. re-save through a PDF tool that drops unused fonts).")
    subsets = [k for k, v in fonts.items() if v[0] and v[1]]
    if subsets:
        rep.add(INFO, "FONT_SUBSET", "%d font(s) are embedded as subsets; KDP recommends full embedding but accepts subsets." % len(subsets))
    rep.fact("Fonts: %d (%d embedded, %d used-but-not-embedded)" % (len(fonts), sum(1 for v in fonts.values() if v[0]), len(bad_used)))

    tiny = [i + 1 for i, s in enumerate(scans) if s["min_font"] is not None and s["min_font"] < rules.MIN_FONT_PT - 0.05]
    if tiny:
        low = min(s["min_font"] for s in scans if s["min_font"] is not None)
        rep.add(WARN, "FONT_TOO_SMALL", "Text smaller than %g pt (smallest ~%.1f pt); KDP asks for at least 7 pt." % (rules.MIN_FONT_PT, low), tiny,
                "Increase the font size.")

    lowres, allppi = [], []
    for i, s in enumerate(scans):
        for im in s["images"]:
            if im["w_pt"] > 1 and im["w_px"]:
                ppi = im["w_px"] / (im["w_pt"] / 72.0)
                allppi.append(ppi)
                if ppi < rules.MIN_IMAGE_PPI - 1:
                    lowres.append((i + 1, ppi))
    nimg = sum(len(s["images"]) for s in scans)
    rep.fact("Images: %d placed%s" % (nimg, (", lowest effective resolution %.0f ppi" % min(allppi)) if allppi else ""))
    if lowres:
        worst = min(p for _, p in lowres)
        rep.add(WARN, "IMAGE_LOW_RES", "%d image(s) below %d ppi at placed size (lowest %.0f ppi); they may print soft." % (len(lowres), rules.MIN_IMAGE_PPI, worst),
                [p for p, _ in lowres], "Use higher-resolution images or place them smaller.")

    tr = [i + 1 for i, s in enumerate(scans) if s["transparency"]]
    if tr:
        rep.add(WARN, "TRANSPARENCY", "Transparency (alpha, soft masks or blend modes) found; KDP says to flatten it to avoid missing or distorted content.", tr,
                "Export/print to PDF with transparency flattened (e.g. PDF/X-1a).")

    # ---- structure KDP wants removed ----------------------------------------------
    annots = []
    for i, p in enumerate(reader.pages):
        a = p.get("/Annots")
        if a is not None and len(_ob(a)):
            annots.append(i + 1)
    if annots:
        rep.add(WARN, "ANNOTATIONS", "Annotations / links / comments present; KDP asks for files without them.", annots, "Flatten or remove annotations.")
    try:
        if reader.outline:
            rep.add(WARN, "BOOKMARKS", "PDF bookmarks present; KDP asks for files without bookmarks.", fix="Export without bookmarks/outline.")
    except Exception:
        pass
    try:
        root = reader.trailer["/Root"]
        if "/AcroForm" in root:
            rep.add(WARN, "FORM_FIELDS", "Interactive form fields present; flatten them before upload.")
    except Exception:
        pass
    md = reader.metadata or {}
    if any(md.get(k) for k in ("/Title", "/Author", "/Subject", "/Keywords")):
        rep.add(INFO, "METADATA", "Document metadata (title/author/...) is set; KDP lists 'metadata' among things to avoid, but this normally does not block upload.")

    # ---- colour vs ink ------------------------------------------------------------
    colour_pages = [i + 1 for i, s in enumerate(scans) if s["color"]]
    if ink == "bw" and colour_pages:
        rep.add(WARN, "COLOUR_IN_BW", "Colour content found but the interior is set to black & white ink; KDP prints it in greyscale.", colour_pages,
                "Convert to greyscale yourself so you control the result, or choose a colour ink option.")
    if ink != "bw" and not colour_pages:
        rep.add(INFO, "NO_COLOUR", "No colour content found; black & white ink is cheaper to print.")
    blank = [i + 1 for i, s in enumerate(scans) if not (s["text"] or s["paint"])]
    if blank:
        rep.add(INFO, "BLANK_PAGES", "%d page(s) have no visible content (intentional blanks are fine)." % len(blank), blank)

    # ---- margins ------------------------------------------------------------------
    words, failed = _word_boxes(pdf_path, n)
    est_pages = set(failed)
    if est_pages and len(est_pages) == n:
        rep.add(INFO, "TEXT_MARGINS_ESTIMATED", "Text margins were estimated from font widths (pdftotext unavailable or failed); estimates are approximate, "
                "so only clear violations (> 0.04 in) are reported, and as warnings.")
    elif est_pages:
        rep.add(INFO, "TEXT_MARGINS_PARTLY_ESTIMATED", "pdftotext failed on %d page(s); their text margins were estimated from font widths (approximate)." % len(est_pages),
                sorted(est_pages))
    viol = {"inside": [], "outside": [], "top": [], "bottom": []}
    worst = {"inside": 9.0, "outside": 9.0, "top": 9.0, "bottom": 9.0}
    img_viol = []
    est_hit = {}
    for i in range(n):
        pno = i + 1
        W, H = float(reader.pages[i].mediabox.width), float(reader.pages[i].mediabox.height)
        boxes = []
        if pno in words:
            w = words[pno]
            boxes.append(("text", w[0], w[1], w[2], w[3]))
        elif scans[i]["text_boxes"]:
            tb = scans[i]["text_boxes"]
            boxes.append(("text", min(b[0] for b in tb), H - max(b[3] for b in tb), max(b[2] for b in tb), H - min(b[1] for b in tb)))
        if not has_bleed:
            for im in scans[i]["images"]:
                x0, y0, x1, y1 = im["bbox"]
                boxes.append(("image", x0, H - y1, x1, H - y0))
        recto = pno % 2 == 1          # page 1 is a right-hand page; its inside edge is the LEFT edge
        for kind, x0, y0, x1, y1 in boxes:
            left, right, top, bottom = x0 / 72.0, (W - x1) / 72.0, y0 / 72.0, (H - y1) / 72.0
            inside, outside = (left, right) if recto else (right, left)
            for side, val, need in (("inside", inside, gutter), ("outside", outside, out_min), ("top", top, out_min), ("bottom", bottom, out_min)):
                est = kind == "text" and pno in est_pages
                if val < need - (0.04 if est else 0.005):
                    if kind == "text":
                        viol[side].append(pno); worst[side] = min(worst[side], val)
                        if est:
                            est_hit[side] = True
                    else:
                        img_viol.append(pno)
    for side in ("inside", "outside", "top", "bottom"):
        if viol[side]:
            need = gutter if side == "inside" else out_min
            sev = ERROR if (side == "inside" and not est_hit.get(side)) else WARN
            rep.add(sev, "MARGIN_" + side.upper(),
                    "Text closer than the required %s margin of %.3f in (closest: %.3f in%s)." % (side, need, worst[side], ", estimated" if est_hit.get(side) else ""), viol[side],
                    "Increase the %s margin to at least %.3f in." % (side, need))
    if img_viol:
        rep.add(WARN, "IMAGE_IN_MARGIN", "Image(s) extend into the margin of a no-bleed layout; if they are meant to reach the page edge, "
                "use a bleed layout (trim + 0.125 in on the outside, top and bottom).", img_viol)
    return rep
