/* ShieldFont demo — fail-closed loader and live scraper pane.
 *
 * The load-bearing part is checkMask(). Awaiting document.fonts.load() is NOT
 * enough and the browser gate proves it: at letter-spacing 1px the font loads
 * fine in both Chrome and Firefox — fonts.load() resolves true — and the
 * ligature alone is dropped, so the reader is shown the decoys. A loader that
 * only waits for the font cannot see that. Measuring a probe span can.
 */
(function () {
  "use strict";

  var UPEM = 2048;          // Liberation Sans, and therefore both demo fonts
  var PROBE_PX = 100;       // the probe's font-size; see styles.css
  var TOLERANCE_U = 24;     // the browser gate agreed across engines within 12 u
  var FONT_TIMEOUT_MS = 4000;

  var panel   = document.getElementById("masked-panel");
  var article = document.getElementById("masked");
  var probe   = document.getElementById("probe");
  var pane    = document.getElementById("scraped");
  var banner  = document.getElementById("mask-status");
  var realBox = document.getElementById("real-text");

  if (!panel || !article || !probe || !pane) { return; }

  /* Captured BEFORE anything can rewrite the DOM, so the pane always shows what
     the server actually sent — even on the failure path, where the visible text
     gets swapped back to the truth. */
  var DECOY_TEXT = article.textContent.replace(/\s+/g, " ").trim();

  /* Mirror the article's paragraph structure instead of flattening it into one
     block. This is not decoration: article.textContent really does carry the
     breaks, so a scraper reading it gets paragraphs too. Collapsing them made
     the pane both uglier than the pane beside it and less accurate about what
     is actually taken away. Whitespace inside each paragraph is still collapsed,
     because that part a parser genuinely would normalise. */
  var srcParas = article.querySelectorAll("p");
  if (srcParas.length) {
    var frag = document.createDocumentFragment();
    for (var i = 0; i < srcParas.length; i++) {
      var q = document.createElement("p");
      q.textContent = srcParas[i].textContent.replace(/\s+/g, " ").trim();
      frag.appendChild(q);
      /* Adjacent <p> elements concatenate with NOTHING between them in
         textContent, so the pane read "...feels like.Every art..." and anyone
         copying out of it lost every sentence break. A newline text node costs
         no layout and restores the separator. The page gate compares this pane
         against the served decoy text and catches the regression. */
      frag.appendChild(document.createTextNode("\n"));
    }
    pane.textContent = "";
    pane.appendChild(frag);
  } else {
    pane.textContent = DECOY_TEXT;
  }

  var counter = document.getElementById("scraped-count");
  if (counter) { counter.textContent = String(DECOY_TEXT.length); }

  function px2units(px) { return px * UPEM / PROBE_PX; }

  function measureProbe() {
    var w = probe.getBoundingClientRect().width;
    /* Letter-spacing ADDS width, so a suppressed ligature does not measure the
       bare unmasked width -- it measures unmasked + n x spacing. Comparing the
       raw number against `unmasked` therefore never matched under the very
       condition this check exists to catch, and the page reported "a different
       font is being used" for the WCAG failure it names first. Subtract the
       spacing the browser actually applied and the comparison works at any
       value, 1px or the standard's 0.12em. */
    var ls = parseFloat(getComputedStyle(probe).letterSpacing);
    if (!isFinite(ls)) { ls = 0; }          // "normal"
    /* The PROBE's own text, not the article's. Using DECOY_TEXT here multiplied
       the spacing by 996 instead of 3 and put the result nowhere near any
       reference, which is how this branch stayed unreachable a second time. */
    var spacing = ls * probe.textContent.length;
    return { px: w, units: px2units(w), unspacedUnits: px2units(w - spacing), ls: ls };
  }

  function settle() { clearTimeout(window.__sfFallback); }

  function fail(reason) {
    settle();
    article.classList.add("is-failed");
    article.classList.remove("raw");
    if (realBox) {
      /* Paragraphs only. realBox also carries a heading for screen readers, and
         copying the whole node would drop that heading into the article. */
      var paras = realBox.querySelectorAll("p");
      var out = "";
      /* The newline matters: without it textContent runs the paragraphs
         together ("...feels like.Every skill...") and anyone copying out of the
         failed panel gets text with the sentence breaks missing. */
      for (var i = 0; i < paras.length; i++) { out += paras[i].outerHTML + "\n"; }
      if (out) { article.innerHTML = out; }
    }
    if (banner) {
      banner.className = "note bad";
      banner.hidden = false;
      banner.innerHTML =
        "<strong>The mask is not firing, so this panel is showing the real text.</strong> " +
        "<span class=\"small\">" + reason + " Failing to the truth is the only safe direction: " +
        "the alternative is showing you words the author never wrote.</span>";
    }
    panel.classList.add("is-ready");
  }

  function pass(units) {
    settle();
    if (banner) {
      banner.className = "note good";
      banner.hidden = false;
      banner.innerHTML =
        "<strong>Mask verified.</strong> <span class=\"small\">The probe span measured " +
        Math.round(units) + " font units, matching the masked width. Everything in the left " +
        "panel below is drawn by the font, not written in the page.</span>";
    }
    panel.classList.add("is-ready");
  }

  function checkMask() {
    var expected  = parseFloat(probe.getAttribute("data-expected-units"));
    var unmasked  = parseFloat(probe.getAttribute("data-unmasked-units"));
    var m = measureProbe();

    /* Assert the probe measured anything at all before trusting a comparison
       against it. A zero here means the element was not laid out, and every
       conclusion drawn from it would be an accident. */
    if (!(m.px > 0)) {
      fail("The probe span reported a width of zero, so nothing could be verified.");
      return;
    }
    if (Math.abs(m.units - expected) <= TOLERANCE_U) {
      pass(m.units);
      return;
    }
    if (isFinite(unmasked) && Math.abs(m.unspacedUnits - unmasked) <= TOLERANCE_U) {
      fail("The font loaded, but the ligature was suppressed" +
           (m.ls ? " by letter-spacing of " + m.ls + "px" : " — font-variant-ligatures or text-rendering") +
           ". This is the WCAG 1.4.12 failure, reproduced live: the text you would " +
           "have read is fabricated, and nothing errored.");
      return;
    }
    fail("The probe measured " + Math.round(m.units) + " font units where " +
         Math.round(expected) + " was expected, so a different font is being used.");
  }

  function withTimeout(promise, ms) {
    return Promise.race([
      promise,
      new Promise(function (_, reject) {
        setTimeout(function () { reject(new Error("timeout")); }, ms);
      })
    ]);
  }

  function start() {
    if (!document.fonts || !document.fonts.load) {
      fail("This browser exposes no font-loading API, so the mask could not be verified.");
      return;
    }
    withTimeout(
      document.fonts.load(PROBE_PX + 'px "ShieldFont Demo Sans"').then(function () {
        return document.fonts.ready;
      }),
      FONT_TIMEOUT_MS
    ).then(checkMask, function () {
      fail("The font did not finish loading.");
    });
  }

  /* The view toggle and the reveal button were removed. The toggle switched the
     left pane to the decoys, which made it identical to the right pane and left
     the section demonstrating nothing. The reveal button duplicated the left
     pane whenever the font was working.

     #real-text and its .revealed class STAY. Nothing user-facing toggles them
     now, but fail() below swaps the real text in when the mask cannot be
     verified, and <noscript> shows it when scripting is off. Removing them
     would break failing closed. */

  /* ---- copy helper: writes exactly what a selection would copy ---- */
  var copyBtn = document.getElementById("copy-sample");
  if (copyBtn && navigator.clipboard) {
    copyBtn.addEventListener("click", function () {
      navigator.clipboard.writeText(DECOY_TEXT).then(function () {
        copyBtn.textContent = "Copied — now paste it below";
        setTimeout(function () { copyBtn.textContent = "Copy the panel text"; }, 2500);
      });
    });
  } else if (copyBtn) {
    copyBtn.hidden = true;
  }

  start();
})();
