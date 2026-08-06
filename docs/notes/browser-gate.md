# Browser gate

Chrome 151.0.7922.71 / Firefox 140.13.0esr, uharfbuzz 0.56.0, headless, probe page measured with getBoundingClientRect() and POSTed back to a local HTTP server. Firefox has no `--dump-dom`, so neither engine uses one -- both report through the identical path.

Reference: `art` unmasked = **2390 u**, masked (renders `skill`) = **3413 u**. 1 CSS px of letter-spacing = 20 u at 100 px.

## chrome

`Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/151.0.0.0 Safari/537.36`

`document.fonts.load()` per family: `{"Demo": true, "Cmap": true, "ShardA": true, "ShardB": true, "ShardMissing": true}`

### 23 boundary cases (tolerance 12 u)

| # | DOM text | reader sees | C-lig browser | C-lig hb | R-cmap browser | R-cmap hb | what it pins down |
|---|---|---|---|---|---|---|---|
| 1 | `art` | `skill` | 3413 | 3413 | 2390 | 2390 | bare word at end of input, no terminator |
| 2 | `the art sat` | `the skill sat` | 10130 | 10130 | 9107 | 9107 | mid-sentence between two spaces |
| 3 | `art.` | `skill.` | 3982 | 3982 | 2959 | 2959 | before a period |
| 4 | `art,` | `skill,` | 3982 | 3982 | 2959 | 2959 | before a comma |
| 5 | `an art` | `an skill` | 6260 | 6260 | 5237 | 5237 | end of buffer after a space |
| 6 | `art is` | `skill is` | 5461 | 5461 | 4438 | 4438 | start of buffer |
| 7 | `a art, here` | `a skill, here` | 10358 | 10358 | 9335 | 9335 | mid-sentence before a comma |
| 8 | `(art)` | `(skill)` | 4777 | 4777 | 3754 | 3754 | inside parentheses |
| 9 | `"art"` | `"skill"` | 4867 | 4867 | 3844 | 3844 | inside double quotes |
| 10 | `art art` | `skill skill` | 7395 | 7395 | 5349 | 5349 | the same decoy twice |
| 11 | `art bit` | `skill week` | 8763 | 8763 | 5122 | 5122 | two DIFFERENT decoys adjacent |
| 12 | `bit` | `week` | 4781 | 4781 | 2163 | 2163 | a second pair alone |
| 13 | `artful` | `artful` | 4553 | 4553 | 4553 | 4553 | decoy at the START of a longer word |
| 14 | `start` | `start` | 3983 | 3983 | 3983 | 3983 | decoy at the END of a longer word |
| 15 | `starting` | `starting` | 6716 | 6716 | 6716 | 6716 | decoy inside a suffixed word |
| 16 | `habit` | `habit` | 4441 | 4441 | 4441 | 4441 | second decoy inside a word |
| 17 | `courage` | `courage` | 7401 | 7401 | 7401 | 7401 | third decoy inside a word |
| 18 | `arts` | `arts` | 3414 | 3414 | 3414 | 3414 | plural of the decoy |
| 19 | `art's` | `art's` | 3805 | 3805 | 3805 | 3805 | apostrophe suffix |
| 20 | `art-house` | `art-house` | 8652 | 8652 | 8652 | 8652 | hyphen is a word character |
| 21 | `ART` | `ART` | 4059 | 4059 | 4059 | 4059 | uppercase does not fire -- v1 is lowercase-only |
| 22 | `éart` | `éart` | 3529 | 3529 | 3529 | 3529 | non-ASCII letter before |
| 23 | `arté` | `arté` | 3529 | 3529 | 3529 | 3529 | non-ASCII letter after |

**C-lig (shieldfont-demo.woff2): 23/23 match uharfbuzz.** **R-cmap (shieldfont-cmap.woff2): 23/23 match uharfbuzz.**

### letter-spacing (WCAG 2.1 SC 1.4.12)

| font | DOM text | letter-spacing | width | reads as |
|---|---|---|---|---|
| C-lig | `art` | zero | 3413 u | skill |
| C-lig | `art` | normal | 3413 u | skill |
| C-lig | `art` | one | 2452 u | **art** — LIGATURE SUPPRESSED |
| C-lig | `art` | 0.12em (WCAG) | 3127 u | **art** — LIGATURE SUPPRESSED |
| R-cmap | `laoss` | zero | 3413 u | skill |
| R-cmap | `laoss` | normal | 3413 u | skill |
| R-cmap | `laoss` | one | 3516 u | skill (+103 u of pure spacing) |
| R-cmap | `laoss` | 0.12em (WCAG) | 4642 u | skill (+1229 u of pure spacing) |

- C-lig ligature suppressed at 1px: **True** (held at 0 and normal: True)
- R-cmap mapping intact at 1px: **True** (delta 103 u = 5 glyphs x 20 u, pure spacing)
- **C-lig suppressed at the real WCAG 1.4.12 value (0.12em = 12 px here): True** — 3127 u vs masked reference 3413 u, 286 u adrift
- and it is the raw decoy plus real spacing, not corruption: **True** (predicted 2390 + 3 x 12 x 20.48 = 3127.28 u)
- R-cmap still intact at 0.12em: **True**

### font fallback: cmap coverage, not feature availability

| font-family stack | width | verdict |
|---|---|---|
| `AthenB` | 2390 u | unmasked |
| `BthenA` | 3413 u | masked |
| `MissingThenB` | 3413 u | masked |

- `ShardA, ShardB` stays **unmasked**: a font that covers a–z is never fallen through, however many OpenType features the next font has.
- `ShardMissing, ShardB` is the non-vacuity control: ShardMissing lacks the codepoints `art`, so the browser DOES fall through and the result is masked. The harness can see fallthrough; it just does not happen for feature availability.
- Sharding therefore cannot split this technique across files: every shard must cover a–z, because every decoy is made of a–z.

