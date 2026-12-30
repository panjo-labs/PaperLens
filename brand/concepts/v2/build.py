"""Build the "Page meets lens" mark variants (black master, colour, lockup).

Idea: the stem of the p is a page, the bowl is a lens. Where they overlap, a lens-shaped gap opens.
"""

INK, TEAL = "#16171a", "#0d7d68"
TITLE = "<title>PaperLens</title>"


def circ(cx, cy, r):
    return f"M{cx - r} {cy}a{r} {r} 0 1 1 {2 * r} 0a{r} {r} 0 1 1 {-2 * r} 0z"


def page(x, y, w, h, r, fold=0):
    """Rounded page; `fold` cuts (dog-ears) the bottom-right corner."""
    bottom_right = f"v{h - r - fold}l{-fold} {fold}h{-(w - r - fold)}" if fold else f"v{h - 2 * r}a{r} {r} 0 0 1 {-r} {r}h{-(w - 2 * r)}"
    return (f"M{x + r} {y}h{w - 2 * r}a{r} {r} 0 0 1 {r} {r}{bottom_right}"
            f"a{r} {r} 0 0 1 {-r} {-r}v{-(h - 2 * r)}a{r} {r} 0 0 1 {r} {-r}z")


# The stem starts a little below the top of the lens so the lens covers its top-right corner: a clean junction.
PAGE = page(52, 56, 68, 168, 12)
LENS = circ(160, 108, 68)
DESIGNS = {
    "a1": (PAGE, LENS + circ(168, 108, 16)),        # one finding in focus
    "a2": (PAGE, LENS + circ(160, 108, 32)),        # the lens as a ring
    "a3": (page(52, 56, 68, 168, 12, 22), LENS),    # dog-eared page, solid lens
}


def wrap(inner, view="0 0 256 256", extra=""):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view}">{TITLE}<g transform="translate(-12 -4)">{inner}</g>{extra}</svg>\n'


for key, (pg, lens) in DESIGNS.items():
    black = f'<path fill="#000" fill-rule="evenodd" d="{pg}{lens}"/>'
    clips = (f'<defs><clipPath id="{key}np"><path clip-rule="evenodd" d="M-50-50h400v400h-400z{pg}"/></clipPath>'
             f'<clipPath id="{key}nl"><path clip-rule="evenodd" d="M-50-50h400v400h-400z{LENS}"/></clipPath></defs>')
    colour = (f'{clips}<path fill="{INK}" clip-path="url(#{key}nl)" d="{pg}"/>'
              f'<path fill="{TEAL}" fill-rule="evenodd" clip-path="url(#{key}np)" d="{lens}"/>')
    word = ('<text x="282" y="170" font-family="Inter, Segoe UI, Arial, sans-serif" font-size="112" '
            'font-weight="600" letter-spacing="-3" fill="#000">PaperLens</text>')
    open(f"{key}-symbol.svg", "w").write(wrap(black))
    open(f"{key}-colour.svg", "w").write(wrap(colour))
    open(f"{key}-lockup.svg", "w").write(wrap(black, "0 0 900 256", word))
