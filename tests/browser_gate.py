#!/usr/bin/env python3
"""P3.0 -- the browser gate. Run this BEFORE writing any page markup.

    uv run python tests/browser_gate.py

Confirms, in real Chrome and real Firefox, against BOTH shipped fonts:

  1. all 23 boundary cases shape exactly as uharfbuzz says they do;
  2. `letter-spacing: 1px` SUPPRESSES the C-lig ligature while
     `document.fonts.load()` resolves normally -- the WCAG 2.1 SC 1.4.12
     finding -- and the R-cmap font is immune to the same adjustment;
  3. font fallback is driven by cmap coverage, never by OpenType feature
     availability, with a control that proves the harness can see fallthrough.

READOUT MECHANISM. Firefox has no `--dump-dom`. So neither engine uses it: the
probe page measures itself with getBoundingClientRect() and POSTs a JSON blob
back to a local HTTP server on an ephemeral port. Both engines report through
the identical path, which is the only reason their numbers are comparable.

Chrome exits by itself (--dump-dom + --virtual-time-budget). Firefox does not;
its exit path is the subprocess timeout, after the POST has already landed.
"""
from __future__ import annotations

import http.server
import io
import json
import os
import shutil
import socketserver
import string
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import uharfbuzz as hb
from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "site" / "assets"
DEMO = ASSETS / "shieldfont-demo.woff2"
CMAP = ASSETS / "shieldfont-cmap.woff2"
BASELINE = ROOT / "build" / "baseline.woff2"     # same subset path, no mask
SRC = ROOT / "vendor" / "LiberationSans-Regular.ttf"
NOTES = ROOT / "docs" / "notes" / "browser-gate.md"

UPEM = 2048
FONT_PX = 100                # 1 CSS px == 20.48 font units at this size
TOL = 12                     # units; ~0.6 px. Every real difference here is >200 u.

# The three pairs the 23 cases exercise, from data/word_pairs.json.
DECOY1, REAL1 = "art", "skill"      # 'art' also sits inside 'start'/'starting'
DECOY2, REAL2 = "bit", "week"       # 'bit' also sits inside 'habit'
DECOY3, REAL3 = "age", "gap"        # 'age' also sits inside 'courage'

# (DOM text, what the reader must see, what the case pins down).
# The UNION of the two independently written case lists on this project -- the
# 14 here and the 16 in the round-1 verification harness. Neither contained the
# other. 23 after dedup, and the offline gate asserts the identical list.
CASES: list[tuple[str, str, str]] = [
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
N_CASES = len(CASES)

CIPHER = dict(zip(string.ascii_lowercase, "qwertyuiopasdfghjklzxcvbnm"))
CIPHER.update({k.upper(): v.upper() for k, v in list(CIPHER.items())})


def encipher(text: str) -> str:
    """Plain text -> what goes in the DOM for the R-cmap font."""
    return "".join(CIPHER.get(c, c) for c in text)


# ---------------------------------------------------------------------------
# uharfbuzz reference
# ---------------------------------------------------------------------------

def hb_font(path: Path) -> hb.Font:
    """hb.Face cannot read WOFF2, so round-trip through fontTools to TTF bytes."""
    font = TTFont(str(path))
    font.flavor = None
    buf = io.BytesIO()
    font.save(buf)
    return hb.Font(hb.Face(buf.getvalue()))


def shape(font: hb.Font, text: str) -> tuple[int, int]:
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf)
    return sum(p.x_advance for p in buf.glyph_positions), len(buf.glyph_infos)


def renderer(path: Path):
    """What a reader SEES, reconstructed from shaped glyph ids.

    The browser can only report widths, so the browser-vs-uharfbuzz comparison
    below is a width comparison. That alone would be satisfied by two engines
    agreeing on the same WRONG glyphs, so uharfbuzz is first checked against the
    rendered string -- the mask glyph's components spell the real word, which is
    the whole thesis. A leaked variant surfaces as <UNRESOLVED:gid>.
    """
    font = TTFont(str(path))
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
    hbf = hb_font(path)

    def render(text: str) -> str:
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(hbf, buf)
        return "".join(mask.get(g.codepoint) or char.get(g.codepoint)
                       or f"<UNRESOLVED:{g.codepoint}>" for g in buf.glyph_infos)
    return render


