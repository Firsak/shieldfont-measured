"""Tier 1 -- the per-commit gate. Offline, no browsers, ~1 s.

    make gate            # uv run pytest -q

Nothing here talks to a browser. The browser gate (`tests/browser_gate.py`)
already established that Chrome and Firefox agree with uharfbuzz on all 23
boundary cases for both shipped fonts; this file is what runs on every commit
to catch a regression before it gets that far.

The two SABOTAGE tests are the point of the file, not decoration. Both failure
modes compile clean, raise nothing, and produce a font that loads. Only an
assertion on shaped output catches either of them:

  * `restore` defined before the mask lookup -> no error, no crash, no leak,
    and no masking at all. This has bitten the project three times.
  * `@WordChar` without `@Init`/`@Fin` -> the boundary logic stops recognising
    glyphs the feature itself just substituted.

Each sabotage test asserts that its own mutation actually changed the feature
file before building. A sabotage test that silently stopped sabotaging anything
would otherwise pass forever.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import string
import sys
import tempfile
from pathlib import Path

import pytest
import uharfbuzz as hb
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables import otTables

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_font as bf                                   # noqa: E402
from unmask import decoder                                # noqa: E402

logging.getLogger("fontTools.subset").setLevel(logging.ERROR)
logging.getLogger("fontTools.ttLib.tables.otBase").setLevel(logging.ERROR)

VOLUME_N = 2_000
ALPHABET = "abcdeghijklmnopqrstuvwxyz"      # 25 letters, no 'f' -> no 'ff'

# The boundary cases, as (DOM text, what the reader must see, what it pins down).
#
# This is the UNION of two independently written case lists -- the 14 used by the
# browser gate and the 16 in the round-1 verification harness. Neither was a
# superset of the other: one had the non-ASCII and uppercase boundaries, the
# other had possessives, plurals, quotes and two adjacent decoys. 23 after
# dedup. Assertions are on the RENDERED STRING, never on width: a leaked
# word-boundary variant draws identically to the letter it replaces, so a width
# check cannot see one, and `render()` reports it as <UNRESOLVED:gid>.
#
# Three pairs are exercised: art->skill, bit->week, age->gap.
CASES = [
    ("art",         "skill",         "bare word at end of input, no terminator"),
    ("the art sat", "the skill sat", "mid-sentence between two spaces"),
    ("art.",        "skill.",        "before a period"),
    ("art,",        "skill,",        "before a comma"),
    ("an art",      "an skill",      "end of buffer after a space"),
    ("art is",      "skill is",      "start of buffer"),
    ("a art, here", "a skill, here", "mid-sentence before a comma"),
    ("(art)",       "(skill)",       "inside parentheses"),
    ('"art"',       '"skill"',       "inside double quotes"),
    ("art art",     "skill skill",   "the same decoy twice"),
    ("art bit",     "skill week",    "two DIFFERENT decoys adjacent"),
    ("bit",         "week",          "a second pair alone"),
    ("artful",      "artful",        "decoy at the START of a longer word"),
    ("start",       "start",         "decoy at the END of a longer word"),
    ("starting",    "starting",      "decoy inside a suffixed word"),
    ("habit",       "habit",         "second decoy inside a word"),
    ("courage",     "courage",       "third decoy inside a word"),
    ("arts",        "arts",          "plural of the decoy"),
    ("art's",       "art's",         "apostrophe suffix"),
    ("art-house",   "art-house",     "hyphen is a word character"),
    ("ART",         "ART",           "uppercase does not fire -- v1 is lowercase-only"),
    ("éart",        "éart",          "non-ASCII letter before"),
    ("arté",        "arté",          "non-ASCII letter after"),
]
# Cases where the mask must fire. Sabotage has to break all of them.
MASKING_CASES = [c for c in CASES if c[0] != c[1]]

# Unmasked words carrying Liberation Sans kerning pairs. Ta = -227 u = -11.08% em.
KERN_WORDS = {"Yak": 3377, "Two": 3756, "Task": 4211, "AVenue": 7023}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def synth(i: int) -> dict:
    s, n = "", i
    for _ in range(4):
        s = ALPHABET[n % 25] + s
        n //= 25
    return {"real": "qq" + s, "decoy": "zz" + s}


def hb_font(font: TTFont) -> hb.Font:
    buf = io.BytesIO()
    flavor, font.flavor = font.flavor, None
    font.save(buf)
    font.flavor = flavor
    return hb.Font(hb.Face(buf.getvalue()))


def shape(f: hb.Font, text: str) -> tuple[int, int, list[int]]:
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(f, buf)
    return (sum(p.x_advance for p in buf.glyph_positions),
            len(buf.glyph_infos),
            [g.codepoint for g in buf.glyph_infos])


def variant_gids(font: TTFont) -> set[int]:
    """Word-boundary variants, found structurally -- glyph names are stripped.

    `a.wi` is a one-component composite of `a` with an identical advance, so a
    leaked variant is invisible to any width comparison. Mask glyphs have two
    or more components; accented Latin-1 glyphs are composites but are in the
    cmap.
    """
    glyf, mapped = font["glyf"], set(font.getBestCmap().values())
    return {gid for gid, name in enumerate(font.getGlyphOrder())
            if name not in mapped
            and glyf[name].isComposite() and len(glyf[name].components) == 1}


def renderer(font: TTFont):
    """Reconstruct what a reader SEES from shaped glyph ids.

    A mask glyph is a composite of >1 component with no cmap entry, and its
    components are the letters of the real word -- which is the whole thesis:
    the outlines have to come from somewhere. Anything that resolves to neither
    a character nor a mask comes back as <UNRESOLVED:gid>, which is how a leaked
    `.wi`/`.wf` variant shows up. It cannot show up in a width comparison,
    because a variant draws exactly like the letter it replaces.
    """
    glyf = font["glyf"]
    gid = {n: i for i, n in enumerate(font.getGlyphOrder())}
    char = {gid[n]: chr(c) for c, n in font.getBestCmap().items()}
    mask = {}
    for name in font.getGlyphOrder():
        glyph = glyf[name]
        if glyph.isComposite() and gid[name] not in char and len(glyph.components) > 1:
            try:
                mask[gid[name]] = "".join(char[gid[c.glyphName]] for c in glyph.components)
            except KeyError:
                pass
    hbf = hb_font(font)

    def render(text: str) -> str:
        return "".join(
            mask.get(g) or char.get(g) or f"<UNRESOLVED:{g}>"
            for g in shape(hbf, text)[2]
        )
    return render


def build(pairs: list[dict], fea_hook=None) -> TTFont:
    """Build + rename + shrink, optionally mutating the feature file first."""
    original = bf.fea_source
    if fea_hook is not None:
        bf.fea_source = lambda *a, **k: fea_hook(original(*a, **k))
    try:
        font, _ = bf.build_demo(pairs)
    finally:
        bf.fea_source = original
    bf.rename(font, bf.DEMO_FAMILY)
    bf.shrink(font)
    return font


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def pairs() -> list[dict]:
    return json.loads(bf.PAIRS_JSON.read_text())["pairs"]


@pytest.fixture(scope="session")
def baseline() -> TTFont:
    """Same subset path, no mask. The reference for 'did the mask fire?'."""
    font = bf.open_source()
    bf.rename(font, bf.DEMO_FAMILY)
    bf.shrink(font)
    return font


@pytest.fixture(scope="session")
def demo(pairs) -> TTFont:
    return build(pairs)


@pytest.fixture(scope="session")
def shipped() -> TTFont:
    path = bf.ASSETS / "shieldfont-demo.woff2"
    if not path.exists():
        pytest.skip("run `make build` first")
    return TTFont(str(path))


# ---------------------------------------------------------------------------
# 1. the 14 boundary assertions
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected,why", CASES)
def test_boundary(demo, text, expected, why):
    assert renderer(demo)(text) == expected, why


@pytest.mark.parametrize("text,expected,why", CASES)
def test_boundary_on_the_shipped_file(shipped, text, expected, why):
    """The same cases against the artefact on disk, not the in-memory build."""
    assert renderer(shipped)(text) == expected, why


def test_no_variant_leak(demo):
    """`render()` reports a leaked variant as <UNRESOLVED:gid>; the assertions
    above would already catch it. This one names the failure explicitly."""
    variants = variant_gids(demo)
    assert len(variants) == 52, f"expected 26 .wi + 26 .wf, found {len(variants)}"
    render = renderer(demo)
    leaked = {t: render(t) for t, _, _ in CASES if "<UNRESOLVED" in render(t)}
    assert not leaked, f"word-boundary variants reached output: {leaked}"


# ---------------------------------------------------------------------------
# 2. the two sabotage tests
# ---------------------------------------------------------------------------

def drop_init_fin(fea: str) -> str:
    """@WordChar loses @Init/@Fin -- risk (2) in the handoff."""
    out = re.sub(r"(@WordChar = \[[^\]]*?) @Init @Fin\]", r"\1]", fea)
    assert out != fea, "sabotage vacuous: @WordChar no longer lists @Init @Fin"
    return out


def restore_first(fea: str) -> str:
    """`restore` DEFINED before the mask lookup -- the silent-failure landmine."""
    m = re.search(r"lookup restore \{.*?\} restore;\n", fea, re.S)
    assert m, "sabotage vacuous: no `lookup restore` definition found"
    block = m.group(0)
    out = fea.replace(block, "").replace("lookup maskLigs {", block + "\nlookup maskLigs {")
    assert out != fea and out.index("lookup restore") < out.index("lookup maskLigs"), \
        "sabotage vacuous: restore was not moved before maskLigs"
    return out


# Both sabotages MUST be caught by a POSITIVE assertion that specific words
# still mask. Asserting "no variants leak" would pass under either sabotage --
# `restore` maps every leftover variant back to its base glyph whether or not
# the ligature fired, so a sabotaged font leaks nothing and looks pristine.
# A leak-based gate would be green and prove nothing.

@pytest.mark.parametrize("hook,label", [
    (drop_init_fin, "@WordChar without @Init/@Fin"),
    (restore_first, "`restore` DEFINED before the mask lookup"),
])
def test_sabotage_is_total_silent_non_masking(pairs, hook, label):
    """Both landmines: no error, no crash, no leak -- and no masking.

    Neither raises. Neither leaks. The ONLY observable symptom is that words
    which must mask no longer do, so that is what is asserted.
    """
    broken = build(pairs, fea_hook=hook)                   # no exception expected
    render = renderer(broken)

    still_masking = [t for t, exp, _ in MASKING_CASES if render(t) == exp]
    assert not still_masking, \
        f"{label}: expected TOTAL non-masking, but {still_masking} still mask"

    # every masking case now renders as its own plaintext -- the silent failure
    plaintext = [t for t, _, _ in MASKING_CASES if render(t) != t]
    assert not plaintext, f"{label}: expected plaintext passthrough, got {plaintext}"

    # ...and nothing leaks, which is exactly why a leak assertion is useless here
    assert not [t for t, _, _ in CASES if "<UNRESOLVED" in render(t)], \
        f"{label}: unexpectedly leaked -- assertion design assumed it would not"


@pytest.mark.parametrize("hook,label", [
    (drop_init_fin, "@WordChar without @Init/@Fin"),
    (restore_first, "`restore` DEFINED before the mask lookup"),
])
def test_sabotage_assertions_actually_fail(pairs, demo, hook, label):
    """Non-vacuity, both directions.

    A sabotage test nobody has watched fail is not a test. This runs the REAL
    boundary assertion -- the same one `test_boundary` uses -- against the
    sabotaged font and requires it to fail on every masking case, then against
    the correct font and requires it to pass.
    """
    broken = renderer(build(pairs, fea_hook=hook))
    good = renderer(demo)
    broke = [t for t, exp, _ in MASKING_CASES if broken(t) != exp]
    held = [t for t, exp, _ in MASKING_CASES if good(t) == exp]
    assert len(broke) == len(MASKING_CASES), \
        f"{label}: only {len(broke)}/{len(MASKING_CASES)} masking cases broke"
    assert len(held) == len(MASKING_CASES), \
        f"control failed: the CORRECT build only passes {len(held)}/{len(MASKING_CASES)}"


def test_sabotage_hooks_refuse_to_be_no_ops():
    """If a refactor renamed a lookup, the regexes above would quietly match
    nothing and both sabotage tests would pass against an UNsabotaged font."""
    fea = bf.fea_source(["  sub a.wi r t.wf by mask.art;"], ["a", "b"])
    for hook in (drop_init_fin, restore_first):
        assert hook(fea) != fea
    with pytest.raises(AssertionError):
        drop_init_fin("@WordChar = [a b];")
    with pytest.raises(AssertionError):
        restore_first("lookup maskLigs { sub a by b; } maskLigs;")


# ---------------------------------------------------------------------------
# 3. volume -- a 3-pair spike cannot catch a build-time scaling wall
# ---------------------------------------------------------------------------

def test_volume_builds_and_still_shapes(pairs):
    """Option B passed every shaping assertion and died at n=1,500 with
    `FeatureLibError: 'OTTableWriter' object has no attribute 'repeatIndex'`.
    Nothing below n=1,500 would have caught it."""
    font = build(pairs + [synth(i) for i in range(VOLUME_N - len(pairs))])
    render = renderer(font)
    bad = [(t, render(t)) for t, exp, _ in CASES if render(t) != exp]
    assert not bad, f"n={VOLUME_N} builds but shapes wrongly: {bad}"


def test_unmask_survives_extension_lookups(shipped, pairs):
    """The attack must not stop working when the ligature table gets big.

    Past roughly 64 KB of GSUB, fontTools promotes the LookupType 4 ligature
    lookup to a LookupType 7 Extension wrapping it. `getattr(st, "ligatures")`
    then returns nothing and the decoder recovers ZERO rules -- no error, no
    crash, an empty dict. Measured: the n=62,000 build has one type-7 lookup
    with 16 subtables, and the pre-fix decoder returned {} for it while
    reporting success. This wraps the shipped font's ligature lookup the same
    way so the code path is covered without a seven-minute build.
    """
    font = TTFont(str(bf.ASSETS / "shieldfont-demo.woff2"))
    wrapped = 0
    for lookup in font["GSUB"].table.LookupList.Lookup:
        if lookup.LookupType == 4:
            subtables = []
            for st in lookup.SubTable:
                ext = otTables.ExtensionSubst()
                ext.Format, ext.ExtSubTable, ext.ExtensionLookupType = 1, st, 4
                subtables.append(ext)
            lookup.SubTable, lookup.LookupType = subtables, 7
            wrapped += len(subtables)
    assert wrapped, "no LookupType 4 found to wrap -- the test would be vacuous"

    with tempfile.NamedTemporaryFile(suffix=".ttf", delete=False) as tmp:
        path = tmp.name
    try:
        font.flavor = None
        font.save(path)
        assert 7 in [lk.LookupType for lk in TTFont(path)["GSUB"].table.LookupList.Lookup]
        assert decoder(path) == {p["decoy"]: p["real"] for p in pairs}
    finally:
        os.unlink(path)


def test_build_is_byte_reproducible(pairs):
    """Scoped claim: same machine, same uv.lock, `recalcTimestamp=False`.

    Not a general reproducible-build guarantee (deferred item 9) -- it is the
    one property the published byte counts need in order to be checkable by a
    reader on this machine.
    """
    digests = []
    for _ in range(2):
        font = build(pairs)
        with tempfile.NamedTemporaryFile(suffix=".woff2", delete=False) as tmp:
            path = tmp.name
        try:
            font.flavor = "woff2"
            font.save(path)
            digests.append(hashlib.sha256(Path(path).read_bytes()).hexdigest())
        finally:
            os.unlink(path)
    assert digests[0] == digests[1], "two identical builds differ byte-for-byte"


# ---------------------------------------------------------------------------
# 4. the four rejection classes -- every one loud, none silently absent
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("pair,fragment", [
    ({"real": "skill", "decoy": "a"},         "single-letter"),
    ({"real": "skill", "decoy": "don't"},     "FEA operator"),
    ({"real": "skill", "decoy": "long-run"},  "FEA operator"),
    ({"real": "skill", "decoy": "Note"},      "lowercase"),
    ({"real": "Skill", "decoy": "note"},      "lowercase"),
    ({"real": "offer", "decoy": "note"},      "ff"),
])
def test_validator_rejects(pair, fragment):
    table = bf.char_to_glyph(bf.open_source())
    with pytest.raises(bf.BuildError) as exc:
        bf.validate([pair], table)
    assert fragment in str(exc.value), \
        f"rejected, but not for the stated reason: {exc.value}"


def test_validator_accepts_the_shipped_pairs(pairs):
    bf.validate(pairs, bf.char_to_glyph(bf.open_source()))


def test_single_letter_real_word_is_allowed():
    """The asymmetry. A one-glyph DECOY can never match a two-glyph ligature;
    a one-letter REAL word is composited and is fine."""
    bf.validate([{"real": "i", "decoy": "note"}], bf.char_to_glyph(bf.open_source()))


# ---------------------------------------------------------------------------
# 5. kerning -- TWO assertions, because the first does not cover the second
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("word,expected", KERN_WORDS.items())
def test_kerning_surrounding_text_undamaged(demo, word, expected):
    """UNMASKED words either side of a mask must keep their GPOS kerning.
    `restore` runs last, so GPOS only ever sees base glyphs."""
    assert shape(hb_font(demo), word)[0] == expected


def test_kerning_composite_internals(demo, baseline, pairs):
    """The -11.08% em defect lives HERE, and the assertion above does not
    reach it. A mask glyph lays its components at natural advances with no
    GPOS, so its width must equal the real word's SHAPED width."""
    d, b = hb_font(demo), hb_font(baseline)
    wrong = {}
    for pair in pairs:
        got, want = shape(d, pair["decoy"])[0], shape(b, pair["real"])[0]
        if got != want:
            wrong[pair["real"]] = f"mask {got} u vs real {want} u ({(got - want) / 2048:+.2%} em)"
    assert not wrong, wrong


