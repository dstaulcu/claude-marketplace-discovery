"""Record the guided tour as a captioned video with Playwright (maintainers; needs `pip install -e ".[dev]"` and Microsoft Edge).

    python scripts/record_demo.py [--out docs/demo] [--work demo-work] [--rebuild]

It builds the report from the *bundled sample* (no token, no personal data), opens it in Edge, presses "Take the 2-minute tour"
and lets the real in-page player run, recording the screen. Outputs in --out:
    demo.webm        the recording
    demo.vtt         WebVTT captions, one cue per tour step (the same text the on-screen caption shows)
    index.html       a self-contained player: native video controls, captions, speed, and a clickable chapter list
    steps/NN-id.jpg  one screenshot per step (for the README)
The tour steps live in the report template (window.__tour), so editing them there updates the demo and the in-page tour together.
"""
from __future__ import annotations

import argparse
import html
import json
import shutil
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

ap = argparse.ArgumentParser()
ap.add_argument("--out", default=str(ROOT / "docs" / "demo"))
ap.add_argument("--work", default=str(ROOT / "demo-work"))
ap.add_argument("--rebuild", action="store_true", help="rebuild the sample report first")
ap.add_argument("--size", default="1280x800")
a = ap.parse_args()
W, H = (int(x) for x in a.size.split("x"))
out, work = Path(a.out), Path(a.work)
out.mkdir(parents=True, exist_ok=True)
(out / "steps").mkdir(exist_ok=True)

if a.rebuild or not (work / "report.html").exists():
    from mpdiscover.cli import main as run
    if run(["quickstart", "--sample", "--no-open", "--out-dir", str(work)]):
        sys.exit("could not build the sample report")


