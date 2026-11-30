import argparse
import os
import sys

from . import __version__


def _trim(s):
    try:
        w, h = s.lower().replace("in", "").split("x")
        return (float(w), float(h))
    except Exception:
        raise argparse.ArgumentTypeError("use WIDTHxHEIGHT in inches, e.g. 6x9")


def build_parser():
    p = argparse.ArgumentParser(prog="kdp-toolkit", description="KDP print-PDF preflight and Kindle EPUB QA.")
    p.add_argument("--version", action="version", version="kdp-toolkit " + __version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("preflight", help="check an interior PDF against KDP print rules")
    a.add_argument("pdf")
    a.add_argument("--binding", choices=["paperback", "hardcover"], default="paperback")
    a.add_argument("--ink", choices=["bw", "standard", "premium"], default="bw", help="bw = black & white, standard/premium = colour")
    a.add_argument("--paper", choices=["white", "cream"], default="white")
    a.add_argument("--trim", type=_trim, help="trim size WxH in inches (default: auto-detect)")
    g = a.add_mutually_exclusive_group()
    g.add_argument("--bleed", dest="bleed", action="store_true", default=None, help="the PDF includes 0.125in bleed")
    g.add_argument("--no-bleed", dest="bleed", action="store_false")
    a.add_argument("--json", action="store_true")
    a.add_argument("--strict", action="store_true", help="treat warnings as failures (exit 1)")

    b = sub.add_parser("epub-qa", help="Kindle QA for a (fixed-layout) EPUB")
    b.add_argument("epub")
    b.add_argument("--epubcheck", help="path to an epubcheck .jar or command you already have; its findings are merged in")
    b.add_argument("--json", action="store_true")
    b.add_argument("--strict", action="store_true")

    c = sub.add_parser("alt-export", help="extract images lacking alt text + a JSON worklist")
    c.add_argument("epub")
    c.add_argument("-o", "--out", default="alt.json")
    c.add_argument("--images-dir", default="alt_images")
    c.add_argument("--all", action="store_true", help="include images that already have real alt text")

    d = sub.add_parser("alt-apply", help="write finished alt text into a NEW epub")
    d.add_argument("epub")
    d.add_argument("alt_json")
    d.add_argument("-o", "--out", required=True)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    if a.cmd == "preflight":
        from .print_preflight import preflight
        if not os.path.isfile(a.pdf):
            sys.exit("error: %s not found" % a.pdf)
        rep = preflight(a.pdf, a.binding, a.ink, a.paper, a.trim, a.bleed)
    elif a.cmd == "epub-qa":
        from .epub_qa import check_epub
        if not os.path.isfile(a.epub):
            sys.exit("error: %s not found" % a.epub)
        rep = check_epub(a.epub, a.epubcheck)
    elif a.cmd == "alt-export":
        from .alt_text import export
        n = export(a.epub, a.out, a.images_dir, a.all)
        print("wrote %s with %d image(s) needing alt text; images in %s" % (a.out, n, a.images_dir))
        return
    else:
        from .alt_text import apply
        n = apply(a.epub, a.alt_json, a.out)
        print("wrote %s; updated alt text on %d image(s). Re-run `kdp-toolkit epub-qa %s`." % (a.out, n, a.out))
        return
    print(rep.to_json() if a.json else rep.to_text())
    sys.exit(rep.exit_code(a.strict))


if __name__ == "__main__":
    main()