# ---------------------------------------------------------------------------
# the three shards (deferred item 13 -- answered, not built)
# ---------------------------------------------------------------------------

def make_shards(web: Path) -> None:
    """ShardA: no mask, full a-z. ShardB: the shipped demo font.
    ShardMissing: deliberately lacks the decoy's codepoints, so the harness has
    something it MUST fall through on. Without that control a 'no fallthrough'
    result is indistinguishable from a broken harness.
    """
    shutil.copy(BASELINE, web / "shardA.woff2")
    shutil.copy(DEMO, web / "shardB.woff2")

    missing = TTFont(SRC, recalcTimestamp=False)
    options = subset.Options()
    options.layout_features = ["*"]
    options.notdef_outline = True
    subsetter = subset.Subsetter(options=options)
    keep = "".join(sorted(set(string.ascii_lowercase + " .,") - set(DECOY1)))
    subsetter.populate(text=keep)
    subsetter.subset(missing)
    missing.flavor = "woff2"
    missing.save(str(web / "shardMissing.woff2"))

    cmap_missing = TTFont(str(web / "shardMissing.woff2")).getBestCmap()
    covered = [c for c in DECOY1 if ord(c) in cmap_missing]
    if covered:
        raise SystemExit(
            f"harness broken: ShardMissing still covers {covered}; the "
            f"fallthrough control would be vacuous"
        )


# ---------------------------------------------------------------------------
# the probe page
# ---------------------------------------------------------------------------

def build_page(web: Path) -> None:
    spans = []
    for i, (text, _, _) in enumerate(CASES):
        esc = text.replace("&", "&amp;").replace("<", "&lt;")
        spans.append(f'<s id="d{i}" style="font-family:Demo">{esc}</s>')
        esc_c = encipher(text).replace("&", "&amp;").replace("<", "&lt;")
        spans.append(f'<s id="k{i}" style="font-family:Cmap">{esc_c}</s>')

    page = """<!doctype html><meta charset=utf-8><title>shieldfont browser gate</title><style>
@font-face{font-family:Demo;src:url(/shieldfont-demo.woff2) format("woff2")}
@font-face{font-family:Cmap;src:url(/shieldfont-cmap.woff2) format("woff2")}
@font-face{font-family:ShardA;src:url(/shardA.woff2) format("woff2")}
@font-face{font-family:ShardB;src:url(/shardB.woff2) format("woff2")}
@font-face{font-family:ShardMissing;src:url(/shardMissing.woff2) format("woff2")}
s{font-size:%dpx;text-decoration:none;display:inline-block;white-space:pre;letter-spacing:normal}
</style>
<div>
<s id=onlyA style="font-family:ShardA">%s</s>
<s id=onlyB style="font-family:ShardB">%s</s>
<s id=AthenB style="font-family:ShardA,ShardB">%s</s>
<s id=BthenA style="font-family:ShardB,ShardA">%s</s>
<s id=MissingThenB style="font-family:ShardMissing,ShardB">%s</s>

<s id=ligZero   style="font-family:Demo;letter-spacing:0">%s</s>
<s id=ligNormal style="font-family:Demo;letter-spacing:normal">%s</s>
<s id=ligOne    style="font-family:Demo;letter-spacing:1px">%s</s>
<s id=ligWcag   style="font-family:Demo;letter-spacing:0.12em">%s</s>
<s id=cmapZero   style="font-family:Cmap;letter-spacing:0">%s</s>
<s id=cmapNormal style="font-family:Cmap;letter-spacing:normal">%s</s>
<s id=cmapOne    style="font-family:Cmap;letter-spacing:1px">%s</s>
<s id=cmapWcag   style="font-family:Cmap;letter-spacing:0.12em">%s</s>
%s
</div>
<script>
(async()=>{
 const names=['Demo','Cmap','ShardA','ShardB','ShardMissing'];
 const loaded={};
 for(const n of names){
   try{ const f=await document.fonts.load('%dpx '+n); loaded[n]=f.length>0; }
   catch(e){ loaded[n]='ERROR:'+e.message; }
 }
 try{ await document.fonts.ready; }catch(e){}
 await new Promise(r=>setTimeout(r,400));
 const o={};
 document.querySelectorAll('s').forEach(e=>{o[e.id]=e.getBoundingClientRect().width});
 o.__ua=navigator.userAgent;
 o.__fontsLoaded=loaded;
 await fetch('/result',{method:'POST',body:JSON.stringify(o)});
 document.title='DONE';
})();
</script>""" % (
        FONT_PX,
        DECOY1, DECOY1, DECOY1, DECOY1, DECOY1,
        DECOY1, DECOY1, DECOY1, DECOY1,
        encipher(REAL1), encipher(REAL1), encipher(REAL1), encipher(REAL1),
        "\n".join(spans),
        FONT_PX,
    )
    (web / "gate.html").write_text(page, encoding="utf-8")