def test_kerning_assertion_two_would_catch_a_kerning_pair(baseline):
    """Non-vacuity for the assertion above: prove the defect it guards is real.
    `Ta` kerns -227 u in Liberation Sans, so a composite of T + a is 227 u
    wider than the shaped word -- which is why `real` may not contain one."""
    b = hb_font(baseline)
    shaped = shape(b, "Ta")[0]
    natural = sum(shape(b, c)[0] for c in "Ta")
    assert natural - shaped == 227
    assert (natural - shaped) / 2048 == pytest.approx(0.1108, abs=0.0001)


# ---------------------------------------------------------------------------
# 6. Principle 3 -- assert against the FONT, not the JSON
# ---------------------------------------------------------------------------

def test_unmask_round_trip(pairs):
    path = bf.ASSETS / "shieldfont-demo.woff2"
    if not path.exists():
        pytest.skip("run `make build` first")
    assert decoder(str(path)) == {p["decoy"]: p["real"] for p in pairs}


def test_unmask_works_without_glyph_names(shipped):
    """The attack does not depend on readable glyph names -- the shipped font
    has none. A mask glyph must CONTAIN the word it hides in order to draw it."""
    assert shipped["post"].formatType == 3.0, "glyph names are still in the font"
    assert decoder(str(bf.ASSETS / "shieldfont-demo.woff2"))


