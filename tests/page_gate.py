#!/usr/bin/env python3
"""End-to-end check of the REAL site/index.html in Chrome and Firefox.

Three variants, because a fail-closed loader that has only ever been seen to
pass is not evidence of anything:

  pristine   the page as shipped            -> the mask must verify and the
                                               panel must reveal the decoy text
  sabotaged  one line of CSS added, forcing -> the loader must DETECT it and
             letter-spacing on the probe       swap the real text back in
  blocked    demo.js deleted, scripting on  -> the head fallback must reveal the
                                               real text and leave the panel hidden

The second is the whole point of Principle 4: `document.fonts.load()` resolves
true in both of the first two cases, and only the probe measurement tells them
apart. The third covers the gap <noscript> cannot -- scripting enabled but the
script never arriving.

Readout is the same trick worker-2 used in tests/browser_gate.py: Firefox has no
--dump-dom, so neither engine uses one. A wrapper page frames the real page,
reads its state, and POSTs JSON back to a local server.

NOT offline. Run it via `make evidence`, or directly:
    uv run python tests/page_gate.py
"""
from __future__ import annotations

import http.server
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
RESULTS: dict[str, dict] = {}

WRAPPER = """<!doctype html><meta charset=utf-8><title>gate</title>
<iframe id=f src="/index.html" style="width:1200px;height:900px;border:0"></iframe>
<script>
var WAIT_MS = parseInt((location.search.match(/wait=(\d+)/)||[])[1] || "1200", 10);
function grab(){
  var d = document.getElementById('f').contentDocument;
  var panel = d.getElementById('masked-panel');
  var art = d.getElementById('masked');
  var status = d.getElementById('mask-status');
  var probe = d.getElementById('probe');
  var realBox = d.getElementById('real-text');
  var copyBtn = d.getElementById('copy-sample');
  var pw = probe ? probe.getBoundingClientRect().width : 0;
  var o = {
    ready: panel ? panel.className.indexOf('is-ready') >= 0 : null,
    statusClass: status ? status.className : null,
    statusHidden: status ? status.hidden : null,
    failed: art ? art.className.indexOf('is-failed') >= 0 : null,
    articleText: art ? art.textContent.replace(/\\s+/g,' ').trim() : null,
    scraped: (d.getElementById('scraped')||{}).textContent || null,
    probePx: pw,
    probeUnits: Math.round(pw * 2048 / 100),
    articleCount: d.getElementsByTagName('article').length,
    realHidden: realBox ? realBox.className.indexOf('revealed') < 0 : null,
    // the view toggle and reveal button were removed; assert they stay gone,
    // because re-adding the toggle makes both panes identical
    strayControls: d.querySelectorAll('#view-toggle, #reveal-real').length,
    copyLabel: copyBtn ? copyBtn.textContent.trim() : null,
    tabbables: d.querySelectorAll('button, textarea, a[href]').length,
    // Both panes must be set in the SAME typeface, or identical font-size
    // renders at visibly different sizes. system-ui measured ~9% wider than the
    // mask font's typeface at 200px, which is what made the panes look
    // mismatched after everything else already agreed.
    fontWidthDelta: (function(){
      function w(fam){ var e=d.createElement('span');
        e.style.cssText='position:absolute;left:-9999px;font-size:200px;font-family:'+fam;
        e.textContent='Hamburgefonstiv'; d.body.appendChild(e);
        var x=e.getBoundingClientRect().width; e.remove(); return x; }
      return Math.round(Math.abs(w('"ShieldFont Demo Sans"') - w('"ShieldFont Plain Sans"')));
    })(),
    // the two panes are a comparison; if they do not start level and end level
    // the eye reads them as different kinds of thing. `.card + .card` once put
    // 1rem on the right-hand grid item and pushed it 16px down and 16px short.
    paneMisalignment: (function(){
      var c = d.querySelectorAll('.split > .card'), worst = 0;
      for (var i = 0; i + 1 < c.length; i += 2) {
        var a = c[i].getBoundingClientRect(), b = c[i+1].getBoundingClientRect();
        worst = Math.max(worst, Math.abs(b.top - a.top), Math.abs(b.height - a.height));
      }
      return Math.round(worst);
    })()
  };
  return o;
}
addEventListener('load', function(){
  setTimeout(function(){
    var o; try { o = grab(); } catch (e) { o = {error: String(e)}; }
    fetch('/result', {method:'POST', body: JSON.stringify(o)});
  }, WAIT_MS);
});
</script>
"""


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(self.server_root), **k)

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/_wrapper"):
            body = WRAPPER.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        RESULTS[self.server.tag] = json.loads(self.rfile.read(n) or b"{}")
        self.send_response(204)
        self.end_headers()


