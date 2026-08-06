#!/usr/bin/env python3
"""Build the two demo fonts.

  site/assets/shieldfont-demo.woff2   Option C -- word-boundary glyph variants,
                                      a LookupType 4 ligature, and a `restore`
                                      lookup DEFINED LAST.
  site/assets/shieldfont-cmap.woff2   the alternative -- a permuted cmap. No new
                                      glyphs, no GSUB rules at all.

Run:  make build   (or  uv run python tools/build_font.py)

The build fails loudly on any rejected word pair, on any name-table drift, and
-- Principle 3 -- if unmasking the FINISHED font does not reproduce
data/word_pairs.json exactly. The font is the source of truth, not the JSON.
"""
from __future__ import annotations

import json
import logging
import re
import string
import sys
from io import StringIO
from pathlib import Path

from fontTools import subset
from fontTools.feaLib.builder import addOpenTypeFeatures
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from unmask import decoder  # noqa: E402  -- the attack, load-bearing in the build

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "vendor" / "LiberationSans-Regular.ttf"
PAIRS_JSON = ROOT / "data" / "word_pairs.json"
ARTICLE = ROOT / "data" / "sample_article.md"
ASSETS = ROOT / "site" / "assets"
BUILD = ROOT / "build"

DEMO_FAMILY = "ShieldFont Demo Sans"
CMAP_FAMILY = "ShieldFont Cmap Sans"
# Neutralized name ID 7. It must not itself contain the Reserved Font Name --
# the assertion in assert_licence() greps the whole name table, and the point of
# rewriting 1/3/4/6 is lost if the trademark record puts the string straight back.
# The derivation is disclosed in vendor/NOTICE.md and in the retained name ID 0.
TRADEMARK = "A derived font. No trademark of the original authors is claimed or implied."

LETTERS = list(string.ascii_lowercase)

# Latin-1 plus the handful of typographic codepoints a real page uses. A curly
# apostrophe that falls out of the subset would be rendered by a fallback font,
# which splits the shaping run and makes `don<U+2019>t` shape as two words.
SUBSET_UNICODES = list(range(0x20, 0x100)) + [
    0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D, 0x2026,
]

# The R-cmap permutation: PLAIN -> CIPHER. What goes in the DOM is the cipher;
# the cmap points each cipher codepoint at the plain letter's glyph.
CIPHER = dict(zip(string.ascii_lowercase, "qwertyuiopasdfghjklzxcvbnm"))
CIPHER.update({k.upper(): v.upper() for k, v in list(CIPHER.items())})

# Characters that are FEA OPERATORS and must never reach the feature file as
# themselves. `'` marks the substituted position, `-` opens a glyph range.
# Every character is mapped through an explicit table; see char_to_glyph().
FEA_OPERATORS = {"'": "quotesingle", "’": "quoteright", "-": "hyphen"}


class BuildError(Exception):
    """Every rejection in this build is one of these. None of them is a warning."""


def open_source() -> TTFont:
    """Open the vendored TTF without letting fontTools stamp `head.modified`.

    With the default recalcTimestamp=True every save writes the current time
    into `head`, the compressed stream shifts, and the WOFF2 size wobbles by
    tens of bytes between builds -- so the byte counts this project publishes
    would not be reproducible by a reader. This is not the full
    SOURCE_DATE_EPOCH treatment (deferred item 9); it is the one line that
    makes the reported sizes stable.
    """
    return TTFont(SRC, recalcTimestamp=False)


# ---------------------------------------------------------------------------
# the explicit character -> glyph-name table
# ---------------------------------------------------------------------------

def char_to_glyph(font: TTFont) -> dict[str, str]:
    """Authoritative char -> glyph-name map, taken from the source font's cmap.

    Nothing in this build interpolates a raw character into FEA. Every character
    goes through this table, and a character that is not in it is a build error
    rather than a rule that compiles clean and never fires.
    """
    table = {chr(cp): name for cp, name in font.getBestCmap().items()}
    for letter in LETTERS + list(string.ascii_uppercase):
        if table.get(letter) != letter:
            raise BuildError(
                f"source font maps {letter!r} to glyph {table.get(letter)!r}, "
                f"expected {letter!r}; the FEA generator assumes letter glyphs "
                f"are named after their letter"
            )
    for char, expected in FEA_OPERATORS.items():
        if table.get(char) != expected:
            raise BuildError(
                f"source font maps FEA operator {char!r} to {table.get(char)!r}, "
                f"expected {expected!r}"
            )
    return table


