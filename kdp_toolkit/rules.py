"""KDP print rules used by the preflight check.

Checked against KDP's help pages on 2026-11-29. KDP changes these; always confirm in
KDP Print Previewer. Every number here is deliberately in one place so it is easy to update.
"""
RULESET = "2026-11-29"

SOURCES = [
    "https://kdp.amazon.com/en_US/help/topic/GVBQ3CMEQW3W2VL6  (trim size, bleed, margins)",
    "https://kdp.amazon.com/en_US/help/topic/G201857950  (paperback submission guidelines)",
    "https://kdp.amazon.com/en_US/help/topic/GAVW3FZZAKA2KY3B  (hardcover)",
    "https://kdp.amazon.com/en_US/help/topic/G202145060  (save your manuscript file: fonts, images, flattening)",
]

# (min_pages, max_pages, minimum INSIDE/gutter margin in inches) - same table for paperback and hardcover interiors
INSIDE_MARGIN = [(24, 150, 0.375), (151, 300, 0.5), (301, 500, 0.625), (501, 700, 0.75), (701, 828, 0.875)]

# minimum top / bottom / outside margin (measured from the PDF page edge)
OUTSIDE_MARGIN = {False: 0.25, True: 0.375}

# bleed: extends 0.125" beyond the trim on top, bottom and OUTSIDE edges only
BLEED_W, BLEED_H = 0.125, 0.25          # added to trim width (outside edge only) / height (top + bottom)

MIN_FONT_PT = 7.0
MIN_IMAGE_PPI = 300
MAX_FILE_MB = 650

# (binding, ink, paper) -> (min_pages, max_pages).  ink: bw | standard | premium
# NOTE: paperback maximums vary a little by trim size; these are the common-trim values.
PAGE_LIMITS = {
    ("paperback", "bw", "white"): (24, 828),
    ("paperback", "bw", "cream"): (24, 776),
    ("paperback", "standard", "white"): (72, 600),
    ("paperback", "premium", "white"): (24, 828),
    ("hardcover", "bw", "white"): (75, 550),
    ("hardcover", "bw", "cream"): (75, 550),
    ("hardcover", "premium", "white"): (75, 550),
}

# Hardcover offers five trim sizes (inches, width x height).
HARDCOVER_TRIMS = [(5.5, 8.5), (6.0, 9.0), (6.14, 9.21), (7.0, 10.0), (8.25, 11.0)]
# Common paperback trims; any size inside the custom range is accepted too.
PAPERBACK_COMMON = [(5.0, 8.0), (5.25, 8.0), (5.5, 8.5), (6.0, 9.0), (6.14, 9.21), (7.0, 10.0),
                    (7.44, 9.69), (7.5, 9.25), (8.0, 10.0), (8.25, 11.0), (8.5, 11.0)]
PAPERBACK_CUSTOM = ((4.0, 6.0), (8.5, 11.69))   # (min w, min h), (max w, max h)


def inside_margin_for(pages):
    for lo, hi, m in INSIDE_MARGIN:
        if pages <= hi:
            return m
    return INSIDE_MARGIN[-1][2]