def serve(root: Path):
    cls = type("H", (Handler,), {"server_root": str(root)})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), cls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def drive(root: Path, tag_prefix: str, wait_ms: int = 1200) -> None:
    srv = serve(root)
    url = f"http://127.0.0.1:{srv.server_address[1]}/_wrapper?wait={wait_ms}"
    srv.tag = f"{tag_prefix}:chrome"
    subprocess.run(
        ["google-chrome", "--headless", "--no-sandbox", "--disable-gpu",
         "--virtual-time-budget=%d" % (wait_ms + 9000), "--user-data-dir=" + tempfile.mkdtemp(),
         "--dump-dom", url],
        capture_output=True, timeout=90,
    )
    srv.tag = f"{tag_prefix}:firefox"
    profile = tempfile.mkdtemp()
    subprocess.run(["firefox", "-CreateProfile", f"pg {profile}"],
                   capture_output=True, timeout=60)
    try:
        subprocess.run(["firefox", "--headless", "--no-remote", "--profile", profile, url],
                       capture_output=True, timeout=max(25, wait_ms // 1000 + 20))
    except subprocess.TimeoutExpired:
        pass
    time.sleep(0.3)
    srv.shutdown()


def blocked_js_copy() -> Path:
    """JS is ON, but demo.js never arrives. <noscript> does not fire for this, so
    without the fallback timer armed in the page head nothing would ever reveal
    the real text."""
    tmp = Path(tempfile.mkdtemp()) / "site"
    shutil.copytree(SITE, tmp)
    (tmp / "assets" / "demo.js").unlink()
    return tmp


def sabotaged_copy() -> Path:
    tmp = Path(tempfile.mkdtemp()) / "site"
    shutil.copytree(SITE, tmp)
    page = tmp / "index.html"
    html = page.read_text()
    # One line. The font still loads; only the ligature is dropped.
    html = html.replace("</head>", "<style>#probe{letter-spacing:1px}</style></head>")
    page.write_text(html)
    return tmp


def main() -> int:
    decoy = " ".join((ROOT / "build" / "article.decoy.txt").read_text().split())
    real = " ".join((ROOT / "build" / "article.real.txt").read_text().split())

    drive(SITE, "pristine")
    drive(sabotaged_copy(), "sabotaged")
    drive(blocked_js_copy(), "blocked", wait_ms=8000)

    fails = []

    def check(label, got, want):
        ok = got == want
        if not ok:
            fails.append(label)
        print(("  ok   " if ok else "  FAIL ") + "%-46s got=%r" % (label, got)
              + ("" if ok else " want=%r" % (want,)))

    for engine in ("chrome", "firefox"):
        r = RESULTS.get(f"pristine:{engine}")
        print(f"\n== pristine / {engine} ==")
        if not r:
            fails.append(f"pristine:{engine} no result")
            print("  FAIL  the wrapper never POSTed back")
            continue
        check("exactly one <article>", r["articleCount"], 1)
        check("panel revealed", r["ready"], True)
        check("mask verified (status good)", r["statusClass"], "note good")
        check("article NOT failed-closed", r["failed"], False)
        check("article shows the decoy text", r["articleText"], decoy)
        check("scraper pane == decoy text", " ".join((r["scraped"] or "").split()), decoy)
        check("probe measured non-zero", r["probePx"] > 0, True)
        check("probe within 24u of 3413", abs(r["probeUnits"] - 3413) <= 24, True)
        check("real text stays hidden while the mask holds", r["realHidden"], True)
        check("no view-toggle / reveal button", r.get("strayControls"), 0)
        check("copy is the only demo control", r.get("copyLabel"), "Copy the panel text")
        check("panes start and end level", r.get("paneMisalignment"), 0)
        check("both panes share one typeface", r.get("fontWidthDelta"), 0)
        check("focusable controls present", r["tabbables"] >= 5, True)

        s = RESULTS.get(f"sabotaged:{engine}")
        print(f"\n== sabotaged (letter-spacing:1px on the probe) / {engine} ==")
        if not s:
            fails.append(f"sabotaged:{engine} no result")
            print("  FAIL  the wrapper never POSTed back")
            continue
        check("loader detected it", s["statusClass"], "note bad")
        check("panel still revealed", s["ready"], True)
        check("article marked failed-closed", s["failed"], True)
        check("article swapped to the REAL text", s["articleText"], real)
        check("scraper pane still shows what was served", " ".join((s["scraped"] or "").split()), decoy)

        b = RESULTS.get(f"blocked:{engine}")
        print(f"\n== demo.js blocked (JS on, script missing) / {engine} ==")
        if not b:
            fails.append(f"blocked:{engine} no result")
            print("  FAIL  the wrapper never POSTed back")
            continue
        check("panel stays hidden", b["ready"], False)
        check("fallback revealed the real text", b["realHidden"], False)

    print("\n%s (%d failures)" % ("ALL GREEN" if not fails else "FAILURES: " + ", ".join(fails), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
