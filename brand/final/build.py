"""Final PaperLens mark ("Page meets lens") and lockups. Run: python build.py

The p's stem is a page and its bowl a lens; where they overlap a lens-shaped gap opens, with one finding in focus.
The wordmark is Inter SemiBold (SIL Open Font License, logo use allowed), converted to outlines here.
"""

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

COLOURS = {
    "light": {"page": "#16171a", "lens": "#0d7d68", "word": "#16171a"},  # on white / light grey
    "dark": {"page": "#e6e7ea", "lens": "#3cc8aa", "word": "#e6e7ea"},   # on #0e0f12 / #131418
}


def circ(cx, cy, r):
    return f"M{cx - r} {cy}a{r} {r} 0 1 1 {2 * r} 0a{r} {r} 0 1 1 {-2 * r} 0z"


def rrect(x, y, w, h, r):
    return (f"M{x + r} {y}h{w - 2 * r}a{r} {r} 0 0 1 {r} {r}v{h - 2 * r}a{r} {r} 0 0 1 {-r} {r}h{-(w - 2 * r)}"
            f"a{r} {r} 0 0 1 {-r} {-r}v{-(h - 2 * r)}a{r} {r} 0 0 1 {r} {-r}z")


PAGE = rrect(52, 56, 68, 168, 12)
LENS = circ(160, 108, 68)
SHIFT = "translate(-12 -4)"  # optical centring of the 256 canvas


def mark(page_fill, lens_fill, dot_r=16, uid="m"):
    """Two-colour mark; the page/lens overlap is cut out of both, so the background shows through."""
    lens = LENS + circ(168, 108, dot_r)
    if page_fill == lens_fill:  # one colour: a single even-odd path
        return f'<path fill="{page_fill}" fill-rule="evenodd" d="{PAGE}{lens}"/>'
    outside = "M-50-50h400v400h-400z"
    return (f'<defs><clipPath id="{uid}p"><path clip-rule="evenodd" d="{outside}{PAGE}"/></clipPath>'
            f'<clipPath id="{uid}l"><path clip-rule="evenodd" d="{outside}{LENS}"/></clipPath></defs>'
            f'<path fill="{page_fill}" clip-path="url(#{uid}l)" d="{PAGE}"/>'
            f'<path fill="{lens_fill}" fill-rule="evenodd" clip-path="url(#{uid}p)" d="{lens}"/>')


def svg(body, view="0 0 256 256"):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view}"><title>PaperLens</title>{body}</svg>\n'


def wordmark(text="PaperLens", size=132, tracking=-0.02):
    """Outline `text` in Inter SemiBold; returns (path data, width) with the baseline at y=0."""
    font = instantiateVariableFont(TTFont("inter-latin.woff2"), {"wght": 600})
    glyphs, cmap = font.getGlyphSet(), font.getBestCmap()
    scale = size / font["head"].unitsPerEm
    pen, x = SVGPathPen(glyphs), 0.0
    for ch in text:
        name = cmap[ord(ch)]
        glyphs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, x, 0)))
        x += glyphs[name].width * scale + tracking * size
    return pen.getCommands(), x - tracking * size


word_d, word_w = wordmark()
for mode, c in COLOURS.items():
    open(f"symbol-{mode}.svg", "w").write(svg(f'<g transform="{SHIFT}">{mark(c["page"], c["lens"])}</g>'))
    # Small-size cut (favicons, 16-24 px): a bigger focus dot so it does not fill in.
    open(f"symbol-small-{mode}.svg", "w").write(svg(f'<g transform="{SHIFT}">{mark(c["page"], c["lens"], 22, "s")}</g>'))
    # Horizontal lockup: symbol 256 high; the capitals are centred on the lens (cap height ~96 = 0.7 x lens).
    width = 262 + word_w + 8
    body = (f'<g transform="{SHIFT}">{mark(c["page"], c["lens"], uid="h")}</g>'
            f'<path fill="{c["word"]}" transform="translate(262 152)" d="{word_d}"/>')
    open(f"lockup-{mode}.svg", "w").write(svg(body, f"0 0 {width:.0f} 256"))
open("symbol-black.svg", "w").write(svg(f'<g transform="{SHIFT}">{mark("#000", "#000")}</g>'))
open("symbol-white.svg", "w").write(svg(f'<g transform="{SHIFT}">{mark("#fff", "#fff")}</g>'))
open("symbol-small-black.svg", "w").write(svg(f'<g transform="{SHIFT}">{mark("#000", "#000", 22)}</g>'))
print("built; wordmark width", round(word_w))
