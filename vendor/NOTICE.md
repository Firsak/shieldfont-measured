# NOTICE — font derivation and licensing

## What is vendored here

`vendor/LiberationSans-Regular.ttf` is an unmodified copy of Liberation Sans
Regular as shipped by Debian's `fonts-liberation2` package.

```
sha256  8d91388f1d3604b3b8ae0e3ee2d140e50cd6122f9214514f4aca772540a4076d
size    410712 bytes
source  /usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf
```

Copyright holders, verbatim from the font's own name ID 0:

> Digitized data copyright (c) 2010 Google Corporation.
> Copyright (c) 2012 Red Hat, Inc.

Reserved Font Names: **Liberation** (Red Hat), **Arimo**, **Tinos**, **Cousine**
(Google).

## What is derived from it

`tools/build_font.py` reads the vendored TTF and emits:

| artefact | how it differs from the original |
|---|---|
| `site/assets/shieldfont-demo.woff2` / `.ttf` | adds `.wi`/`.wf` word-boundary glyph variants, adds one composite mask glyph per word pair, adds a `liga` feature containing four lookups, subsets to Latin-1, rewrites the name table |
| `site/assets/shieldfont-cmap.woff2` | rewrites cmap entries only — no new glyphs, no new GSUB rules |

Both outputs are **Modified Versions** in the sense of OFL 1.1, and both ship
under the SIL Open Font License 1.1. `site/OFL.txt` is the full licence text
and is served from the same site root as the fonts, which is what clause 2
requires.

**Provenance of `site/OFL.txt`:** it was extracted from the Debian
`fonts-liberation2` package's `/usr/share/doc/fonts-liberation2/copyright` file
and de-indented from Debian's machine-readable format, because that package
ships no standalone `OFL.txt`. The Liberation copyright header and all five
PERMISSION & CONDITIONS clauses, TERMINATION and DISCLAIMER are present and
unaltered; only Debian's leading-space and `.`-for-blank-line encoding was
removed. It is a faithful copy, not a retyped one, but it is a copy from that
source rather than from upstream — worth knowing if you are checking licence
provenance.

## How the Reserved Font Name is handled

OFL 1.1 clause 3 forbids a Modified Version from using a Reserved Font Name
"as presented to the users". The build therefore rewrites every name record
that carries the string *Liberation*:

| name ID | original | in the derivative |
|---|---|---|
| 1 Family | `Liberation Sans` | `ShieldFont Demo Sans` |
| 3 Unique ID | `Ascender - Liberation Sans` | `ShieldFont Demo Sans` |
| 4 Full name | `Liberation Sans` | `ShieldFont Demo Sans` |
| 6 PostScript name | `LiberationSans` | `ShieldFontDemoSans-Regular` |
| 7 Trademark | `Liberation is a trademark of Red Hat, Inc...` | `A derived font. No trademark of the original authors is claimed or implied.` |

The replacement for ID 7 deliberately does not name the source font. The build
asserts that *no* name record still contains the string `Liberation`, and a
"derived from Liberation Sans" trademark record would put it straight back and
fail that assertion. The derivation is disclosed here, in the retained name ID 0,
and in name ID 10, which still reads "Based on Arimo, which was designed by
Steve Matteson…".

Those five IDs are the complete set containing *Liberation* — verified by
scanning every name record in the source font, not assumed. Name IDs 16 and 17
do **not** exist in Liberation Sans (present: 0–14), so there is nothing to
rewrite there.

**Name ID 0 (copyright) is retained byte-identical.** It reads:

> Digitized data copyright (c) 2010 Google Corporation. Copyright (c) 2012
> Red Hat, Inc.

It contains no Reserved Font Name, so clause 3 does not reach it, and clause 2
requires the copyright notice to travel with the Modified Version. The build
asserts on this: if name ID 0 changes, the build fails.

## Neither font is fit for production use

The demo font deliberately renders text that is not the text in the document.
It is published as evidence for a written argument about scraper defences. It
fails WCAG 2.1 SC 1.4.12 by construction. Do not install it, and do not deploy
either font on a site anyone reads.