# ---------------------------------------------------------------------------
# the validator -- every rejection loud, at build time
# ---------------------------------------------------------------------------

def validate(pairs: list[dict], table: dict[str, str]) -> None:
    """Reject at build time what would otherwise compile clean and never fire."""
    errors: list[str] = []
    seen_real: dict[str, int] = {}
    seen_decoy: dict[str, int] = {}

    for i, pair in enumerate(pairs):
        real, decoy = pair.get("real", ""), pair.get("decoy", "")
        where = f"pair {i} ({real!r} -> {decoy!r})"

        if not real or not decoy:
            errors.append(f"{where}: both 'real' and 'decoy' are required")
            continue

        # --- the asymmetric one. Read the error message before "fixing" it. ---
        if len(decoy) < 2:
            errors.append(
                f"{where}: single-letter DECOY. `sub {decoy}.wi {decoy}.wf by X;` "
                f"is a two-glyph ligature and a one-glyph word can never match it. "
                f"It compiles clean and never fires. Note the asymmetry: a "
                f"single-letter REAL word is fine -- it is only the DECOY side, "
                f"the side that has to be matched, that breaks."
            )

        # --- FEA operators. `don't` compiles and silently never fires. ---
        for side, word in (("decoy", decoy), ("real", real)):
            bad = sorted({c for c in word if c in FEA_OPERATORS})
            if bad:
                errors.append(
                    f"{where}: {side} contains {bad} -- apostrophes and hyphens "
                    f"are FEA operators (mark, range). v1 rejects them outright; "
                    f"the explicit glyph-name table is already built, so support "
                    f"is additive when it is wanted."
                )
            unmapped = sorted({c for c in word if c not in table})
            if unmapped:
                errors.append(f"{where}: {side} contains characters with no glyph: {unmapped}")

        # --- lowercase only, both sides (must-fix 1) ---
        for side, word in (("decoy", decoy), ("real", real)):
            if any(c not in LETTERS for c in word):
                errors.append(
                    f"{where}: {side} {word!r} is not lowercase a-z. v1 is "
                    f"lowercase-only: @Base=[a-z]. Capitalized pairs need A-Z in "
                    f"@Base and are a deferred item, coupled to kerning."
                )

        # --- must-fix 1: the real word is what gets composited. ---
        # Constraining the DECOY to [a-z] does nothing for this. The composite
        # lays components at their natural advances with no GPOS, so a real word
        # containing a kerning pair renders too wide. Across all 676 lowercase
        # pairs in Liberation Sans exactly one kerns: ff, at -37 units.
        if "ff" in real:
            errors.append(
                f"{where}: real word {real!r} contains 'ff', the only kerning "
                f"pair in lowercase Liberation Sans (-37 units). The mask glyph "
                f"composites components at natural advances and cannot reproduce "
                f"it, so the word would render 37 units too wide."
            )

        if real == decoy:
            errors.append(f"{where}: real and decoy are the same word")
        if real in seen_real:
            errors.append(f"{where}: real {real!r} already used by pair {seen_real[real]}")
        if decoy in seen_decoy:
            errors.append(f"{where}: decoy {decoy!r} already used by pair {seen_decoy[decoy]}")
        seen_real.setdefault(real, i)
        seen_decoy.setdefault(decoy, i)

    if errors:
        raise BuildError(
            "%d word pair(s) rejected:\n%s"
            % (len(errors), "\n".join("  %2d. %s" % (n, e) for n, e in enumerate(errors, 1)))
        )


# ---------------------------------------------------------------------------
# Option C
# ---------------------------------------------------------------------------

