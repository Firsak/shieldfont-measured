#!/usr/bin/env python3
"""Generate site/index.html from the build artefacts.

The page quotes four things that must never drift from what actually shipped:
the decoy article, the source of tools/unmask.py, that script's output, and the
byte counts. Hand-copying any of them is how a page ends up arguing for numbers
the repository no longer produces. So the page is generated, and `make build`
regenerates it. The OUTPUT is plain static HTML -- no bundler, no framework, no
CDN, nothing fetched at runtime.

Run:  uv run python tools/build_page.py   (or `make build`, which calls it)
"""
from __future__ import annotations

import html
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_font as B  # noqa: E402

ROOT = B.ROOT
BUILD = B.BUILD
OUT = ROOT / "site" / "index.html"

# ---------------------------------------------------------------------------
# numbers -- all measured, none typed twice
# ---------------------------------------------------------------------------
# Two honest answers to two different questions. They must never appear in the
# same sentence:
#   "what a reader downloads" -> the shipped files, whose family names differ
#   "what the mechanism costs" -> the same three builds with the family name
#                                 held constant, so the delta is the mechanism
#                                 and not a longer string in name records 1/3/4/6
SHIPPED = {"baseline": 20984, "clig": 21716, "rcmap": 21056}

# Everything held constant -- same source, same subset options, NO rename on any
# side -- so the only difference is the mechanism. Deterministic across three runs.
# Supersedes an earlier LIKE_FOR_LIKE set that held ONE family name constant and
# reported the single sample it produced (+16 B for R-cmap, ratio 45x). That was
# wrong: see NOISE_FLOOR below.
ISOLATED = {"baseline": 20980, "clig": 21732, "rcmap": 21060}

# WOFF2 is brotli-compressed, so small deltas are not stable quantities.
# Changing ONLY the family-name string -- which has nothing to do with either
# mechanism -- moves these deltas across:
#     R-cmap  16 / 20 / 72 / 92 / 128 B   (spread 112 B)
#     C-lig  700 / 720 / 732 / 740 / 816 B
# The R-cmap signal (+80 B) is SMALLER than that spread, so it must never be
# printed as an exact figure. C-lig (~750 B) sits comfortably above it.
NOISE_FLOOR = 112
NOISE_LO, NOISE_HI = 16, 128   # R-cmap delta across five family names
UNSUBSET_RCMAP_DELTA = -136

# Measured by the browser gate, both engines. See docs/notes/browser-gate.md.
PROBE_DECOY = "art"
PROBE_MASKED_U = 3413
PROBE_UNMASKED_U = 2390


def asset_hash(rel: str) -> str:
    """Content hash for a served asset, used as a cache-busting query string.

    /assets/ is served with max-age=3600. Without this, a deploy that changes
    styles.css or demo.js ships new HTML against an hour-old stylesheet: the
    page renders with the previous layout and looks broken for an hour. That
    happened once already. The hash changes only when the file does, so caching
    still works and a changed file is fetched immediately.
    """
    import hashlib
    return hashlib.sha256((ROOT / "site" / rel).read_bytes()).hexdigest()[:10]


def gate_facts() -> dict[str, str]:
    """Read the browser gate's own report rather than retyping its numbers.

    Three figures in this page were hand-copied and went stale the moment the
    gate changed underneath them: the boundary-case count, the cross-engine span
    count, and the letter-spacing width. One of those shipped a number that had
    never been measured at the value it claimed. They are parsed now.
    """
    report = (ROOT / "docs" / "notes" / "browser-gate.md").read_text()

    def one(pattern: str, label: str) -> str:
        found = sorted(set(re.findall(pattern, report)))
        if len(found) != 1:
            raise SystemExit(
                f"browser-gate.md: expected exactly one distinct {label}, got {found}. "
                "Re-run `uv run python tests/browser_gate.py` before building the page."
            )
        return found[0]

    return {
        "N_CASES": one(r"### (\d+) boundary cases", "boundary-case count"),
        "N_SPANS": one(r"All (\d+) measured spans agree", "cross-engine span count"),
        "PROBE_WCAG_U": one(r"True\*\* — (\d+) u vs masked reference", "0.12em width"),
        "PROBE_WCAG_ADRIFT": one(r"vs masked reference \d+ u, (\d+) u adrift", "0.12em delta"),
    }

COMPARISON_REAL = "every skill began as a week of being slow and wrong"


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def paragraphs(text: str) -> str:
    return "\n".join(
        "      <p>%s</p>" % esc(" ".join(p.split()))
        for p in text.split("\n\n") if p.strip()
    )