# ---------------------------------------------------------------------------
# 7. name table (must-fix 3) and licence hygiene
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["shieldfont-demo.woff2", "shieldfont-cmap.woff2"])
def test_name_table_scope(name):
    path = bf.ASSETS / name
    if not path.exists():
        pytest.skip("run `make build` first")
    font = TTFont(str(path))
    records = {r.nameID: r.toUnicode() for r in font["name"].names}

    for nid in (1, 3, 4, 6):
        assert "ShieldFont" in records[nid], f"name ID {nid} = {records[nid]!r}"
    assert records[7] == bf.TRADEMARK
    assert "Liberation" not in records[7]

    source_id0 = {k: v for k, v in bf.name_id_0(bf.open_source()).items()}
    assert bf.name_id_0(font) == source_id0, "name ID 0 must be byte-identical"
    assert "Liberation" not in records[0] and "Google" in records[0]

    assert 16 not in records and 17 not in records


def reserved_name_hits(path: Path) -> list[str]:
    """`strings font | grep -i liberation`, but done so it works on WOFF2.

    A raw byte scan of a WOFF2 is close to vacuous -- the tables are brotli
    compressed, so a Reserved Font Name sitting in the name table would not
    appear as bytes either way. Decompress first, then scan every table, in
    both of the encodings a name record can use.
    """
    font = TTFont(str(path))
    hits = []
    for tag in font.keys():
        if tag == "GlyphOrder":
            continue
        blob = font.getTableData(tag)
        for encoded in (b"liberation", "liberation".encode("utf-16-be")):
            if encoded in blob.lower():
                hits.append(tag)
                break
    return hits