def fea_source(lig_rules: list[str], word_chars: list[str]) -> str:
    base = " ".join(LETTERS)
    init = " ".join(f"{c}.wi" for c in LETTERS)
    fin = " ".join(f"{c}.wf" for c in LETTERS)
    ligs = "\n".join(lig_rules)
    return f"""languagesystem DFLT dflt;

@Base = [{base}];
@Init = [{init}];
@Fin  = [{fin}];

# @WordChar MUST contain @Init and @Fin.
# Without them the `ignore` backtrack stops recognising glyphs this very feature
# has already substituted, so every letter after the first looks word-initial and
# gets stamped as a variant. What you then SEE is not corruption: `restore` maps
# those leftover variants straight back to base glyphs, so the page renders as
# ordinary unmasked text and simply never masks anything. Measured: total silent
# non-masking, zero variant leak, exactly 7 of the 14 boundary cases wrong --
# identical in presentation to defining `restore` too early. Assert on masking,
# never on the absence of leaked variants; that assertion passes under sabotage.
@WordChar = [{" ".join(word_chars)} @Init @Fin];

lookup toInit {{ sub @Base by @Init; }} toInit;
lookup markInit {{ ignore sub @WordChar @Base'; sub @Base' lookup toInit; }} markInit;

lookup toFin {{ sub @Base by @Fin; }} toFin;
lookup markFin {{ ignore sub @Base' @WordChar; sub @Base' lookup toFin; }} markFin;

lookup maskLigs {{
{ligs}
}} maskLigs;

# ===========================================================================
# `restore` IS DEFINED LAST. NOT REFERENCED LAST -- DEFINED LAST.
#
# Lookups run in definition order, so by the time `restore` maps the leftover
# .wi/.wf variants back to plain letters, the ligature has already fired and
# GPOS will see nothing but base glyphs -- which is why the kerning of the text
# around a masked word is untouched.
#
# Move this block above maskLigs and there is no error, no crash, no leak and
# no masking: `the dog sat` shapes as `t h e space d o g space s a t`. Nothing
# but an assertion on shaped output catches it. Reordering the *references* in
# the feature block below is harmless. Reordering these definitions is not.
# ===========================================================================
lookup restore {{ sub @Init by @Base; sub @Fin by @Base; }} restore;

feature liga {{ lookup markInit; lookup markFin; lookup maskLigs; lookup restore; }} liga;
"""


def build_demo(pairs: list[dict]) -> tuple[TTFont, dict[str, str]]:
    font = open_source()
    font.cfg["fontTools.ttLib.tables.otBase:USE_HARFBUZZ_REPACKER"] = True
    table = char_to_glyph(font)
    validate(pairs, table)

    glyph_set = font.getGlyphSet()
    glyf, hmtx = font["glyf"], font["hmtx"]
    order = font.getGlyphOrder()[:]

    # word-boundary variants: a.wi / a.wf are single-component composites of a,
    # so they draw identically and carry the same advance.
    for letter in LETTERS:
        for suffix in ("wi", "wf"):
            name = f"{letter}.{suffix}"
            pen = TTGlyphPen(glyph_set)
            pen.addComponent(letter, (1, 0, 0, 1, 0, 0))
            glyf[name] = pen.glyph()
            hmtx[name] = hmtx[letter]
            order.append(name)

    lig_rules = []
    for pair in pairs:
        real, decoy = pair["real"], pair["decoy"]
        name = f"mask.{decoy}"
        pen = TTGlyphPen(glyph_set)
        x = 0
        for char in real:
            pen.addComponent(table[char], (1, 0, 0, 1, x, 0))
            x += hmtx[table[char]][0]
        glyf[name] = pen.glyph()
        # No width gate. The advance IS the real word's natural width, so the
        # surrounding typography is correct by construction rather than bounded.
        hmtx[name] = (x, hmtx[table[real[0]]][1])
        order.append(name)

        middle = " ".join(table[c] for c in decoy[1:-1])
        seq = " ".join(filter(None, [f"{table[decoy[0]]}.wi", middle, f"{table[decoy[-1]]}.wf"]))
        lig_rules.append(f"  sub {seq} by {name};")

    font.setGlyphOrder(order)
    font["maxp"].numGlyphs = len(order)

    # @WordChar: every letter, digit and word-internal punctuation the font can
    # render, by glyph name. Never by literal character.
    word_chars = sorted(
        {
            name
            for char, name in table.items()
            if char.isalpha() or char.isdigit()
        }
        | {table[c] for c in FEA_OPERATORS}
    )
    addOpenTypeFeatures(font, StringIO(fea_source(lig_rules, word_chars)))
    return font, table