def main() -> int:
    pairs = json.loads(B.PAIRS_JSON.read_text())["pairs"]

    real_text = (BUILD / "article.real.txt").read_text().strip()
    decoy_fragment = (BUILD / "article.decoy.html").read_text().strip()

    # The <article> element, exactly as build_font.py generated it. This is the
    # contract tools/unmask.py depends on: one <article>, decoy text only.
    article_block = (
        '        <article id="masked" aria-hidden="true">\n'
        + "\n".join("          " + ln.strip() for ln in decoy_fragment.split("\n")[1:-1])
        + "\n        </article>"
    )

    unmask_src = (ROOT / "tools" / "unmask.py").read_text().rstrip("\n")

    def run_unmask(target: Path) -> str:
        return subprocess.run(
            [sys.executable, str(ROOT / "tools" / "unmask.py"),
             str(ROOT / "site" / "assets" / "shieldfont-demo.woff2"), str(target)],
            capture_output=True, text=True, check=True,
        ).stdout

    def rewrap(text: str) -> str:
        """Collapse runs of spaces but keep the paragraph breaks, so the page can
        show the whole recovered article instead of one unreadable long line."""
        return "\n\n".join(
            " ".join(p.split()) for p in re.split(r"\n\s*\n", text.strip()) if p.strip()
        )

    # Run against the article fragment, not against the page being written --
    # reading the output file while generating it would be circular. The page
    # displays the command run against site/index.html, and the assertion at the
    # bottom of this function proves that command produces the same text.
    unmask_out = rewrap(run_unmask(BUILD / "article.decoy.html"))

    clig_dom = B.mask_text(COMPARISON_REAL, pairs)
    rcmap_dom = "".join(B.CIPHER.get(c, c) for c in COMPARISON_REAL)

    # Glyph budget, measured off the shipped font rather than assumed.
    demo = B.TTFont(ROOT / "site" / "assets" / "shieldfont-demo.woff2")
    total = demo["maxp"].numGlyphs
    variants = 2 * 26
    masks = len(pairs)
    typeface = total - variants - masks
    ceiling = 65536 - typeface - variants

    view_source = esc(decoy_fragment.split("\n")[1].strip()[:96]) + "&hellip;"

    tpl = (ROOT / "tools" / "page.template.html").read_text()
    subs = {
        "ARTICLE_INNER_WRAPPED": article_block,
        "REAL_PARAGRAPHS": paragraphs(real_text),
        "REAL_INLINE": esc(" ".join(real_text.split())),
        "UNMASK_SRC": esc(unmask_src),
        "UNMASK_OUT": esc(unmask_out),
        "PROBE_DECOY": PROBE_DECOY,
        "PROBE_MASKED_U": str(PROBE_MASKED_U),
        "PROBE_UNMASKED_U": str(PROBE_UNMASKED_U),
        "CLIG_DOM": esc(clig_dom),
        "RCMAP_DOM": esc(rcmap_dom),
        "COMPARISON_REAL": esc(COMPARISON_REAL),
        "SHIP_BASE": f"{SHIPPED['baseline']:,}",
        "SHIP_CLIG": f"{SHIPPED['clig']:,}",
        "SHIP_RCMAP": f"{SHIPPED['rcmap']:,}",
        "ISO_BASE": f"{ISOLATED['baseline']:,}",
        # C-lig is above the noise floor, so it gets a figure -- but an
        # approximate one, because the exact value moves with an unrelated string.
        "CLIG_HEADLINE": f"~{round((ISOLATED['clig'] - ISOLATED['baseline']) / 50) * 50} B",
        # R-cmap is BELOW the noise floor, so the HEADLINE SLOT GETS NO NUMBER.
        # A figure in a large slot reads as precise however it is captioned; the
        # magnitude belongs in the caption, hedged, where it cannot mislead.
        "RCMAP_HEADLINE": "below the noise floor",
        "NOISE_SPREAD": str(NOISE_FLOOR),
        "NOISE_LO": str(NOISE_LO),
        "NOISE_HI": str(NOISE_HI),
        "ISO_CLIG_EXACT": str(ISOLATED["clig"] - ISOLATED["baseline"]),
        "ISO_RCMAP_EXACT": str(ISOLATED["rcmap"] - ISOLATED["baseline"]),
        "UNSUBSET_ABS": str(abs(UNSUBSET_RCMAP_DELTA)),
        "N_PAIRS": str(masks),
        "N_TOTAL": str(total),
        "N_TYPEFACE": str(typeface),
        "N_VARIANTS": str(variants),
        "N_CEILING": f"{ceiling:,}",
        # ~9x, but at this precision "about an order of magnitude" is the honest
        # phrasing -- the denominator is itself below the noise floor.
        "RATIO": "about an order of magnitude",
        "SHIP_TTF": f"{43948:,}",
        "CSS_HASH": asset_hash("assets/styles.css"),
        "JS_HASH": asset_hash("assets/demo.js"),
        **gate_facts(),
        "VIEW_SOURCE": view_source,
    }
    page = tpl
    for key, value in subs.items():
        page = page.replace("{{%s}}" % key, value)

    left = re.findall(r"\{\{[A-Z_]+\}\}", page)
    if left:
        raise SystemExit("unsubstituted tokens in template: %s" % sorted(set(left)))

    OUT.write_text(page)

    # The contract, asserted rather than trusted: exactly one <article>, and it
    # holds exactly the decoy text this font masks.
    found = re.findall(r"<article[^>]*>(.*?)</article>", page, re.S)
    if len(found) != 1:
        raise SystemExit(f"page must contain exactly one <article>, found {len(found)}")
    in_page = " ".join(re.sub(r"<[^>]+>", " ", found[0]).split())
    want = " ".join(B.mask_text(real_text, pairs).split())
    if in_page != want:
        raise SystemExit("the <article> does not hold the decoy text this font masks")

    # The page prints a command. Prove the command does what the page says.
    if rewrap(run_unmask(OUT)) != unmask_out:
        raise SystemExit(
            "unmask.py against the written page does not reproduce the output "
            "the page displays"
        )
    if " ".join(run_unmask(OUT).split()) != " ".join(real_text.split()):
        raise SystemExit("unmask.py against the written page does not recover the real article")

    print(f"page written          {OUT}  ({len(page):,} B)")
    print(f"glyph budget          {total} = {typeface} typeface + {variants} variants "
          f"+ {masks} masks; ceiling {ceiling:,}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