@pytest.mark.parametrize("name", ["shieldfont-demo.woff2", "shieldfont-cmap.woff2",
                                  "shieldfont-demo.ttf"])
def test_no_reserved_font_name_anywhere_in_the_binary(name):
    path = bf.ASSETS / name
    if not path.exists():
        pytest.skip("run `make build` first")
    assert reserved_name_hits(path) == [], \
        f"{name} still carries the Reserved Font Name in {reserved_name_hits(path)}"


def test_reserved_name_scan_is_not_vacuous():
    """Positive control. The source font MUST trip the scan above, or the scan
    proves nothing about the fonts that ship."""
    hits = reserved_name_hits(ROOT / "vendor" / "LiberationSans-Regular.ttf")
    assert "name" in hits, f"the scan cannot even find it in the source font: {hits}"


def test_ofl_ships_beside_the_fonts():
    """OFL clause 2: the licence must accompany the font. `vendor/` is not served."""
    assert (ROOT / "site" / "OFL.txt").exists()


# ---------------------------------------------------------------------------
# 8. R-cmap
# ---------------------------------------------------------------------------

def test_cmap_font_is_a_pure_remap(baseline):
    """No glyphs added, no GSUB rules, every character still one glyph."""
    path = bf.ASSETS / "shieldfont-cmap.woff2"
    if not path.exists():
        pytest.skip("run `make build` first")
    font = TTFont(str(path))
    assert len(font.getGlyphOrder()) == len(baseline.getGlyphOrder())
    c, b = hb_font(font), hb_font(baseline)
    for text, _, _ in CASES:
        cipher = "".join(bf.CIPHER.get(ch, ch) for ch in text)
        assert shape(c, cipher)[1] == shape(b, text)[1], f"glyph count changed for {text!r}"


def test_cmap_permutation_is_a_bijection():
    letters = set(string.ascii_letters)
    assert set(bf.CIPHER) == letters
    assert set(bf.CIPHER.values()) == letters


def test_cmap_font_renders_the_real_word(baseline):
    """DOM text is the cipher; what renders is the plaintext."""
    path = bf.ASSETS / "shieldfont-cmap.woff2"
    if not path.exists():
        pytest.skip("run `make build` first")
    c, b = hb_font(TTFont(str(path))), hb_font(baseline)
    for word in ("skill", "week", "dog"):
        cipher = "".join(bf.CIPHER[ch] for ch in word)
        assert shape(c, cipher)[0] == shape(b, word)[0]