# ---------------------------------------------------------------------------
# R-cmap: the alternative. No new glyphs, no GSUB.
# ---------------------------------------------------------------------------

def build_cmap_font() -> TTFont:
    """Point each cipher codepoint at the plain letter's glyph. That is all of it.

    CIPHER is a bijection on the 52 ASCII letters, so every letter codepoint is
    rewritten exactly once and nothing else in the cmap is touched. No glyph is
    added, no GSUB rule exists, and the attack against it is `for cp, name in
    font.getBestCmap().items()` -- five lines, and it works on any language.
    """
    font = open_source()
    # Liberation Sans has three cmap subtables and the two Unicode ones SHARE a
    # single dict object. Iterating naively applies the permutation twice, which
    # yields a different, still-plausible-looking permutation and no error at
    # all -- cmap['q'] came out as 'k' instead of 'a'. Deduplicate by identity.
    seen: set[int] = set()
    for sub in font["cmap"].tables:
        if id(sub.cmap) in seen:
            continue
        seen.add(id(sub.cmap))
        remap = {
            ord(CIPHER[chr(cp)]): name
            for cp, name in sub.cmap.items()
            if chr(cp) in CIPHER
        }
        sub.cmap.update(remap)
    return font


# ---------------------------------------------------------------------------
# name table (must-fix 3)
# ---------------------------------------------------------------------------

def name_id_0(font: TTFont) -> dict:
    return {
        (r.nameID, r.platformID, r.platEncID, r.langID): r.string
        for r in font["name"].names
        if r.nameID == 0
    }


def rename(font: TTFont, family: str) -> None:
    """Rewrite 1/3/4/6, neutralize 7, leave 0 alone.

    Those five IDs are the complete set carrying the Reserved Font Name in
    Liberation Sans -- verified by scan, not assumed. IDs 16/17 do not exist
    (0-14 are present), so there is nothing to rewrite there. ID 0 carries the
    copyright notice, contains no Reserved Font Name, and OFL clause 2 requires
    it to travel with the Modified Version: it is asserted byte-identical.
    """
    postscript = family.replace(" ", "") + "-Regular"
    for record in font["name"].names:
        value = None
        if record.nameID in (1, 3, 4):
            value = family
        elif record.nameID == 6:
            value = postscript
        elif record.nameID == 7:
            value = TRADEMARK
        if value is not None:
            record.string = (
                value.encode("utf-16-be") if record.platformID == 3 else value.encode("latin-1")
            )

    residual = sorted({r.nameID for r in font["name"].names if "liberation" in r.toUnicode().lower()})
    if residual:
        raise BuildError(f"name records still containing 'Liberation': {residual}")


def assert_licence(font: TTFont, original_id0: dict) -> None:
    if name_id_0(font) != original_id0:
        raise BuildError(
            "name ID 0 (copyright) is not byte-identical to the source font. "
            "OFL clause 2 requires the copyright notice to be retained."
        )
    residual = sorted({r.nameID for r in font["name"].names if "liberation" in r.toUnicode().lower()})
    if residual:
        raise BuildError(f"name records still containing 'Liberation': {residual}")


# ---------------------------------------------------------------------------

