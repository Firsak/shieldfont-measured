# ShieldFont build.
#
# OFFLINE:  setup, build, gate, clean   -- no network, no browsers, no system tools
#                                          beyond the pinned uv environment.
# NOT OFFLINE: evidence                 -- drives real Chrome and Firefox; needs
#                                          a network for the first fetch. Excluded from
#                                          the "one command, offline" claim on purpose.

UV ?= uv
RUN = $(UV) run

.PHONY: all setup build gate evidence page-gate clean

all: build gate

setup:
	$(UV) sync --frozen

# Builds both fonts into site/assets/ and runs the Principle 3 assertion
# (unmask(font) must reproduce data/word_pairs.json, or the build fails), then
# regenerates site/index.html so the decoy text, the verbatim unmask.py source,
# its output and the byte counts on the page cannot drift from what shipped.
build:
	$(RUN) python tools/build_font.py
	$(RUN) python tools/build_page.py

# Tier 1. Per-commit, offline, ~1s. Boundary assertions, the two sabotage
# tests, the four rejection classes, unmask round-trip, name-table scope,
# and both kerning assertions.
gate:
	$(RUN) pytest -q

# Tier 2. One shot, backgrounded. NOT offline: drives Chrome and Firefox.
evidence:
	$(RUN) python tools/evidence.py

# NOT offline: drives Chrome and Firefox against the real site/index.html, in
# two variants -- as shipped, and with one line of CSS added that suppresses the
# ligature. The second is the one that matters: it proves the fail-closed loader
# actually detects the failure instead of only ever having been seen to pass.
page-gate:
	$(RUN) python tests/page_gate.py


clean:
	rm -f site/assets/shieldfont-demo.woff2 site/assets/shieldfont-demo.ttf \
	      site/assets/shieldfont-cmap.woff2 site/assets/shieldfont-cmap.ttf
	rm -rf build __pycache__ tools/__pycache__ tests/__pycache__ .pytest_cache
