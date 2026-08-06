# shieldfont-measured

`github.com/Firsak/shieldfont-measured`

A font that renders one word and stores another. The DOM says `art`; the reader
sees `skill`. Copy the text out and you get `art` back — the page never changed.

It works. It is cheap. **You still must not deploy it**, and the reason is in
`tools/unmask.py`: the mask glyph has to *contain* the word it hides in order to
draw it, so the plaintext is sitting inside the font you served.

This repository is evidence for an argument, not a product.

## What this is, and what it is not

This is **not** ShieldFont. It reimplements the technique from
**[`github.com/isaqueseneda/shieldfont`](https://github.com/isaqueseneda/shieldfont)**
— covered by [The Register on 2026-07-30](https://www.theregister.com/ai-and-ml/2026/07/30/open-source-project-fools-ai-scrapers-with-poisoned-font/5281303)
— from scratch, in order to measure it. It is a separate project and claims no
association with theirs.

**They already document the inversion attack themselves, and they are blunter
about it than the press coverage is.** Their `docs/concealment.md` says the
technique "does not defeat font inversion, and it never has", that they ran the
attack against their own shipped font, and that they recovered **all 11,962
pairs** with no dictionary and no guessing. The 15-line attack in
`tools/unmask.py` is a reproduction of something they published, not a flaw
anyone discovered here. Read it that way.

**They also already state that a private dictionary does not fix it.** The same
document is explicit that reseeding defeats *dictionary reuse across sites* and
not font inversion. An earlier draft of this README presented that as a finding
of ours. It is not, and the claim has been removed.

> The mask glyph must contain the real word's outlines in order to draw it —
> ship the font and you ship the decoder, whatever dictionary you built it from.

**So what does this repo actually add?** Two things, both small and both
honest. An independent reimplementation with the costs measured end to end,
which is why the byte figures here carry a noise floor rather than a headline.
And one finding we have not seen stated anywhere else: the technique silently
fails under the **WCAG 2.1 SC 1.4.12** text-spacing adjustment, in both Chrome
and Firefox, showing the reader fabricated words with no error and no warning.
Measured at the standard's real threshold of `0.12em`, not a fixed-pixel
stand-in. See [`docs/notes/browser-gate.md`](docs/notes/browser-gate.md).

To be precise about what "not stated anywhere" means here, because they deserve
the precision: **they are not silent on accessibility.** Their README states that
a shielded block fails **WCAG 2.2 SC 1.3.1** and that this is "intentional and
will not be patched out", and their contributor docs discuss SC 2.4.7. What is
absent — from their repo, and from every write-up we found — is **1.4.12**
specifically. They disclosed an accessibility cost they had decided to accept.
This is a different one, and as far as we can tell nobody had measured it.

That is not an argument; it is the shipping configuration here. This build's
font is subset, so its `post` table is format 3.0 and it carries **no glyph
names at all**. `unmask.py` never reads a name, and recovers all 30 pairs from
composite structure alone.

Everything else here is measurement: what it costs in bytes, where it breaks
under CSS, and how the ligature approach compares against the cmap remapping
that has been prior art since 2013.

---

## Build it

```sh
uv sync --frozen
make build      # writes site/assets/*.woff2 and site/index.html, and asserts
                # unmask(font) == word_pairs.json
make gate       # Tier 1: boundary, sabotage, rejection, kerning, licence assertions
make page-gate  # NOT offline: drives the real page in Chrome and Firefox
```

`site/index.html` is a build output. The page quotes four things that must never
drift from what shipped -- the decoy article, the verbatim source of
`tools/unmask.py`, that script's output, and the byte counts -- so it is
generated from `tools/page.template.html` and the build fails if the
`<article>` it produces does not hold exactly the text the font masks. Edit the
template; never the generated file.

`make page-gate` runs the shipped page in both engines in three variants:
as-is, with one line of CSS that suppresses the ligature, and with `demo.js`
deleted. The last two must both end with the reader seeing the *real* text --
a fail-closed loader that has only ever been observed to pass is not evidence.

`build` and `gate` are **offline** — no network, no browsers, nothing outside the
pinned `uv` environment. `make evidence` and `make page-gate` drive real Chrome
and Firefox, so they are **not**, deliberately.

`fonttools` is pinned to `4.63.0` exactly, and `uv.lock` is committed. That is
not fastidiousness: one of this project's measured findings (the mechanism this
build rejected fails with `FeatureLibError` at ~1,500 rules) is specific to that
version, and a floating dependency would quietly invalidate it.

## Serve it

```sh
docker build -t shieldfont .
docker run --rm -p 8080:80 shieldfont
```

`nginx.conf` declares `font/woff2` explicitly and caches `/assets/` for an hour.
The image serves `site/` only; run `make build` first, because the fonts are
build outputs.

It is designed to sit behind a reverse proxy under a **path prefix**, and it
does not care whether the proxy strips that prefix. Traefik forwards it intact
by default; Caddy's `handle_path` strips it. `nginx.conf` rewrites the prefix
away and re-enters location matching, so both arrive at the same place and the
page's relative asset paths resolve either way. Both cases are tested:

```sh
docker run --rm -p 8080:80 shieldfont
curl -o /dev/null -w '%{http_code}\n' localhost:8080/assets/styles.css
curl -o /dev/null -w '%{http_code}\n' localhost:8080/shadowfont/assets/styles.css
```

Change the prefix by editing the two `location` blocks at the foot of
`nginx.conf`.

## What is in here

```
tools/build_font.py    Option C: word-boundary glyph variants + a LookupType 4
                       ligature + a `restore` lookup DEFINED LAST
tools/unmask.py        the attack. 15 lines. read GSUB, invert, recover the text
tools/unmask_cmap.py   the attack on the other font. 7 lines, and it needs the
                       original typeface -- inverting the cmap alone recovers nothing
tools/build_page.py    generates site/index.html from the artefacts above
tools/page.template.html  the page's prose; edit this, never site/index.html
data/word_pairs.json   the substitution table, ~30 pairs
data/sample_article.md the real text — the source of truth for the demo page
site/                  what gets served: the page, both fonts, OFL.txt
                       index.html is GENERATED -- `make build` rewrites it
vendor/                unmodified Liberation Sans + NOTICE.md (derivation, licence)
tests/                 the Tier 1 gate
docs/notes/            measured evidence: the byte curve, the browser gate
```

**[`docs/notes/evidence.md`](docs/notes/evidence.md) is worth the click if you
only read one other file**, and section 2d in particular. Eight figures were
published inside this project and then killed by measurement before anything
shipped — a glyph ceiling wrong by about 60×, a size figure that measured the
wrong artefact, a delta whose **sign** was wrong, and a number that was one draw
from a distribution wider than the signal it claimed to report. Each is recorded
there with what it was, where it came from, and what replaced it.

They are kept because a repository that shows only its conclusions is asking to
be trusted rather than checked. The same document states plainly which of its
own figures is a measurement and which is only a bound.

Two fonts ship, and they fail in **opposite** directions:

| | **C-lig** (word ligatures) | **R-cmap** (character remap) |
|---|---|---|
| what ships here, 30 pairs | 21,716 B | 21,056 B |
| cost of the mechanism | **~750 B** for 30 words | **below the noise floor** — under ~100 B, unbounded, any language |
| `letter-spacing` / WCAG 1.4.12 | **breaks — shows the decoys** | immune |
| Gopher stopword filter | passes (poisons quietly) | fails (excluded) |
| attack | 15 lines | 7 lines, **plus the original typeface** |

The first row is the cost of the *mechanism*: same source, same subset options,
nothing renamed on either side. Measured, deterministic, 752 B and 80 B. The
remap figure is reported as a bound rather than a number because WOFF2 is
brotli-compressed — changing only the font's family name, which has nothing to do
with either mechanism, walks that delta between 16 and 128 B. The spread is
larger than the signal. The ligature cost is about six times the noise and
survives it.

"What a reader downloads" is a different question with an exact answer:
21,716 B and 21,056 B against a 20,984 B baseline, straight from
`build/sizes.json`, which `make build` rewrites on every run. Both framings are
honest; mixing them in one sentence is not. The `letter-spacing` row is measured in real
Chrome and Firefox against these fonts —
[`docs/notes/browser-gate.md`](docs/notes/browser-gate.md), 14/14 boundary cases
matching uharfbuzz in both engines, for both fonts.

C-lig is fragile to CSS but invisible to filters. R-cmap is robust to CSS but
caught by filters. Neither is deployable.

## Honest costs

Not caveats — findings. Every one of these is measured in this repo or falls
out of the mechanism.

- **The accessible version of this technique is the undefended version.** The
  real text has to be in the DOM for screen readers, which puts the plaintext
  beside the ciphertext in the same document.
- **WCAG 2.1 SC 1.4.12 (Text Spacing).** At `letter-spacing: 1px` the ligature
  stops firing in both Chrome and Firefox and the reader is shown the decoy —
  fabricated words, presented as the article. Measured against these exact
  fonts: `art` renders 3413 u at `letter-spacing: 0` and `normal` (reading
  `skill`), and 2452 u in Chrome / 2451 u in Firefox at `1px`, reading `art`.
  The cmap font is immune under the same test. Unfixable rather than merely
  unimplemented — see [`docs/notes/browser-gate.md`](docs/notes/browser-gate.md).
- **The mask must contain what it hides.** Information-theoretic, not an
  implementation slip, and the reason a private dictionary buys nothing — see
  the top of this file.
- Copy-paste, Ctrl+F, and text selection return the *real* text — the defence
  is invisible to exactly the people it is not aimed at, and only at all to
  someone reading pixels.
- OCR and screenshots defeat it outright.
- It self-deindexes: search engines index the decoys.
- Reader mode and machine translation are not closed by the fail-closed loader.
- **Lowercase only in v1.** Capitalize a masked word and the mask stops firing.
  The page demonstrates this rather than hiding it.

## Prior art

Hiding text inside a font is not new. It is a **2013 IBM patent**.

- **US9237136B2** — "Mapping a glyph to character code in obfuscated data",
  IBM, priority **2013-02-19**, filed 2014-02-10. Character-code-to-glyph
  remapping at the **cmap** level, explicitly "maintaining the display width" so
  layout survives. That is R-cmap, patented, thirteen years ago.
- **US10402471B2** — "Method for obfuscating the display of text".
- Live open-source implementations, all cmap remapping:
  [`ma-pony/font-obfuscator`](https://github.com/ma-pony/font-obfuscator)
  (Chinese: 字体反爬, "font anti-crawler"),
  [`decisiondeskhq/inter-obfuscated`](https://github.com/decisiondeskhq/inter-obfuscated)
  ("HTML contains wrong numbers, font displays correct ones"),
  [`schoenbergerb/noscrape`](https://github.com/schoenbergerb/noscrape).
  Also Fontuscator and FontEnigma, discussed on TypeDrawers.

**Every piece of that prior art is cmap remapping.** Word-level ligature
substitution is the genuinely new part — and it is new *because* it is the only
variant whose DOM output survives a quality filter as prose. A cmap-remapped
page emits `zit jxoea wkgvf ygb`, which gets thrown away. A ligature-masked page
emits grammatical English that happens to be false, which gets kept.

Which is the whole distinction this repo exists to measure: hiding text in a
font is thirteen years old. What is new is making the lie grammatical.

## Licence

The **code** is MIT (`LICENSE`).

The **fonts** are not. `vendor/LiberationSans-Regular.ttf` is Liberation Sans,
unmodified, under SIL OFL 1.1, and both built fonts are Modified Versions under
the same licence. `site/OFL.txt` ships the full text from the served root
because clause 2 requires the licence to accompany the font.

The build rewrites name IDs 1/3/4/6, neutralizes ID 7, and **asserts name ID 0
is retained byte-identical** — it carries the copyright notice and contains no
Reserved Font Name. IDs 16/17 do not exist in Liberation Sans (0–14 are
present). See `vendor/NOTICE.md`.

---

## Deferred / not implemented / assumptions

None of the following is done. It is listed so that nothing here reads as a
capability this build has.

1. **Capitalized pairs.** Needs A–Z in `@Base` (+52 glyphs) and widens
   `@Init`/`@Fin`/`restore`; must be re-gated. **Coupled to (2)** — not an
   independent item.
2. **Kerning-preserving composition.** The day capitals arrive, `Task`-class
   real words render ~11% too wide (`Ta` kerns −227 u = −11.08% em). Liberation's
   GPOS is PairPos Format 1 plus a legacy `kern` table, so extraction is
   straightforward when it is needed.
3. **Single-letter decoys.** Needs a third `.wb` (word-both) variant class and a
   LookupType 1 rule. v1 hard-rejects them at build time.
4. **Apostrophe and hyphenated decoys.** The explicit glyph-name table is built
   now, so the fix is additive. v1 hard-rejects them.
5. **A second `rlig` "hardened" font** that users cannot toggle off.
6. **Visual regression testing.** The gates assert measured glyph advances and
   DOM state, never rendered pixels. A change that shifts the layout without
   moving a single width would pass everything here.
7. **Automated accessibility auditing.** The contrast ratios in `styles.css` were
   computed by hand and keyboard operation was checked by hand. No axe-core, no
   assertion in the gate.
8. **Wrap-width stress testing.** The page is checked at one viewport. A masked
   word breaking across a line is untested.
9. **`SOURCE_DATE_EPOCH` reproducible-build sha256 verification.** The build does
   pin `head.modified` so repeated runs on one machine produce byte-identical
   output — otherwise the published byte counts would wobble by tens of bytes
   per run. What is *not* done is verifying that across machines and toolchains,
   or asserting a pinned sha256 in the gate. Treat the sizes as reproducible
   with this `uv.lock`, not as a cross-platform guarantee.
10. **In-browser opentype.js unmask button.** The 15 lines of source read as
    more persuasive than a button.
11. **Inflected languages are asserted, not measured.** The glyph-budget note on
    the page says an inflected language pays for every word form separately and
    so costs "several times more" than English. Nothing in this repository
    demonstrates that. No inflected-language font was built, and no multiplier
    was measured. Read it as a claim about how the mechanism works, not as a
    result — it is the one qualitative statement here with no artefact behind it.
12. **Sharded multi-`@font-face` implementation.** Answered in prose and
    confirmed in the browser gate; not built. (It cannot work: fallback is driven
    by cmap coverage and every shard must cover a–z, because the decoys are made
    of a–z.)

**Assumptions and external dependencies, stated as such:**

- The **Gopher stopword-filter claim is scoped to the published filter** — "the
  Gopher filter as published in Rae et al. 2021 excludes cmap output and admits
  ligature output". It does **not** generalize to "LLM training pipelines would
  filter this". Most production scrapers do not run a Gopher filter per page.
- The demo is **served under a path prefix**, so every asset reference in
  `site/` is relative. If a reverse proxy forwards the prefix to nginx intact
  rather than stripping it, `nginx.conf` needs a matching `location` block.
  Only the stripped case is tested here.

(The prior-art citation used to be listed here as unverified. It no longer is —
see the Prior art section above. It was replaced with a dated patent.)