def shrink(font: TTFont) -> None:
    options = subset.Options()
    options.layout_features = ["*"]   # keep `liga`; the whole mechanism is in it
    options.name_IDs = ["*"]          # keep 0, 7, 13 and 14 -- licence records
    # The subsetter drops Macintosh-platform name records by default (langID 0
    # is not in its default language list). That would silently delete one of
    # the two copies of the copyright notice, and the assertion below is written
    # to notice. Keeping both costs a few hundred bytes before compression.
    options.name_legacy = True
    options.name_languages = ["*"]
    subsetter = subset.Subsetter(options=options)
    subsetter.populate(unicodes=SUBSET_UNICODES)
    subsetter.subset(font)


def save(font: TTFont, path: Path, flavor: str | None = None) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    font.flavor = flavor
    font.save(str(path))
    return path.stat().st_size


def mask_text(text: str, pairs: list[dict]) -> str:
    """real article -> what goes in the DOM. Whole words only."""
    ring = {p["real"]: p["decoy"] for p in pairs}
    return re.sub(r"[A-Za-z]+", lambda m: ring.get(m[0], m[0]), text)


def check_article(body: str, pairs: list[dict]) -> int:
    """The pairs and the prose are one artefact. Check them against each other.

    None of these is hypothetical. A decoy that already occurs in the article
    silently rewrites a word nobody meant to touch, and a real word that only
    ever appears capitalized is a pair that renders nothing at all.
    """
    errors: list[str] = []
    words = re.findall(r"[A-Za-z]+", body)
    lower = {w for w in words if w.islower()}
    capitalized = {w.lower() for w in words if w[:1].isupper()}

    for pair in pairs:
        real, decoy = pair["real"], pair["decoy"]
        if real not in lower:
            errors.append(
                f"real word {real!r} never appears lowercase in the article -- "
                f"the pair is dead weight and its mask glyph would never render"
            )
        if real in capitalized:
            errors.append(
                f"real word {real!r} appears capitalized in the article. v1 is "
                f"lowercase-only, so that occurrence would silently not mask. "
                f"Rewrite the sentence, not the pair."
            )
        if decoy in lower or decoy in capitalized:
            errors.append(
                f"decoy {decoy!r} already occurs in the article as a word of its "
                f"own. After substitution it would render as {real!r}, rewriting "
                f"a sentence nobody asked to change."
            )

    # The substring proof. If the article contains no word that CONTAINS a decoy,
    # the page has nothing on it that demonstrates the word-boundary logic.
    decoys = {p["decoy"] for p in pairs}
    proofs = sorted({w for w in words if w.lower() not in decoys
                     and any(d in w.lower() for d in decoys)})
    if len(proofs) < 2:
        errors.append(
            f"the article contains {len(proofs)} word(s) holding a decoy as a "
            f"substring; at least 2 are needed as the on-page proof that the "
            f"boundary logic works"
        )

    # "an afternoon" -> "an morning". The mechanism does not care, but the whole
    # reason this technique is interesting is that the poisoned text reads as
    # prose; a broken article is a tell in the first sentence a scraper sees.
    errors += article_agreement(mask_text(body, pairs))

    if errors:
        raise BuildError(
            "article/word-pair mismatch:\n%s"
            % "\n".join("  %2d. %s" % (n, e) for n, e in enumerate(errors, 1))
        )
    return len(proofs)


# Written-form exceptions to "vowel letter -> an". Heuristic, and deliberately
# small: it only has to be right about the words this article actually uses.
TAKES_AN = {"hour", "honest", "honour", "honor", "heir"}
TAKES_A = {"university", "unique", "united", "european", "one", "once", "user", "useful"}


def article_agreement(text: str) -> list[str]:
    out = []
    for art, word in re.findall(r"\b([Aa]n?)\s+([A-Za-z]+)", text):
        low = word.lower()
        wants_an = low in TAKES_AN or (low[0] in "aeiou" and low not in TAKES_A)
        got_an = art.lower() == "an"
        if wants_an != got_an:
            out.append(
                f"decoy text reads {art!r} {word!r}; English wants "
                f"{'an' if wants_an else 'a'}. Pick a decoy that starts the same "
                f"way as the real word, or rewrite the sentence so no article "
                f"precedes the masked word."
            )
    return out


