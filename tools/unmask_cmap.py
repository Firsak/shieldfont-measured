"""The attack on the other font.

Usage:
  python tools/unmask_cmap.py vendor/LiberationSans-Regular.ttf \
                              site/assets/shieldfont-cmap.woff2 page.html

Inverting the cmap on its own recovers nothing. The shipped font is subset, so
its `post` table is format 3.0 and every glyph name you can read back was
synthesised by fontTools out of the cmap you are trying to break -- codepoint
`q` is "named" q while drawing an a. The names are circular.

What breaks it is the outlines. A cmap remap moves the pointers and leaves the
shapes alone, so matching each shape against the typeface it was derived from
recovers the permutation exactly. The name table and the OFL notice both say
which typeface that is, which is not a lapse: the licence requires it.

So the attack costs one extra input and no cleverness, and unlike the ligature
font there is nothing to be clever about -- the mapping is one permutation, not
one entry per word, which is why it is unbounded in vocabulary and free in bytes.
"""
import re, sys
from fontTools.ttLib import TTFont

src, tgt = TTFont(sys.argv[1]), TTFont(sys.argv[2])
sig = lambda f, g: str(f["glyf"][g].getCoordinates(f["glyf"]))
plain = {sig(src, g): g for g in src.getGlyphOrder() if len(g) == 1 and g.isalpha()}
ring = {chr(c): plain[sig(tgt, g)] for c, g in tgt.getBestCmap().items() if sig(tgt, g) in plain}
print(re.sub(r"[A-Za-z]", lambda m: ring.get(m[0], m[0]), open(sys.argv[3]).read()).strip())