# ---------------------------------------------------------------------------
# drive the two engines
# ---------------------------------------------------------------------------

RESULTS: dict[str, dict] = {}


class Handler(http.server.SimpleHTTPRequestHandler):
    directory_override = ""

    def __init__(self, *a, **k):
        super().__init__(*a, directory=self.directory_override, **k)

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers["Content-Length"])
        RESULTS[self.server.tag] = json.loads(self.rfile.read(n).decode())
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")


def run_browsers(web: Path) -> str:
    Handler.directory_override = str(web)
    srv = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    srv.tag = "?"
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/gate.html"

    srv.tag = "chrome"
    try:
        subprocess.run(
            ["google-chrome", "--headless", "--no-sandbox", "--disable-gpu",
             "--virtual-time-budget=9000", "--user-data-dir=" + tempfile.mkdtemp(),
             "--dump-dom", url],
            timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        pass

    # Firefox: no --dump-dom, and it will not exit on its own. The POST has
    # already landed by the time the timeout fires.
    srv.tag = "firefox"
    profile = tempfile.mkdtemp()
    subprocess.run(["firefox", "-CreateProfile", f"gate {profile}"],
                   capture_output=True, timeout=90)
    try:
        subprocess.run(
            ["firefox", "--headless", "--no-remote", "--profile", profile, url],
            timeout=45, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=dict(os.environ, MOZ_HEADLESS="1"),
        )
    except subprocess.TimeoutExpired:
        pass
    srv.shutdown()
    return url


# ---------------------------------------------------------------------------

def units(px: float) -> int:
    return round(px / FONT_PX * UPEM)


def main() -> int:
    for path in (DEMO, CMAP, BASELINE):
        if not path.exists():
            raise SystemExit(f"missing {path} -- run `make build` first")

    fdemo, fcmap, fbase = hb_font(DEMO), hb_font(CMAP), hb_font(BASELINE)

    # ---- uharfbuzz reference, and the semantic check on it -----------------
    # The browser is compared against uharfbuzz, but uharfbuzz itself is only
    # trustworthy here if it agrees with what each case is SUPPOSED to prove.
    # Comparing the demo font against the same-subset no-mask baseline is what
    # turns "these two numbers differ" into "the mask fired".
    render_demo = renderer(DEMO)
    exp_demo, exp_cmap, semantics = {}, {}, []
    for text, expected, why in CASES:
        w_demo, n_demo = shape(fdemo, text)
        _, n_base = shape(fbase, text)
        exp_demo[text] = w_demo
        semantics.append((text, expected, render_demo(text), why))

        cipher = encipher(text)
        w_cmap, n_cmap = shape(fcmap, cipher)
        exp_cmap[text] = w_cmap
        # R-cmap adds no glyphs and no GSUB: every character must stay one glyph.
        if n_cmap != n_base:
            raise SystemExit(
                f"R-cmap changed the glyph count for {cipher!r} "
                f"({n_cmap} vs {n_base}); it is supposed to be a pure remap"
            )

    bad = [(t, e, a) for t, e, a, _ in semantics if e != a]
    if bad:
        for t, e, a in bad:
            print(f"  SEMANTIC MISMATCH {t!r}: must render {e!r}, uharfbuzz gives {a!r}")
        raise SystemExit("uharfbuzz disagrees with the case definitions -- stopping")

    # width(mask) must equal width(real word), or the mask is the wrong width.
    for decoy, real in ((DECOY1, REAL1), (DECOY2, REAL2)):
        w_mask = shape(fdemo, decoy)[0]
        w_real = shape(fbase, real)[0]
        if w_mask != w_real:
            raise SystemExit(
                f"mask for {decoy!r} advances {w_mask} u but {real!r} is "
                f"{w_real} u wide"
            )

    web = Path(tempfile.mkdtemp(prefix="shieldgate-"))
    shutil.copy(DEMO, web / DEMO.name)
    shutil.copy(CMAP, web / CMAP.name)
    make_shards(web)
    build_page(web)
    print(f"probe page: {web}/gate.html")
    print("driving Chrome, then Firefox (Firefox exits on timeout, ~45 s) ...")
    run_browsers(web)

    # ---- report -------------------------------------------------------------
    lines: list[str] = []
    ok_all = True

    def emit(s=""):
        print(s)
        lines.append(s)

    unmasked_ref = shape(fbase, DECOY1)[0]
    masked_ref = shape(fdemo, DECOY1)[0]
    ls_step = round(FONT_PX and UPEM / FONT_PX)      # units per 1 CSS px

    emit("# Browser gate")
    emit()
    emit(f"Chrome {browser_version('google-chrome')} / "
         f"Firefox {browser_version('firefox')}, "
         f"uharfbuzz {hb.__version__}, headless, "
         f"probe page measured with getBoundingClientRect() and POSTed back to a "
         f"local HTTP server. Firefox has no `--dump-dom`, so neither engine uses "
         f"one -- both report through the identical path.")
    emit()
    emit(f"Reference: `{DECOY1}` unmasked = **{unmasked_ref} u**, "
         f"masked (renders `{REAL1}`) = **{masked_ref} u**. "
         f"1 CSS px of letter-spacing = {ls_step} u at {FONT_PX} px.")
    emit()

    for tag in ("chrome", "firefox"):
        res = RESULTS.get(tag)
        emit(f"## {tag}")
        emit()
        if not res:
            emit("**NO RESULT — the page never POSTed back.**")
            emit()
            ok_all = False
            continue
        emit(f"`{res.get('__ua', '?')}`")
        emit()
        emit(f"`document.fonts.load()` per family: `{json.dumps(res.get('__fontsLoaded', {}))}`")
        emit()

        if units(res["onlyB"]) != masked_ref or units(res["onlyA"]) != unmasked_ref:
            emit(f"**HARNESS BROKEN**: reference spans read "
                 f"unmasked={units(res['onlyA'])} masked={units(res['onlyB'])}, "
                 f"expected {unmasked_ref}/{masked_ref}. Every result below is void.")
            emit()
            ok_all = False
            continue

        # 1 -- the boundary cases, both fonts
        emit(f"### {N_CASES} boundary cases (tolerance {TOL} u)")
        emit()
        emit("| # | DOM text | reader sees | C-lig browser | C-lig hb | R-cmap browser | R-cmap hb | what it pins down |")
        emit("|---|---|---|---|---|---|---|---|")
        n_ok_demo = n_ok_cmap = 0
        for i, (text, want, _, why) in enumerate(semantics):
            bd, hd = units(res[f"d{i}"]), exp_demo[text]
            bc, hc = units(res[f"k{i}"]), exp_cmap[text]
            gd, gc = abs(bd - hd) <= TOL, abs(bc - hc) <= TOL
            n_ok_demo += gd
            n_ok_cmap += gc
            mark = lambda good, v: str(v) if good else f"**{v} MISMATCH**"
            emit(f"| {i + 1} | `{text}` | `{want}` | "
                 f"{mark(gd, bd)} | {hd} | {mark(gc, bc)} | {hc} | {why} |")
        emit()
        emit(f"**C-lig ({DEMO.name}): {n_ok_demo}/{N_CASES} match uharfbuzz.** "
             f"**R-cmap ({CMAP.name}): {n_ok_cmap}/{N_CASES} match uharfbuzz.**")
        emit()
        if n_ok_demo != N_CASES or n_ok_cmap != N_CASES:
            ok_all = False

        # 2 -- letter-spacing, both fonts
        emit("### letter-spacing (WCAG 2.1 SC 1.4.12)")
        emit()
        emit("| font | DOM text | letter-spacing | width | reads as |")
        emit("|---|---|---|---|---|")
        # `Wcag` is letter-spacing:0.12em -- the value SC 1.4.12 actually
        # specifies (0.12 x font size), not the 1px stand-in. At FONT_PX that is
        # 12 CSS px, and it must use the UNROUNDED units-per-px: over three
        # characters, 20 vs 20.48 is a 17 u error against a 12 u tolerance.
        KEYS = ("Zero", "Normal", "One", "Wcag")
        px_of = {"Zero": 0, "Normal": 0, "One": 1, "Wcag": 0.12 * FONT_PX}
        step_of = {k: px_of[k] * (UPEM / FONT_PX) for k in KEYS}

        lig = {k: units(res[f"lig{k}"]) for k in KEYS}
        for k in KEYS:
            v = lig[k]
            reads = REAL1 if abs(v - masked_ref) <= TOL else (
                f"**{DECOY1}** — LIGATURE SUPPRESSED"
                if abs(v - (unmasked_ref + len(DECOY1) * step_of[k])) <= TOL
                else "unrecognised")
            label = "0.12em (WCAG)" if k == "Wcag" else k.lower()
            emit(f"| C-lig | `{DECOY1}` | {label} | {v} u | {reads} |")
        cm = {k: units(res[f"cmap{k}"]) for k in KEYS}
        w_real1 = shape(fbase, REAL1)[0]
        for k in KEYS:
            v = cm[k]
            spaced = w_real1 + len(REAL1) * step_of[k]
            reads = (REAL1 if abs(v - w_real1) <= TOL
                     else f"{REAL1} (+{v - w_real1} u of pure spacing)" if abs(v - spaced) <= TOL
                     else "unrecognised")
            label = "0.12em (WCAG)" if k == "Wcag" else k.lower()
            emit(f"| R-cmap | `{encipher(REAL1)}` | {label} | {v} u | {reads} |")
        emit()
        suppressed = abs(lig["One"] - masked_ref) > TOL
        held = abs(lig["Zero"] - masked_ref) <= TOL and abs(lig["Normal"] - masked_ref) <= TOL
        cmap_intact = abs(cm["One"] - (w_real1 + len(REAL1) * ls_step)) <= TOL

        # The claim that actually gets published is about the STANDARD's value,
        # not the 1px stand-in. Assert it separately so it can never regress.
        wcag_px = px_of["Wcag"]
        wcag_suppressed = abs(lig["Wcag"] - masked_ref) > TOL
        wcag_predicted = unmasked_ref + len(DECOY1) * step_of["Wcag"]
        wcag_is_raw_decoy = abs(lig["Wcag"] - wcag_predicted) <= TOL
        wcag_cmap_intact = abs(cm["Wcag"] - (w_real1 + len(REAL1) * step_of["Wcag"])) <= TOL

        emit(f"- C-lig ligature suppressed at 1px: **{suppressed}** "
             f"(held at 0 and normal: {held})")
        emit(f"- R-cmap mapping intact at 1px: **{cmap_intact}** "
             f"(delta {cm['One'] - cm['Zero']} u = "
             f"{len(REAL1)} glyphs x {ls_step} u, pure spacing)")
        emit(f"- **C-lig suppressed at the real WCAG 1.4.12 value "
             f"(0.12em = {wcag_px:g} px here): {wcag_suppressed}** "
             f"— {lig['Wcag']} u vs masked reference {masked_ref} u, "
             f"{abs(lig['Wcag'] - masked_ref)} u adrift")
        emit(f"- and it is the raw decoy plus real spacing, not corruption: "
             f"**{wcag_is_raw_decoy}** "
             f"(predicted {unmasked_ref} + {len(DECOY1)} x {wcag_px:g} x "
             f"{UPEM / FONT_PX} = {wcag_predicted:.2f} u)")
        emit(f"- R-cmap still intact at 0.12em: **{wcag_cmap_intact}**")
        emit()
        if not (suppressed and held and cmap_intact
                and wcag_suppressed and wcag_is_raw_decoy and wcag_cmap_intact):
            ok_all = False

        # 3 -- fallback is cmap coverage, not feature availability
        emit("### font fallback: cmap coverage, not feature availability")
        emit()
        emit("| font-family stack | width | verdict |")
        emit("|---|---|---|")
        shard_ok = True
        expect = {"AthenB": ("unmasked", unmasked_ref),
                  "BthenA": ("masked", masked_ref),
                  "MissingThenB": ("masked", masked_ref)}
        for key, (want, want_u) in expect.items():
            v = units(res[key])
            got = ("masked" if abs(v - masked_ref) <= TOL else
                   "unmasked" if abs(v - unmasked_ref) <= TOL else f"other ({v} u)")
            good = got == want
            shard_ok &= good
            emit(f"| `{key}` | {v} u | {got}{'' if good else f' — EXPECTED {want}'} |")
        emit()
        emit(f"- `ShardA, ShardB` stays **unmasked**: a font that covers a–z is never "
             f"fallen through, however many OpenType features the next font has.")
        emit(f"- `ShardMissing, ShardB` is the non-vacuity control: ShardMissing lacks "
             f"the codepoints `{DECOY1}`, so the browser DOES fall through and the "
             f"result is masked. The harness can see fallthrough; it just does not "
             f"happen for feature availability.")
        emit(f"- Sharding therefore cannot split this technique across files: every "
             f"shard must cover a–z, because every decoy is made of a–z.")
        emit()
        ok_all &= shard_ok

    # cross-engine agreement
    if RESULTS.get("chrome") and RESULTS.get("firefox"):
        c, f = RESULTS["chrome"], RESULTS["firefox"]
        diffs = [k for k in c if not k.startswith("__")
                 and abs(units(c[k]) - units(f[k])) > TOL]
        emit("## Chrome vs Firefox")
        emit()
        if diffs:
            emit(f"**{len(diffs)} span(s) differ between engines:** {diffs}")
            ok_all = False
        else:
            emit(f"All {len([k for k in c if not k.startswith('__')])} measured spans "
                 f"agree between Chrome and Firefox within {TOL} u.")
        emit()

    emit(f"## Verdict: {'PASS' if ok_all else 'FAIL'}")
    NOTES.parent.mkdir(parents=True, exist_ok=True)
    NOTES.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nwritten to {NOTES}")
    return 0 if ok_all else 1


def browser_version(binary: str) -> str:
    try:
        out = subprocess.run([binary, "--version"], capture_output=True,
                             text=True, timeout=30).stdout.strip()
        return out.split()[-1]
    except Exception:
        return "?"


if __name__ == "__main__":
    sys.exit(main())