def main() -> int:
    # fontTools warns that it cannot subset FontForge's FFTM timestamp table and
    # drops it. That is correct and expected; it is not build output.
    logging.getLogger("fontTools.subset").setLevel(logging.ERROR)

    pairs = json.loads(PAIRS_JSON.read_text())["pairs"]
    original_id0 = name_id_0(open_source())

    # Same source, same subset settings, no mask. Without this the "cost of the
    # technique" is an estimate, and this project has published two wrong
    # headline numbers already.
    BUILD.mkdir(exist_ok=True)

    def baseline_for(family: str | None, path: Path) -> int:
        font = open_source()
        if family is not None:
            rename(font, family)
        shrink(font)
        return save(font, path, flavor="woff2")

    base_bytes = baseline_for("ShieldFont Baseline Sans", BUILD / "baseline.woff2")

    # The SAME typeface, subset identically, with no mask -- shipped so the demo
    # page can set its "what a scraper reads" pane in it. Both panes then differ
    # by exactly one thing, the substitution. Setting that pane in system-ui
    # instead made it read ~9% wider at the same font-size (measured: the string
    # "Hamburgefonstiv" is 1512px in this typeface and 1645px in system-ui at
    # 200px), so the two panes looked like different sizes.
    #
    # A plain font rather than the mask font with ligatures disabled: if a
    # browser ignored that CSS the pane would silently render the decoys as the
    # real words, which is the exact failure class this project keeps finding.
    # This font CANNOT substitute -- it has no mask to switch off.
    plain_bytes = baseline_for("ShieldFont Plain Sans", ASSETS / "shieldfont-plain.woff2")

    # WHAT THE TECHNIQUE COSTS, isolated. Same source, same subset options, and
    # NO rename on either side, so the only difference between this baseline and
    # the un-renamed fonts below is the mechanism itself.
    #
    # This matters more than it looks. WOFF2 is brotli-compressed, so a delta of
    # this size is not a stable quantity: changing only the family-name string --
    # a string with nothing to do with masking -- moves the R-cmap delta anywhere
    # from +16 B to +128 B. That 112 B spread is wider than the R-cmap signal
    # itself. Quote `cmap_cost` as "under ~100 B, inside the noise", never to the
    # byte. `demo_cost` is ~750 B and sits comfortably above the same floor.
    iso_base = baseline_for(None, BUILD / "baseline-unnamed.woff2")

    demo, table = build_demo(pairs)
    rename(demo, DEMO_FAMILY)
    shrink(demo)
    assert_licence(demo, original_id0)
    ttf_bytes = save(demo, ASSETS / "shieldfont-demo.ttf")
    demo_bytes = save(demo, ASSETS / "shieldfont-demo.woff2", flavor="woff2")

    cmap_font = build_cmap_font()
    rename(cmap_font, CMAP_FAMILY)
    shrink(cmap_font)
    assert_licence(cmap_font, original_id0)
    cmap_bytes = save(cmap_font, ASSETS / "shieldfont-cmap.woff2", flavor="woff2")

    # The isolated pair: identical to iso_base except for the mechanism.
    iso_demo_font, _ = build_demo(pairs)
    shrink(iso_demo_font)
    iso_demo = save(iso_demo_font, BUILD / "iso-demo.woff2", flavor="woff2")
    iso_cmap_font = build_cmap_font()
    shrink(iso_cmap_font)
    iso_cmap = save(iso_cmap_font, BUILD / "iso-cmap.woff2", flavor="woff2")

    # ---- Principle 3: assert against the FONT, not against the JSON --------
    recovered = decoder(str(ASSETS / "shieldfont-demo.woff2"))
    expected = {p["decoy"]: p["real"] for p in pairs}
    if recovered != expected:
        missing = {k: v for k, v in expected.items() if recovered.get(k) != v}
        extra = {k: v for k, v in recovered.items() if k not in expected}
        raise BuildError(
            "unmask(font) does not reproduce data/word_pairs.json.\n"
            f"  wrong or missing: {missing}\n  unexpected: {extra}"
        )

    page_warning = ""
    proofs = 0
    if ARTICLE.exists():
        body = ARTICLE.read_text().split("\n---\n", 1)[-1].strip()
        proofs = check_article(body, pairs)
        decoy = mask_text(body, pairs)
        (BUILD / "article.real.txt").write_text(body + "\n")
        (BUILD / "article.decoy.txt").write_text(decoy + "\n")
        (BUILD / "article.decoy.html").write_text(
            "<article>\n"
            + "\n".join(f"  <p>{' '.join(p.split())}</p>"
                        for p in decoy.split("\n\n") if p.strip())
            + "\n</article>\n"
        )

        # The page and the font have to agree or the demo lies: the <article>
        # must hold exactly the decoy text this font masks. Warned here so it
        # surfaces the second it drifts; asserted hard in the gate.
        page = ROOT / "site" / "index.html"
        if page.exists():
            in_page = " ".join(
                re.sub(r"<[^>]+>", " ",
                       "".join(re.findall(r"<article[^>]*>(.*?)</article>",
                                          page.read_text(), re.S))).split()
            )
            if in_page != " ".join(decoy.split()):
                page_warning = (
                    "site/index.html <article> does not match the decoy text this "
                    "font masks. Regenerate it from build/article.decoy.html."
                )

    sizes = {
        "pairs": len(pairs),
        "glyphs_subset": demo["maxp"].numGlyphs,
        "post_format": demo["post"].formatType,
        "glyph_names_stripped": demo["post"].formatType == 3.0,
        "baseline_subset_woff2": base_bytes,
        "plain_shipped_woff2": plain_bytes,
        "demo_ttf": ttf_bytes,
        "demo_woff2": demo_bytes,
        "cmap_woff2": cmap_bytes,
        # The isolated cost of each mechanism: same source, same subset, no
        # rename on either side. See the comment above `iso_base`. `cmap_cost`
        # is INSIDE the compression noise floor -- do not quote it to the byte.
        "isolated_baseline_woff2": iso_base,
        "demo_cost": iso_demo - iso_base,
        "cmap_cost": iso_cmap - iso_base,
        "cost_noise_floor": 112,   # measured spread across five family names
        # Raw differences between the shipped files, which also carry the
        # difference between three family-name strings. NOT the technique cost.
        "demo_over_baseline_file": demo_bytes - base_bytes,
        "cmap_over_baseline_file": cmap_bytes - base_bytes,
        "subset_unicodes": len(SUBSET_UNICODES),
    }
    (BUILD / "sizes.json").write_text(json.dumps(sizes, indent=2) + "\n")

    print(f"pairs accepted        {len(pairs)}")
    print(f"glyphs (subset)       {demo['maxp'].numGlyphs}")
    print(f"post table format     {demo['post'].formatType}"
          f"  ({'names kept' if demo['post'].formatType != 3.0 else 'glyph names STRIPPED'})")
    print(f"baseline WOFF2        {base_bytes:,} B   (same subset, no mask)")
    print(f"demo TTF              {ttf_bytes:,} B   {ASSETS / 'shieldfont-demo.ttf'}")
    print(f"demo WOFF2            {demo_bytes:,} B")
    print(f"cmap WOFF2            {cmap_bytes:,} B")
    print(f"technique cost        C-lig {iso_demo - iso_base:+,} B for {len(pairs)} pairs"
          f"  |  R-cmap {iso_cmap - iso_base:+,} B, unbounded vocabulary")
    print(f"                      isolated against a {iso_base:,} B no-mask baseline; "
          f"neither side renamed.")
    print(f"                      brotli noise floor is ~112 B, so the R-cmap "
          f"figure is 'under ~100 B', not exact.")
    print(f"unmask round-trip     OK ({len(recovered)} pairs recovered from the font)")
    if proofs:
        print(f"article proof words   {proofs} (words containing a decoy that must NOT mask)")
    print(f"sizes written to      {BUILD / 'sizes.json'}")
    if page_warning:
        print(f"\nWARNING: {page_warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BuildError as exc:
        print(f"\nBUILD FAILED\n{exc}\n", file=sys.stderr)
        sys.exit(1)
