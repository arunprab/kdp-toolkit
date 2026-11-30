import shutil
import tempfile
import unittest
from pathlib import Path

try:
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    HAVE = True
except ImportError:  # pragma: no cover
    HAVE = False

from kdp_toolkit.print_preflight import preflight

FONT = Path(__file__).parent / "fixtures" / "LiberationSans-Regular.ttf"


def make(path, pages=30, size=(432, 648), font="TTF", font_size=11, x=54, mixed=False, lowres=False):
    if HAVE and "LibSans" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("LibSans", str(FONT)))
    c = canvas.Canvas(str(path), pagesize=size)
    for i in range(pages):
        c.setFont("LibSans" if font == "TTF" else "Helvetica", font_size)
        c.drawString(x, size[1] - 72, "Page %d body text for the margin test" % (i + 1))
        if lowres and i == 1:
            c.drawImage(ImageReader(Image.new("RGB", (100, 100), (200, 0, 0))), 72, 300, 288, 288)  # 25 ppi, colour
        if mixed and i == 2:
            c.setPageSize((500, 700))
        c.showPage()
    c.save()


@unittest.skipUnless(HAVE, "reportlab/Pillow not installed")
class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(str(self.d), ignore_errors=True)

    def codes(self, rep):
        return {f.code: f for f in rep.findings}

    def test_clean_paperback_passes(self):
        pdf = self.d / "ok.pdf"; make(pdf)
        rep = preflight(pdf, "paperback", "bw", "white")
        self.assertEqual(rep.errors, 0, rep.to_text())
        self.assertNotIn("FONT_NOT_EMBEDDED", self.codes(rep))
        self.assertIn("trim 6x9, no bleed", " ".join(rep.fact and rep.facts))

    def test_base14_font_is_an_error(self):
        pdf = self.d / "h.pdf"; make(pdf, font="Helvetica")
        c = self.codes(preflight(pdf))
        self.assertEqual(c["FONT_NOT_EMBEDDED"].severity, "ERROR")

    def test_too_few_pages_and_small_font(self):
        pdf = self.d / "s.pdf"; make(pdf, pages=10, font_size=5)
        c = self.codes(preflight(pdf))
        self.assertIn("PAGES_TOO_FEW", c)
        self.assertIn("FONT_TOO_SMALL", c)

    def test_inside_margin_error_scales_with_page_count(self):
        pdf = self.d / "m.pdf"; make(pdf, pages=200, x=30)     # 0.42in; needs 0.5in for 151-300 pages
        c = self.codes(preflight(pdf))
        self.assertIn("MARGIN_INSIDE", c)

    def test_margin_ok_at_exact_requirement(self):
        pdf = self.d / "m2.pdf"; make(pdf, pages=30, x=0.4 * 72)  # 0.4in >= 0.375in
        c = self.codes(preflight(pdf))
        self.assertNotIn("MARGIN_INSIDE", c)

    def test_low_res_colour_image(self):
        pdf = self.d / "i.pdf"; make(pdf, lowres=True)
        c = self.codes(preflight(pdf, ink="bw"))
        self.assertIn("IMAGE_LOW_RES", c)
        self.assertIn("COLOUR_IN_BW", c)
        self.assertIn("NO_COLOUR", self.codes(preflight(self._plain(), ink="standard")))

    def _plain(self):
        pdf = self.d / "plain.pdf"; make(pdf, pages=80); return pdf

    def test_mixed_sizes(self):
        pdf = self.d / "x.pdf"; make(pdf, mixed=True)
        c = self.codes(preflight(pdf))
        self.assertIn("PAGE_SIZE_MIXED", c)

    def test_unsupported_trim_and_bleed_detection(self):
        pdf = self.d / "t.pdf"; make(pdf, size=(430, 640))
        self.assertIn("TRIM_UNSUPPORTED", self.codes(preflight(pdf, binding="hardcover")))
        bl = self.d / "b.pdf"; make(bl, size=(6.125 * 72, 9.25 * 72))
        rep = preflight(bl)
        self.assertIn("with bleed", " ".join(rep.facts))
        self.assertIn("top/bottom/outside 0.375", " ".join(rep.facts))

    def test_hardcover_limits(self):
        pdf = self.d / "hc.pdf"; make(pdf, pages=560, size=(8.25 * 72, 11 * 72))
        self.assertIn("PAGES_TOO_MANY", self.codes(preflight(pdf, binding="hardcover")))


if __name__ == "__main__":
    unittest.main()
