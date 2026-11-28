#!/usr/bin/env python3
"""
Local Review & Preview Dashboard for LiveClip.
Run via:
  python3 liveclip.py --dashboard
or:
  python3 dashboard.py [--clips-dir clips] [--port 8765]
"""

import argparse
import json
import mimetypes
import re
import shutil
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def _favorites_file(clips_root: Path) -> Path:
    return clips_root / ".favorites.json"


def load_favorites(clips_root: Path) -> set[str]:
    fp = _favorites_file(clips_root)
    if not fp.exists():
        return set()
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return set(str(x) for x in data)
    except Exception:
        pass
    return set()


def save_favorites(clips_root: Path, favs: set[str]):
    clips_root.mkdir(parents=True, exist_ok=True)
    _favorites_file(clips_root).write_text(json.dumps(sorted(favs), indent=2), encoding="utf-8")


def _parse_clip_txt(txt_path: Path) -> dict:
    info = {"title": "", "description": "", "hashtags": "", "raw": ""}
    if not txt_path.exists():
        return info
    try:
        raw = txt_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return info
    info["raw"] = raw

    m_title = re.search(r"\[1\]\s*(.+)", raw)
    if m_title:
        info["title"] = m_title.group(1).strip()

    m_desc = re.search(r"READY-TO-POST DESCRIPTION:\s*\n(.*?)\n={10,}", raw, re.DOTALL)
    if m_desc:
        info["description"] = m_desc.group(1).strip()

    m_tags = re.search(r"YouTube\s*:\s*(.+)", raw)
    if m_tags:
        info["hashtags"] = m_tags.group(1).strip()
    return info


def scan_clips(clips_root: Path) -> list[dict]:
    items = []
    if not clips_root.exists():
        return items

    favs = load_favorites(clips_root)
    for mp4 in sorted(clips_root.rglob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True):
        rel = mp4.relative_to(clips_root)
        if rel.parts and rel.parts[0] == "upload_ready":
            continue
        folder = rel.parts[0] if len(rel.parts) > 1 else "root"
        txt_path = mp4.with_suffix(".txt")
        thumb_path = mp4.with_name(mp4.stem + "_thumb.jpg")
        meta = _parse_clip_txt(txt_path)

        m_score = re.search(r"score(\d+(?:\.\d+)?)", mp4.stem)
        score = float(m_score.group(1)) if m_score else 0.0
        m_ts = re.search(r"_(\d{2}-\d{2}-\d{2})_", mp4.stem)
        clock_ts = m_ts.group(1).replace("-", ":") if m_ts else ""
        ts_sec = 0
        if clock_ts:
            parts = [int(x) for x in clock_ts.split(":")]
            ts_sec = parts[0] * 3600 + parts[1] * 60 + parts[2]

        rel_posix = rel.as_posix()
        items.append({
            "rel_path": rel_posix,
            "folder": folder,
            "filename": mp4.name,
            "size_mb": round(mp4.stat().st_size / (1024 * 1024), 1),
            "mtime": mp4.stat().st_mtime,
            "score": score,
            "timestamp": clock_ts,
            "ts_sec": ts_sec,
            "favorite": rel_posix in favs,
            "thumb": thumb_path.relative_to(clips_root).as_posix() if thumb_path.exists() else "",
            "title": meta["title"] or mp4.stem,
            "description": meta["description"],
            "hashtags": meta["hashtags"],
            "raw_txt": meta["raw"],
        })
    return items


def export_favorites(clips_root: Path) -> int:
    favs = load_favorites(clips_root)
    out_dir = clips_root / "upload_ready"
    out_dir.mkdir(parents=True, exist_ok=True)
    exported = 0
    for rel in sorted(favs):
        src = (clips_root / rel).resolve()
        try:
            src.relative_to(clips_root.resolve())
        except ValueError:
            continue
        if not src.is_file():
            continue
        for p in (src, src.with_suffix(".txt"), src.with_name(src.stem + "_thumb.jpg")):
            if p.exists():
                shutil.copy2(str(p), str(out_dir / p.name))
        exported += 1
    return exported


HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>LiveClip Review Dashboard</title>
<style>
  :root {
    --bg: #0b0e14; --card: #151a24; --border: #252c3d; --text: #edf2f7;
    --muted: #94a3b8; --accent: #facc15; --danger: #ef4444; --ok: #22c55e;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); }
  header { position: sticky; top: 0; z-index: 10; background: rgba(11,14,20,0.94); backdrop-filter: blur(10px); border-bottom: 1px solid var(--border); padding: 14px 24px; display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap; }
  h1 { margin: 0; font-size: 20px; display: flex; align-items: center; gap: 10px; }
  .badge { background: var(--accent); color: #111; font-weight: 800; font-size: 12px; padding: 2px 8px; border-radius: 999px; }
  .controls { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  select, .ctrl-btn { background: var(--card); color: var(--text); border: 1px solid var(--border); padding: 7px 12px; border-radius: 8px; font-size: 13px; font-weight: 600; cursor: pointer; }
  .ctrl-btn.active { background: rgba(250,204,21,0.18); border-color: var(--accent); color: var(--accent); }
  .ctrl-btn.export { background: var(--ok); color: #052e16; border-color: var(--ok); }
  .ctrl-btn.compile { background: #6366f1; color: #fff; border-color: #6366f1; }
  .ctrl-btn:disabled { opacity: 0.55; cursor: wait; }
  .tabs { display: flex; gap: 8px; flex-wrap: wrap; padding: 14px 24px 0; }
  .tab { background: var(--card); color: var(--muted); border: 1px solid var(--border); padding: 6px 14px; border-radius: 999px; cursor: pointer; font-size: 13px; font-weight: 600; }
  .tab.active { background: var(--accent); color: #111; border-color: var(--accent); }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(310px, 1fr)); gap: 18px; padding: 20px 24px 40px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; overflow: hidden; display: flex; flex-direction: column; }
  .card.fav { border-color: var(--accent); box-shadow: 0 0 0 1px rgba(250,204,21,0.35); }
  .video-wrap { background: #000; aspect-ratio: 9/16; max-height: 440px; display: flex; align-items: center; justify-content: center; }
  video { width: 100%; height: 100%; object-fit: contain; background: #000; }
  .body { padding: 12px 14px 14px; display: flex; flex-direction: column; gap: 8px; flex: 1; }
  .meta { display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: var(--muted); gap: 8px; }
  .score { background: rgba(250,204,21,0.16); color: var(--accent); font-weight: 700; padding: 2px 8px; border-radius: 6px; }
  .title { font-weight: 700; font-size: 14px; line-height: 1.35; }
  .tags { font-size: 12px; color: #60a5fa; word-break: break-word; }
  .actions { display: flex; gap: 8px; margin-top: auto; padding-top: 6px; }
  button.btn { flex: 1; padding: 8px 10px; border-radius: 8px; border: 1px solid var(--border); background: #1e2636; color: var(--text); font-weight: 600; font-size: 12px; cursor: pointer; }
  button.btn:hover { background: #283247; }
  button.btn-star { flex: 0 0 auto; font-size: 14px; padding: 6px 11px; }
  button.btn-star.on { background: rgba(250,204,21,0.2); border-color: var(--accent); color: var(--accent); }
  button.btn-del { background: rgba(239,68,68,0.14); color: #fca5a5; border-color: rgba(239,68,68,0.35); flex: 0 0 auto; }
  button.btn-del:hover { background: var(--danger); color: #fff; }
  .empty { text-align: center; padding: 80px 20px; color: var(--muted); }
  #toast { position: fixed; bottom: 20px; right: 20px; background: var(--ok); color: #052e16; font-weight: 700; padding: 10px 16px; border-radius: 10px; display: none; box-shadow: 0 8px 24px rgba(0,0,0,0.4); }
</style>
</head>
<body>
<header>
  <h1>LiveClip Review Dashboard <span class="badge" id="countBadge">0 clips</span></h1>
  <div class="controls">
    <select id="sortBy" onchange="render()">
      <option value="score">Sort: Highest Score</option>
      <option value="newest">Sort: Newest</option>
      <option value="time">Sort: Stream Timestamp</option>
    </select>
    <button class="ctrl-btn" id="favOnlyBtn" onclick="toggleFavOnly()">★ Favorites Only</button>
    <button class="ctrl-btn compile" id="compileBtn" onclick="compileClips()">Compile Top Clips</button>
    <button class="ctrl-btn export" onclick="exportFavs()">Export Favorites</button>
    <button class="ctrl-btn" onclick="loadClips()">Refresh</button>
  </div>
</header>
<div class="tabs" id="tabs"></div>
<div class="grid" id="grid"></div>
<div id="toast">Copied!</div>
<script>
let allClips = [];
let activeFolder = "ALL";
let favOnly = false;

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(window._t);
  window._t = setTimeout(() => el.style.display = "none", 2200);
}

async function loadClips() {
  const res = await fetch("/api/clips");
  allClips = await res.json();
  render();
}

function toggleFavOnly() {
  favOnly = !favOnly;
  document.getElementById("favOnlyBtn").classList.toggle("active", favOnly);
  render();
}

function render() {
  const folders = ["ALL", ...Array.from(new Set(allClips.map(c => c.folder)))];
  if (!folders.includes(activeFolder)) activeFolder = "ALL";
  document.getElementById("tabs").innerHTML = folders.map(f =>
    `<button class="tab ${f === activeFolder ? 'active' : ''}" onclick="setFolder('${f.replace(/'/g, "\\'")}')">${f === 'ALL' ? 'All Streams' : f}</button>`
  ).join("");

  let shown = activeFolder === "ALL" ? [...allClips] : allClips.filter(c => c.folder === activeFolder);
  if (favOnly) shown = shown.filter(c => c.favorite);

  const sortMode = document.getElementById("sortBy").value;
  if (sortMode === "score") shown.sort((a, b) => b.score - a.score || b.mtime - a.mtime);
  else if (sortMode === "time") shown.sort((a, b) => a.ts_sec - b.ts_sec);
  else shown.sort((a, b) => b.mtime - a.mtime);

  const favCount = allClips.filter(c => c.favorite).length;
  document.getElementById("countBadge").textContent = `${shown.length} clip${shown.length === 1 ? '' : 's'} · ★ ${favCount}`;

  const grid = document.getElementById("grid");
  if (!shown.length) {
    grid.innerHTML = `<div class="empty">No clips match this filter.</div>`;
    return;
  }

  grid.innerHTML = shown.map((c, idx) => `
    <div class="card ${c.favorite ? 'fav' : ''}">
      <div class="video-wrap">
        <video controls preload="metadata" ${c.thumb ? `poster="/media/${encodeURI(c.thumb)}"` : ''} src="/media/${encodeURI(c.rel_path)}"></video>
      </div>
      <div class="body">
        <div class="meta">
          <span>${c.folder}${c.timestamp ? ' · ' + c.timestamp : ''} · ${c.size_mb} MB</span>
          <span class="score">Score ${c.score}</span>
        </div>
        <div class="title">${escapeHtml(c.title)}</div>
        ${c.hashtags ? `<div class="tags">${escapeHtml(c.hashtags)}</div>` : ''}
        <div class="actions">
          <button class="btn btn-star ${c.favorite ? 'on' : ''}" title="Toggle Favorite" onclick="toggleFavorite('${encodeURIComponent(c.rel_path)}')">${c.favorite ? '★' : '☆'}</button>
          <button class="btn" onclick="copyPost(${idx})">Copy Title & Tags</button>
          <button class="btn btn-del" onclick="deleteClip('${encodeURIComponent(c.rel_path)}')">Delete</button>
        </div>
      </div>
    </div>
  `).join("");
  window._shownClips = shown;
}

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
}

function setFolder(f) { activeFolder = f; render(); }

async function toggleFavorite(encodedPath) {
  const res = await fetch("/api/favorite?path=" + encodedPath, { method: "POST" });
  if (res.ok) { await loadClips(); }
}

async function exportFavs() {
  const res = await fetch("/api/export-favorites", { method: "POST" });
  if (res.ok) {
    const data = await res.json();
    toast(data.exported ? `Exported ${data.exported} clip(s) to clips/upload_ready/` : "Star at least 1 clip first!");
  }
}

async function compileClips() {
  let folder = activeFolder;
  if (folder === "ALL") {
    const counts = {};
    for (const c of allClips) {
      if (!c.filename.startsWith("compilation_")) counts[c.folder] = (counts[c.folder] || 0) + 1;
    }
    const eligible = Object.keys(counts).find(k => counts[k] >= 2);
    if (!eligible) { toast("Need at least 2 clips in a stream folder to compile!"); return; }
    folder = eligible;
  }
  const btn = document.getElementById("compileBtn");
  const prev = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Compiling...";
  try {
    const res = await fetch("/api/compile?folder=" + encodeURIComponent(folder) + "&top=8", { method: "POST" });
    const data = await res.json();
    if (res.ok && data.ok) {
      toast(`Compiled ${data.file} + chapters!`);
      await loadClips();
    } else {
      alert(data.error || "Compilation failed (need at least 2 clips in this folder).");
    }
  } catch (e) {
    alert("Compilation error: " + e);
  } finally {
    btn.disabled = false;
    btn.textContent = prev;
  }
}

async function copyPost(idx) {
  const c = window._shownClips[idx];
  const text = c.description || (c.title + (c.hashtags ? "\\n\\n" + c.hashtags : ""));
  await navigator.clipboard.writeText(text);
  toast("Copied ready-to-post caption!");
}

async function deleteClip(encodedPath) {
  if (!confirm("Delete this clip and its metadata/thumbnail?")) return;
  const res = await fetch("/api/delete?path=" + encodedPath, { method: "POST" });
  if (res.ok) { toast("Deleted clip"); loadClips(); }
  else { alert("Failed to delete clip."); }
}

loadClips();
</script>
</body>
</html>
"""


def make_handler(clips_root: Path):
    clips_root = clips_root.resolve()

    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _safe_path(self, rel_str: str) -> Path | None:
            rel_clean = urllib.parse.unquote(rel_str).lstrip("/")
            candidate = (clips_root / rel_clean).resolve()
            try:
                candidate.relative_to(clips_root)
            except ValueError:
                return None
            return candidate

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                body = HTML_PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if parsed.path == "/api/clips":
                data = json.dumps(scan_clips(clips_root)).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if parsed.path.startswith("/media/"):
                target = self._safe_path(parsed.path[len("/media/"):])
                if not target or not target.is_file():
                    self.send_error(404)
                    return
                ctype, _ = mimetypes.guess_type(str(target))
                ctype = ctype or "application/octet-stream"
                file_size = target.stat().st_size
                range_hdr = self.headers.get("Range")
                if range_hdr and range_hdr.startswith("bytes="):
                    start_s, _, end_s = range_hdr[6:].partition("-")
                    start = int(start_s) if start_s else 0
                    end = int(end_s) if end_s else file_size - 1
                    end = min(end, file_size - 1)
                    length = max(0, end - start + 1)
                    self.send_response(206)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                    self.send_header("Content-Length", str(length))
                    self.end_headers()
                    with open(target, "rb") as f:
                        f.seek(start)
                        remaining = length
                        while remaining > 0:
                            chunk = f.read(min(65536, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                else:
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", str(file_size))
                    self.end_headers()
                    with open(target, "rb") as f:
                        while True:
                            chunk = f.read(65536)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                return

            self.send_error(404)

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/api/favorite":
                qs = urllib.parse.parse_qs(parsed.query)
                rel = urllib.parse.unquote((qs.get("path") or [""])[0]).lstrip("/")
                target = self._safe_path(rel)
                if not target or not target.is_file():
                    self.send_error(400)
                    return
                rel_posix = target.relative_to(clips_root).as_posix()
                favs = load_favorites(clips_root)
                if rel_posix in favs:
                    favs.remove(rel_posix)
                    is_fav = False
                else:
                    favs.add(rel_posix)
                    is_fav = True
                save_favorites(clips_root, favs)
                payload = json.dumps({"ok": True, "favorite": is_fav}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            if parsed.path == "/api/export-favorites":
                count = export_favorites(clips_root)
                payload = json.dumps({"ok": True, "exported": count}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            if parsed.path == "/api/compile":
                qs = urllib.parse.parse_qs(parsed.query)
                folder = (qs.get("folder") or [""])[0].strip()
                try:
                    top_n = max(2, min(20, int((qs.get("top") or ["8"])[0])))
                except ValueError:
                    top_n = 8
                target_dir = clips_root if folder in ("", "root") else self._safe_path(folder)
                if not target_dir or not target_dir.is_dir():
                    payload = json.dumps({"ok": False, "error": "Invalid stream folder."}).encode("utf-8")
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                import liveclip as lc_mod
                out_mp4 = lc_mod.build_best_of_compilation(target_dir, top_n=top_n)
                if out_mp4 and out_mp4.exists():
                    payload = json.dumps({"ok": True, "file": out_mp4.name, "folder": target_dir.name}).encode("utf-8")
                    self.send_response(200)
                else:
                    payload = json.dumps({"ok": False, "error": "Need at least 2 clips in this folder to compile."}).encode("utf-8")
                    self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            if parsed.path == "/api/delete":
                qs = urllib.parse.parse_qs(parsed.query)
                rel = (qs.get("path") or [""])[0]
                target = self._safe_path(rel)
                if not target or not target.is_file() or target.suffix.lower() != ".mp4":
                    self.send_error(400)
                    return
                rel_posix = target.relative_to(clips_root).as_posix()
                favs = load_favorites(clips_root)
                if rel_posix in favs:
                    favs.remove(rel_posix)
                    save_favorites(clips_root, favs)
                for p in (target, target.with_suffix(".txt"), target.with_name(target.stem + "_thumb.jpg")):
                    if p.exists():
                        try:
                            p.unlink()
                        except OSError:
                            pass
                scores_file = target.parent / "scores.json"
                if scores_file.exists():
                    try:
                        entries = json.loads(scores_file.read_text(encoding="utf-8"))
                        if isinstance(entries, list):
                            entries = [e for e in entries if e.get("filename") != target.name]
                            scores_file.write_text(json.dumps(entries, indent=2), encoding="utf-8")
                    except Exception:
                        pass
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok": true}')
                return
            self.send_error(404)

    return DashboardHandler


def run_dashboard(clips_dir: str = "clips", port: int = 8765):
    clips_root = Path(clips_dir).resolve()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(clips_root))
    print(f"\n[Dashboard] LiveClip Review Dashboard running at http://127.0.0.1:{port}")
    print(f"[Dashboard] Serving clips from: {clips_root}")
    print("[Dashboard] Press Ctrl+C to stop.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[Dashboard] Stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="LiveClip Local Review Dashboard")
    p.add_argument("--clips-dir", default="clips", help="Clips directory (default: clips)")
    p.add_argument("--port", type=int, default=8765, help="Port (default: 8765)")
    a = p.parse_args()
    run_dashboard(clips_dir=a.clips_dir, port=a.port)
