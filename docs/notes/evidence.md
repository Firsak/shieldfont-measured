# Evidence run (Tier 2)

fontTools 4.63.0, uharfbuzz 0.56.0, brotli 1.2.0. Source: `vendor/LiberationSans-Regular.ttf`. `recalcTimestamp=False`, so these byte counts are reproducible.

## 1. Browser gate

`tests/browser_gate.py` exit 0 — **PASS**. Full table in `docs/notes/browser-gate.md`.

## 2. Reconciling the byte figures

One subsetting path for every row: `build_font.shrink()` — 231 codepoints (Latin-1 plus seven typographic characters), `layout_features=['*']`, and **every** name record kept including the legacy Macintosh ones, because OFL clause 2 needs the copyright notice to survive the subsetter.

### 2a. What a reader downloads

These are file sizes, not differences, so nothing below applies to them.

| file | glyphs | WOFF2 |
|---|---|---|
| `build/baseline.woff2` (no mask) | 226 | **20,984 B** |
| `site/assets/shieldfont-demo.woff2` — C-lig, 30 pairs | 293 | **21,716 B** |
| `site/assets/shieldfont-cmap.woff2` — R-cmap | 226 | **21,056 B** |

### 2b. What the technique costs

Same source, same subset options, and **no rename on any side**, so the only difference between these three fonts is the mechanism. Deterministic across repeated runs.

**One of these two rows is a measurement and the other is a bound, and this document should say which is which.** C-lig's cost is a signal that survives the noise test in 2c. R-cmap's does not: it is smaller than the amount an unrelated string moves it, so the only defensible claim is an upper bound.

| build | glyphs | WOFF2 | cost | vocabulary |
|---|---|---|---|---|
| baseline, no mask | 226 | 20,980 B | — | — |
| C-lig | 293 | 21,732 B | **~750 B** (measured) | 30 words |
| R-cmap | 226 | 21,060 B | **below the noise floor** (bound: under 100 B) | **unbounded, any language** |

The single R-cmap draw was +80 B and the single C-lig draw was +752 B. Quote the C-lig figure as `~750 B`; quote R-cmap as *free* or *under 100 B*, never as `+80 B` in a headline slot, where a number reads as precise whatever caption sits under it.

### 2c. The noise floor — read this before quoting 2b

WOFF2 is brotli-compressed, so a delta this small is not a stable quantity. Changing **only the family-name string**, which has nothing to do with either mechanism, and re-measuring the same two deltas:

| family name | R-cmap delta | C-lig delta |
|---|---|---|
| `ShieldFont Demo Sans` | +16 B | +720 B |
| `ShieldFont Cmap Sans` | +72 B | +732 B |
| `ShieldFont Baseline Sans` | +92 B | +740 B |
| `A` | +20 B | +700 B |
| `Zzzz Qqqq Wwww` | +128 B | +816 B |

- R-cmap delta spread across those names: **112 B**, which is LARGER than the +80 B signal itself. **The R-cmap cost is under ~100 bytes and inside the noise. Publish it as 'indistinguishable from free', never as an exact figure.**
- C-lig delta spread: **116 B**, against a +752 B signal — about 6x the floor. That one is real, and `~750 B for 30 words` is safe to publish.
- Ratio of the two mechanisms: roughly **9x**, and the honest way to say it is "an order of magnitude", not a precise multiple.

### 2d. Where the retired numbers came from

| configuration | glyphs | WOFF2 |
|---|---|---|
| baseline, `range(0x20,0x100)` + fontTools DEFAULT subset options — the old **19,776 B** | 219 | 19,776 B |
| baseline, UNSUBSET, renamed | 2620 | 147,176 B |
| R-cmap, UNSUBSET, renamed | 2620 | 147,040 B |
| baseline, UNSUBSET, no rename | 2620 | 147,168 B |
| R-cmap, UNSUBSET, no rename | 2620 | 147,128 B |

- The old baseline reproduces **exactly**: 19,776 B at 219 glyphs. It differs from this build because it subset 224 codepoints instead of 231 and let the subsetter drop name records this build keeps deliberately. Both are correct measurements of different fonts; subtracting one from the other is what produced the discrepancy.
- **`+132 B` does not survive, and its sign is wrong.** On the unsubset font it was measured on, permuting the cmap gives **-136 B** renamed and **-40 B** unrenamed — the font gets *smaller*. Nothing is added: `CIPHER` is a bijection on the 52 ASCII letters, so every entry is rewritten in place and none is inserted. What moves is how the format-4 segments pack, and by less than the noise floor above.

## 3. WOFF2 curve — the shipped subsetting path at volume

Every row built by `build_font.build_demo()` + `rename()` + `shrink()`, the same three calls that produce `site/assets/shieldfont-demo.woff2`. Synthetic pairs are drawn from a 25-letter alphabet with no `f`, so no generated real word can contain `ff` — the one lowercase kerning pair the validator rejects.

The first two rows are the isolated (unrenamed) builds from section 2b. Rows from n=3,000 up are renamed builds compared against a baseline carrying the same name, so the ~112 B name/compression noise of section 2c applies to their `over baseline` column too — immaterial against deltas of 14 KB and up, and stated here so it is not discovered later.

| pairs | glyphs | GSUB | TTF | WOFF2 | WOFF2/TTF | over baseline | build | WOFF2 enc |
|---|---|---|---|---|---|---|---|---|
| 0 (baseline) | 226 | — | — | 20,980 B | — | — | — | — |
| 30 (ships) | 293 | — | — | 21,732 B | — | +752 B | — | — |
| 3,000 | 3,263 | 48,560 B | 282,056 B | **35,376 B** | 0.125 | +14,380 B | 1.2 s | 0.0 s |
| 20,000 | 20,263 | 320,672 B | 1,642,168 B | **90,480 B** | 0.055 | +69,484 B | 46.1 s | 0.0 s |
| 62,000 | 62,263 | 992,958 B | 5,002,456 B | **196,884 B** | 0.039 | +175,888 B | 539.6 s | 0.0 s |

### Build time is the only cost here that grows badly

Stated plainly, because every other cost this project chased turned out to be negligible and this one does not:

- vocabulary x21 (3,000 -> 62,000 pairs)
- WOFF2 x5.6 (35,376 -> 196,884 B) — **sublinear**, and the compression ratio improves the whole way (0.125 -> 0.039)
- build time x450 (1.2 s -> 539.6 s) — **roughly n^2.0, super-linear**

Bytes get cheaper per word as the vocabulary grows. Build time gets more expensive per word. That is the real ceiling on this technique at scale, and it is the honest answer to "what actually stops you doing this for a whole site".

It does **not** change the deployment argument. Build time is paid once by the author and never by a reader: the reader downloads 196,884 B and shapes it in the usual way. The reasons not to deploy this are WCAG 1.4.12, copy-paste, Ctrl+F, screen readers and SEO — none of which is a cost figure. Which is why the conclusion never moved while seven cost numbers were being corrected underneath it.

## 4. Round trip at n=62,000

The file is saved as WOFF2, reopened through `TTFont`, and re-shaped. Shaping the in-memory object would not have tested the file that ships.

- 23 boundary cases after reload: **23/23**
- word-boundary variant glyphs present in the font: **52** (52 expected — 26 `.wi` + 26 `.wf`)
- variant glyphs leaking into shaped output: **0/23 cases** (0 expected)
- `unmask()` still recovers all 30 real pairs out of 62,000 rules: **True**

## Verdict: PASS