def ts(t: float) -> str:
    h, rem = divmod(max(t, 0), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


cues: list[tuple[float, dict]] = []
vid_dir = work / "video"
shutil.rmtree(vid_dir, ignore_errors=True)
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    ctx = browser.new_context(viewport={"width": W, "height": H}, record_video_dir=str(vid_dir), record_video_size={"width": W, "height": H})
    page = ctx.new_page()
    t0 = time.monotonic()
    page.expose_function("recordStep", lambda s: cues.append((time.monotonic() - t0, json.loads(s))))
    page.add_init_script("window.addEventListener('tour-step', e => window.recordStep(JSON.stringify(e.detail)));")
    page.goto((work / "report.html").resolve().as_uri())
    page.wait_for_selector("#kpis .kpi")
    page.evaluate("try { localStorage.clear(); } catch (e) {}")
    page.reload(); page.wait_for_selector("#kpis .kpi")
    page.evaluate("document.body.classList.add('rec')")  # hide the tour's own controls: the video player has its own
    page.wait_for_timeout(2200)  # let the viewer see the welcome banner first
    page.click("#welcome >> text=Take the 2-minute tour")  # the real button: autoplay at 1x

    seen, total = 0, None
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        if len(cues) > seen:
            d = cues[seen][1]
            total = d["total"]
            page.wait_for_timeout(900)
            page.screenshot(path=str(out / "steps" / f"{d['i'] + 1:02d}-{d['id']}.jpg"), type="jpeg", quality=72)
            seen += 1
            if seen == total:
                break
        page.wait_for_timeout(150)
    last = cues[-1][1]
    page.wait_for_timeout(int(min(6000, 1500 + len(last["text"]) * 35)))  # hold the last caption
    video = page.video
    ctx.close()
    src = Path(video.path())
    end = time.monotonic() - t0  # recording length, taken before the compression step
    browser.close()



def compress(src_file: Path, dest: Path) -> bool:
    """Re-encode with the ffmpeg that `playwright install ffmpeg` provides (VP9, ~6x smaller). Falls back to a plain copy."""
    import os
    import subprocess
    roots = [os.environ.get("PLAYWRIGHT_BROWSERS_PATH"), os.path.expandvars(r"%LOCALAPPDATA%\ms-playwright"),
             str(Path.home() / ".cache" / "ms-playwright"), str(Path.home() / "Library" / "Caches" / "ms-playwright")]
    for root in filter(None, roots):
        for ff in sorted(Path(root).glob("ffmpeg-*/ffmpeg-*")):
            if ff.suffix in ("", ".exe"):
                r = subprocess.run([str(ff), "-y", "-loglevel", "error", "-i", str(src_file), "-c:v", "libvpx-vp9", "-crf", "40", "-b:v", "0",
                                    "-deadline", "good", "-cpu-used", "4", "-row-mt", "1", "-an", str(dest)], capture_output=True)
                if r.returncode == 0 and dest.exists():
                    return True
    return False


if not compress(src, out / "demo.webm"):
    shutil.copyfile(src, out / "demo.webm")
vtt = ["WEBVTT", ""]
cue_list: list = []
chapters = []
for k, (t, d) in enumerate(cues):
    nxt = cues[k + 1][0] if k + 1 < len(cues) else min(end, t + 8)
    vtt += [f"{k + 1}", f"{ts(t)} --> {ts(nxt)}", f"<b>{html.escape(d['title'])}</b>", html.escape(d["text"]), ""]
    chapters.append((t, d))
    cue_list.append([round(t, 3), round(nxt, 3), d["title"], d["text"]])
(out / "demo.vtt").write_text("\n".join(vtt), encoding="utf-8")

items = "\n".join(f'<li><button data-t="{t:.2f}"><span class="n">{k + 1}</span><span><b>{html.escape(d["title"])}</b><br><small>{html.escape(d["text"])}</small></span></button></li>'
                  for k, (t, d) in enumerate(chapters))
(out / "index.html").write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Marketplace landscape: guided tour</title>
<style>
:root {{ color-scheme: light dark; --bg: #f9f9f7; --fg: #0b0b0b; --mut: #52514e; --line: #c3c2b7; --acc: #2a78d6; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg: #0d0d0d; --fg: #f0efec; --mut: #c3c2b7; --line: #383835; --acc: #3987e5; }} }}
body {{ margin: 0; background: var(--bg); color: var(--fg); font: 15px/1.5 system-ui, "Segoe UI", sans-serif; }}
main {{ max-width: 1180px; margin: 0 auto; padding: 16px; display: grid; gap: 16px; grid-template-columns: minmax(0, 2fr) minmax(260px, 1fr); }}
@media (max-width: 860px) {{ main {{ grid-template-columns: 1fr; }} }}
h1 {{ font-size: 20px; margin: 0 0 4px; grid-column: 1 / -1; }} p.sub {{ color: var(--mut); margin: 0; grid-column: 1 / -1; }}
video {{ width: 100%; border: 1px solid var(--line); border-radius: 10px; background: #000; }}
.bar {{ display: flex; gap: 8px; align-items: center; margin-top: 8px; color: var(--mut); font-size: 13px; }} select {{ font: inherit; color: var(--fg); background: var(--bg); border: 1px solid var(--line); border-radius: 6px; padding: 3px 6px; }}
ol {{ list-style: none; margin: 0; padding: 0; max-height: 70vh; overflow: auto; border: 1px solid var(--line); border-radius: 10px; }}
li button {{ all: unset; box-sizing: border-box; display: flex; gap: 10px; width: 100%; padding: 8px 10px; cursor: pointer; border-bottom: 1px solid var(--line); }}
li button:hover, li button:focus-visible {{ background: color-mix(in srgb, var(--acc) 12%, transparent); }} li.on button {{ background: color-mix(in srgb, var(--acc) 18%, transparent); }}
.n {{ flex: none; width: 22px; height: 22px; border-radius: 50%; background: var(--acc); color: #fff; font-size: 12px; display: grid; place-items: center; }} small {{ color: var(--mut); }}
</style></head><body><main>
<h1>Marketplace landscape: guided tour</h1>
<p class="sub">A two-minute walkthrough recorded with Playwright from the bundled sample data. Use the video controls or jump to a step. Each step’s caption is in the picture; CC adds the same text as subtitles.</p>
<div><video id="v" controls preload="metadata" poster="steps/01-welcome.jpg"><source src="demo.webm" type="video/webm"></video>
<div class="bar"><label>Speed <select id="sp"><option>0.75</option><option selected>1</option><option>1.25</option><option>1.5</option><option>2</option></select></label><span>Keyboard: space play/pause, ← → seek, c captions, f full screen. <a href="demo.vtt" download>Download captions (.vtt)</a></span></div></div>
<ol id="ch">{items}</ol>
</main>
<script>
// Captions are added in script (not a <track src>) so they also work when this page is opened straight from disk.
const CUES = {json.dumps(cue_list)};
const v = document.getElementById('v');
const track = v.addTextTrack('captions', 'English', 'en');
for (const [s, e, title, text] of CUES) track.addCue(new VTTCue(s, e, title + ': ' + text));
track.mode = 'hidden';  // the step caption is already in the picture; CC adds the same text as subtitles
const items = [...document.querySelectorAll('#ch li')], starts = [...document.querySelectorAll('#ch button')].map(b => +b.dataset.t);
document.getElementById('ch').addEventListener('click', e => {{ const b = e.target.closest('button'); if (b) {{ v.currentTime = +b.dataset.t; v.play(); }} }});
document.getElementById('sp').addEventListener('change', e => {{ v.playbackRate = +e.target.value; }});
v.addEventListener('timeupdate', () => {{ let k = 0; starts.forEach((t, i) => {{ if (v.currentTime >= t - 0.05) k = i; }}); items.forEach((li, i) => li.classList.toggle('on', i === k)); }});
addEventListener('keydown', e => {{ if (e.target.tagName === 'SELECT') return;
  if (e.key === 'c') {{ track.mode = track.mode === 'showing' ? 'hidden' : 'showing'; }}
  else if (e.key === 'f') {{ v.requestFullscreen && v.requestFullscreen(); }}
  else if (e.key === ' ' && e.target === document.body) {{ e.preventDefault(); v.paused ? v.play() : v.pause(); }}
  else if (e.key === 'ArrowRight' && e.target === document.body) v.currentTime += 5; else if (e.key === 'ArrowLeft' && e.target === document.body) v.currentTime -= 5; }});
</script></body></html>
""", encoding="utf-8")

print(f"{len(cues)} steps, {end:.0f}s video")
for f in sorted(out.rglob("*")):
    if f.is_file():
        print(f"  {f.relative_to(out)}: {f.stat().st_size / 1e3:.0f} KB")