## firefox

`Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0`

`document.fonts.load()` per family: `{"Demo": true, "Cmap": true, "ShardA": true, "ShardB": true, "ShardMissing": true}`

### 23 boundary cases (tolerance 12 u)

| # | DOM text | reader sees | C-lig browser | C-lig hb | R-cmap browser | R-cmap hb | what it pins down |
|---|---|---|---|---|---|---|---|
| 1 | `art` | `skill` | 3413 | 3413 | 2390 | 2390 | bare word at end of input, no terminator |
| 2 | `the art sat` | `the skill sat` | 10130 | 10130 | 9107 | 9107 | mid-sentence between two spaces |
| 3 | `art.` | `skill.` | 3982 | 3982 | 2959 | 2959 | before a period |
| 4 | `art,` | `skill,` | 3982 | 3982 | 2959 | 2959 | before a comma |
| 5 | `an art` | `an skill` | 6260 | 6260 | 5237 | 5237 | end of buffer after a space |
| 6 | `art is` | `skill is` | 5461 | 5461 | 4438 | 4438 | start of buffer |
| 7 | `a art, here` | `a skill, here` | 10358 | 10358 | 9335 | 9335 | mid-sentence before a comma |
| 8 | `(art)` | `(skill)` | 4777 | 4777 | 3754 | 3754 | inside parentheses |
| 9 | `"art"` | `"skill"` | 4867 | 4867 | 3844 | 3844 | inside double quotes |
| 10 | `art art` | `skill skill` | 7395 | 7395 | 5349 | 5349 | the same decoy twice |
| 11 | `art bit` | `skill week` | 8763 | 8763 | 5122 | 5122 | two DIFFERENT decoys adjacent |
| 12 | `bit` | `week` | 4781 | 4781 | 2163 | 2163 | a second pair alone |
| 13 | `artful` | `artful` | 4553 | 4553 | 4553 | 4553 | decoy at the START of a longer word |
| 14 | `start` | `start` | 3983 | 3983 | 3983 | 3983 | decoy at the END of a longer word |
| 15 | `starting` | `starting` | 6716 | 6716 | 6716 | 6716 | decoy inside a suffixed word |
| 16 | `habit` | `habit` | 4441 | 4441 | 4441 | 4441 | second decoy inside a word |
| 17 | `courage` | `courage` | 7401 | 7401 | 7401 | 7401 | third decoy inside a word |
| 18 | `arts` | `arts` | 3414 | 3414 | 3414 | 3414 | plural of the decoy |
| 19 | `art's` | `art's` | 3805 | 3805 | 3805 | 3805 | apostrophe suffix |
| 20 | `art-house` | `art-house` | 8652 | 8652 | 8652 | 8652 | hyphen is a word character |
| 21 | `ART` | `ART` | 4059 | 4059 | 4059 | 4059 | uppercase does not fire -- v1 is lowercase-only |
| 22 | `éart` | `éart` | 3529 | 3529 | 3529 | 3529 | non-ASCII letter before |
| 23 | `arté` | `arté` | 3529 | 3529 | 3529 | 3529 | non-ASCII letter after |

**C-lig (shieldfont-demo.woff2): 23/23 match uharfbuzz.** **R-cmap (shieldfont-cmap.woff2): 23/23 match uharfbuzz.**

### letter-spacing (WCAG 2.1 SC 1.4.12)

| font | DOM text | letter-spacing | width | reads as |
|---|---|---|---|---|
| C-lig | `art` | zero | 3413 u | skill |
| C-lig | `art` | normal | 3413 u | skill |
| C-lig | `art` | one | 2451 u | **art** — LIGATURE SUPPRESSED |
| C-lig | `art` | 0.12em (WCAG) | 3127 u | **art** — LIGATURE SUPPRESSED |
| R-cmap | `laoss` | zero | 3413 u | skill |
| R-cmap | `laoss` | normal | 3413 u | skill |
| R-cmap | `laoss` | one | 3515 u | skill (+102 u of pure spacing) |
| R-cmap | `laoss` | 0.12em (WCAG) | 4642 u | skill (+1229 u of pure spacing) |

- C-lig ligature suppressed at 1px: **True** (held at 0 and normal: True)
- R-cmap mapping intact at 1px: **True** (delta 102 u = 5 glyphs x 20 u, pure spacing)
- **C-lig suppressed at the real WCAG 1.4.12 value (0.12em = 12 px here): True** — 3127 u vs masked reference 3413 u, 286 u adrift
- and it is the raw decoy plus real spacing, not corruption: **True** (predicted 2390 + 3 x 12 x 20.48 = 3127.28 u)
- R-cmap still intact at 0.12em: **True**

### font fallback: cmap coverage, not feature availability

| font-family stack | width | verdict |
|---|---|---|
| `AthenB` | 2390 u | unmasked |
| `BthenA` | 3413 u | masked |
| `MissingThenB` | 3413 u | masked |

- `ShardA, ShardB` stays **unmasked**: a font that covers a–z is never fallen through, however many OpenType features the next font has.
- `ShardMissing, ShardB` is the non-vacuity control: ShardMissing lacks the codepoints `art`, so the browser DOES fall through and the result is masked. The harness can see fallthrough; it just does not happen for feature availability.
- Sharding therefore cannot split this technique across files: every shard must cover a–z, because every decoy is made of a–z.

## Chrome vs Firefox

All 59 measured spans agree between Chrome and Firefox within 12 u.

## Verdict: PASS
