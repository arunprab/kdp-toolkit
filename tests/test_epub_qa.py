import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from kdp_toolkit.alt_text import apply, export
from kdp_toolkit.epub_qa import check_epub

OPF = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bid"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="bid">urn:uuid:1</dc:identifier><dc:title>T</dc:title><dc:creator>A</dc:creator><dc:language>en</dc:language>
<meta property="dcterms:modified">2026-01-01T00:00:00Z</meta><meta property="rendition:layout">pre-paginated</meta>
{extra_meta}</metadata><manifest>
<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="css" href="s.css" media-type="text/css"/>
<item id="f" href="f.ttf" media-type="font/ttf"/>
<item id="c" href="c.png" media-type="image/png" properties="cover-image"/>
<item id="i" href="i.png" media-type="image/png"/>
<item id="p1" href="p1.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="p1"/></spine></package>"""
NAV = '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>n</title></head><body><nav epub:type="toc"><ol><li><a href="p1.xhtml">One</a></li></ol></nav></body></html>'
GOOD_PAGE = ('<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml" lang="en"><head><title>One</title><meta name="viewport" content="width=600, height=900"/></head>'
             '<body><div>Some readable text on this page to count.</div><img src="i.png" alt="{alt}" style="width:300px;height:200px"/></body></html>')
BAD_PAGE = ('<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:svg="http://www.w3.org/2000/svg"><head><title>One</title></head>'
            '<body><svg xmlns="http://www.w3.org/2000/svg" width="600" height="900"><image href="i.png" width="300" height="200"/></svg>'
            '<img src="http://example.com/x.jpg"/><img src="i.png"/><script>1</script></body></html>')


def png(path_or_none=None, size=(600, 400)):
    import io
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", size, (10, 90, 160)).save(b, "PNG"); return b.getvalue()


def build(path, page, css="@font-face{font-family:X;src:url(f.ttf);}", extra_meta=""):
    with zipfile.ZipFile(str(path), "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>', compress_type=8)
        z.writestr("OEBPS/content.opf", OPF.replace("{extra_meta}", extra_meta), compress_type=8)
        z.writestr("OEBPS/nav.xhtml", NAV, compress_type=8)
        z.writestr("OEBPS/s.css", css, compress_type=8)
        z.writestr("OEBPS/f.ttf", b"FAKE", compress_type=8)
        z.writestr("OEBPS/c.png", png(size=(1600, 2560)), compress_type=8)
        z.writestr("OEBPS/i.png", png(), compress_type=8)
        z.writestr("OEBPS/p1.xhtml", page, compress_type=8)


class EpubQaTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(str(self.d), ignore_errors=True)

    def codes(self, rep):
        return {f.code: f for f in rep.findings}

    def test_good_book(self):
        p = self.d / "g.epub"; build(p, GOOD_PAGE.replace("{alt}", "A blue rectangle"))
        rep = check_epub(str(p))
        self.assertEqual(rep.errors, 0, rep.to_text())
        self.assertEqual(rep.count("WARN"), 0, rep.to_text())

    def test_svg_image_href_is_flagged(self):
        p = self.d / "b.epub"; build(p, BAD_PAGE, css="p{}")
        c = self.codes(check_epub(str(p)))
        self.assertEqual(c["KINDLE_SVG_IMAGE_HREF"].severity, "ERROR")
        self.assertIn("EXTERNAL_RESOURCE", c)
        self.assertIn("NO_VIEWPORT", c)
        self.assertIn("ALT_MISSING", c)
        self.assertIn("SCRIPTS", c)

    def test_xlink_svg_is_only_a_warning(self):
        page = BAD_PAGE.replace('<image href="i.png"', '<image xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="i.png"')
        p = self.d / "x.epub"; build(p, page)
        c = self.codes(check_epub(str(p)))
        self.assertNotIn("KINDLE_SVG_IMAGE_HREF", c)
        self.assertIn("INLINE_SVG", c)

    def test_alt_roundtrip(self):
        src = self.d / "a.epub"; build(src, GOOD_PAGE.replace("{alt}", "Illustration, One"))
        wl = self.d / "alt.json"
        n = export(str(src), str(wl), str(self.d / "imgs"))
        self.assertEqual(n, 1)
        doc = json.loads(wl.read_text())
        self.assertTrue(Path(doc["items"][0]["image_file"]).exists())
        doc["items"][0]["alt"] = 'A blue "wave" panel & more'
        wl.write_text(json.dumps(doc))
        out = self.d / "a2.epub"
        self.assertEqual(apply(str(src), str(wl), str(out)), 1)
        with zipfile.ZipFile(str(out)) as z:
            page = z.read("OEBPS/p1.xhtml").decode()
            self.assertIn('alt="A blue &quot;wave&quot; panel &amp; more"', page)
            self.assertEqual(z.namelist()[0], "mimetype")
        rep = check_epub(str(out))
        self.assertNotIn("ALT_GENERIC", self.codes(rep))
        with self.assertRaises(SystemExit):
            apply(str(src), str(wl), str(src))


if __name__ == "__main__":
    unittest.main()
