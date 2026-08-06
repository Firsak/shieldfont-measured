"""The attack.

Usage:  python tools/unmask.py site/assets/shieldfont-demo.woff2 site/index.html

Nothing below knows a single glyph name. The shipped font is subset, so its
glyph names are `glyph00147` and friends -- and it does not matter, because a
mask glyph has to *contain* the word it hides in order to draw it. That is not
a bug in this build. It is what "render this word" means: the outlines have to
come from somewhere, and the only place they can come from is the letters.

Serve the font and you have served the plaintext.
"""
import re, sys
from fontTools.ttLib import TTFont

def decoder(path):
    font = TTFont(path); glyf = font["glyf"]
    cmap = {g: chr(c) for c, g in sorted(font.getBestCmap().items(), reverse=True)}
    char = lambda g: cmap.get(g) or char(glyf[g].components[0].glyphName)
    word = lambda g: "".join(char(c.glyphName) for c in glyf[g].components)
    return {"".join(map(char, [g] + lig.Component)): word(lig.LigGlyph)
            for lk in font["GSUB"].table.LookupList.Lookup
            for st in (getattr(s, "ExtSubTable", s) for s in lk.SubTable)
            for g, ligs in getattr(st, "ligatures", {}).items() for lig in ligs}

if __name__ == "__main__":
    ring = decoder(sys.argv[1])
    page = re.sub(r"<[^>]+>", "", "".join(re.findall(r"<article[^>]*>(.*?)</article>", open(sys.argv[2]).read(), re.S)))
    print(re.sub(r"[a-z]+", lambda m: ring.get(m[0], m[0]), page).strip())
