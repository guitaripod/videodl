#!/usr/bin/env python3
"""Tailscale-only video download service. Fronts yt-dlp for an iOS Shortcut.

POST /dl  {"url": "...", "audio": false}   (header: X-Token: <token>)
GET  /dl?url=...&token=...&audio=1
GET  /health
Returns the media file (streamed) with a Content-Disposition filename.
"""
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("VIDEODL_PORT", "8787"))
BIND = os.environ.get("VIDEODL_BIND", "0.0.0.0")
TOKEN = os.environ.get("VIDEODL_TOKEN", "").strip()
MAX_SECONDS = int(os.environ.get("VIDEODL_TIMEOUT", "900"))
MAX_HEIGHT = int(os.environ.get("VIDEODL_MAXHEIGHT", "1080"))
COOKIES = os.environ.get("VIDEODL_COOKIES") or os.path.expanduser("~/.config/videodl/cookies.txt")
YTDLP = os.environ.get("VIDEODL_YTDLP") or os.path.expanduser("~/.local/bin/yt-dlp")
if not os.path.exists(YTDLP):
    YTDLP = "yt-dlp"
UPDATE_CHANNEL = os.environ.get("VIDEODL_UPDATE_CHANNEL", "nightly")
UPDATE_INTERVAL = int(os.environ.get("VIDEODL_UPDATE_INTERVAL", "21600"))
UPDATE_STAMP = os.path.expanduser("~/.config/videodl/last_update")
_update_lock = threading.Lock()
CONTENT_TYPES = {
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
    ".webm": "video/webm", ".mkv": "video/x-matroska",
    ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".opus": "audio/ogg",
}

PAGE = """<!doctype html><html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<title>Download Video</title>
<style>
:root { color-scheme: dark; }
* { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
body { margin: 0; min-height: 100dvh; font: 17px/1.4 -apple-system, system-ui, sans-serif;
  color: #f2f2f7; background: #000;
  padding: max(24px, env(safe-area-inset-top)) 20px max(24px, env(safe-area-inset-bottom));
  display: flex; flex-direction: column; gap: 18px; justify-content: center; max-width: 560px; margin: 0 auto; }
h1 { font-size: 26px; font-weight: 700; margin: 0; letter-spacing: -.02em; }
p.sub { margin: -8px 0 4px; color: #8e8e93; font-size: 15px; }
input { width: 100%; padding: 16px; font-size: 17px; border-radius: 14px; border: none;
  background: #1c1c1e; color: #fff; outline: 2px solid transparent; }
input:focus { outline-color: #0a84ff; }
.row { display: flex; gap: 10px; }
button { flex: 1; padding: 16px; font-size: 17px; font-weight: 600; border: none; border-radius: 14px;
  background: #0a84ff; color: #fff; cursor: pointer; transition: opacity .15s; }
button:active { opacity: .6; }
button.sec { background: #2c2c2e; }
button.ghost { background: transparent; color: #0a84ff; padding: 10px; font-weight: 500; }
#status { min-height: 22px; font-size: 15px; color: #8e8e93; text-align: center; }
#status.err { color: #ff453a; }
#status.ok { color: #30d158; }
.spin { display: inline-block; width: 15px; height: 15px; border: 2px solid #48484a;
  border-top-color: #0a84ff; border-radius: 50%; animation: s .7s linear infinite; vertical-align: -2px; margin-right: 6px; }
@keyframes s { to { transform: rotate(360deg); } }
</style></head><body>
<h1>Download Video</h1>
<p class="sub">Paste a link from YouTube, TikTok, X, Instagram, Reddit… it saves to Files, then you can add it to Photos.</p>
<input id="u" type="url" inputmode="url" autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="https://…">
<button class="ghost" id="paste">Paste from clipboard</button>
<div class="row">
  <button id="video">Download video</button>
  <button class="sec" id="audio">Audio only</button>
</div>
<div id="status"></div>
<iframe id="sink" style="display:none"></iframe>
<script>
const TOKEN = "__TOKEN__";
const u = document.getElementById('u'), st = document.getElementById('status'), sink = document.getElementById('sink');
const qp = new URLSearchParams(location.search).get('u') || new URLSearchParams(location.hash.slice(1)).get('u');
if (qp) u.value = qp;
document.getElementById('paste').onclick = async () => {
  try { u.value = (await navigator.clipboard.readText()).trim(); setStatus(''); }
  catch (e) { setStatus('Clipboard blocked — paste manually.', 'err'); }
};
function setStatus(t, cls) { st.className = cls || ''; st.innerHTML = t; }
function go(audio) {
  const url = u.value.trim();
  if (!/^https?:\\/\\//i.test(url)) { setStatus('Enter a valid http(s) link.', 'err'); return; }
  const dl = '/dl?token=' + encodeURIComponent(TOKEN) + '&url=' + encodeURIComponent(url) + (audio ? '&audio=1' : '');
  setStatus('<span class="spin"></span>Fetching — this can take a bit for long videos…');
  sink.src = dl;
  setTimeout(() => setStatus('If nothing prompts, tap below.<br><a href="' + dl + '" style="color:#0a84ff">Open download →</a>', 'ok'), 4000);
}
document.getElementById('video').onclick = () => go(false);
document.getElementById('audio').onclick = () => go(true);
</script></body></html>"""


def _authorized(headers, query):
    supplied = (
        headers.get("X-Token")
        or (headers.get("Authorization", "").removeprefix("Bearer ").strip() or None)
        or query.get("token", [None])[0]
    )
    return bool(TOKEN) and supplied is not None and hmac.compare_digest(supplied, TOKEN)


def _stale():
    if UPDATE_INTERVAL < 0:
        return False
    try:
        return (time.time() - os.path.getmtime(UPDATE_STAMP)) >= UPDATE_INTERVAL
    except OSError:
        return True


def ensure_updated():
    """Refresh yt-dlp before a download, throttled by VIDEODL_UPDATE_INTERVAL."""
    if not _stale():
        return
    with _update_lock:
        if not _stale():
            return
        try:
            subprocess.run(
                [YTDLP, "--update-to", UPDATE_CHANNEL, "--no-progress"],
                capture_output=True, text=True, timeout=120,
            )
        except Exception:
            pass
        try:
            os.utime(UPDATE_STAMP, None)
        except OSError:
            open(UPDATE_STAMP, "a").close()


def _build_cmd(url, outdir, audio):
    common = [
        YTDLP, "--no-playlist", "--no-warnings", "--restrict-filenames",
        "--socket-timeout", "30", "--retries", "5", "--fragment-retries", "10",
        "--force-ipv4", "--no-progress",
        "--extractor-args", "youtube:player_client=default,ios,tv,web_safari",
        "-o", os.path.join(outdir, "%(title).150B.%(ext)s"),
    ]
    if os.path.isfile(COOKIES) and os.path.getsize(COOKIES) > 0:
        common += ["--cookies", COOKIES]
    if audio:
        return common + ["-x", "--audio-format", "m4a", url]
    # Prefer H.264/AAC in an MP4 container so Apple Photos can play it.
    cap = f"[height<={MAX_HEIGHT}]" if MAX_HEIGHT > 0 else ""
    fmt = f"bv*{cap}+ba/b{cap}/bv*+ba/b"
    return common + [
        "-f", fmt, "-S", "vcodec:h264,res,acodec:m4a,ext:mp4:m4a",
        "--merge-output-format", "mp4", "--remux-video", "mp4", url,
    ]


def _run_ytdlp(url, audio):
    outdir = tempfile.mkdtemp(prefix="videodl_")
    try:
        proc = subprocess.run(
            _build_cmd(url, outdir, audio),
            capture_output=True, text=True, timeout=MAX_SECONDS,
        )
        files = [
            os.path.join(outdir, f)
            for f in os.listdir(outdir)
            if not f.endswith(".part")
        ]
        if proc.returncode != 0 or not files:
            tail = (proc.stderr or proc.stdout or "unknown error").strip().splitlines()
            raise RuntimeError("\n".join(tail[-6:]) or "download failed")
        return outdir, max(files, key=os.path.getsize)
    except Exception:
        shutil.rmtree(outdir, ignore_errors=True)
        raise


class Handler(BaseHTTPRequestHandler):
    server_version = "videodl/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), format % args))

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_request(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        url = query.get("url", [None])[0]
        audio = query.get("audio", ["0"])[0] in ("1", "true", "yes")
        if self.command == "POST":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b""
            if raw:
                text = raw.decode("utf-8", "replace").strip()
                if text.startswith("{"):
                    data = json.loads(text)
                    url = data.get("url", url)
                    audio = bool(data.get("audio", audio))
                else:
                    url = text or url
        return parsed.path, query, url, audio

    def do_GET(self):
        self._dispatch()

    def do_POST(self):
        self._dispatch()

    def _dispatch(self):
        try:
            path, query, url, audio = self._read_request()
        except Exception as exc:
            return self._json(400, {"error": f"bad request: {exc}"})

        if path in ("/", "/ui"):
            return self._serve_page()
        if path == "/health":
            return self._json(200, {"ok": True})
        if path != "/dl":
            return self._json(404, {"error": "not found"})
        if not _authorized(self.headers, query):
            return self._json(401, {"error": "unauthorized"})
        if not url or not re.match(r"^https?://", url, re.I):
            return self._json(400, {"error": "provide an http(s) url"})

        ensure_updated()
        try:
            outdir, filepath = _run_ytdlp(url, audio)
        except subprocess.TimeoutExpired:
            return self._json(504, {"error": "download timed out"})
        except Exception as exc:
            return self._json(502, {"error": str(exc)})

        try:
            self._stream_file(filepath)
        finally:
            shutil.rmtree(outdir, ignore_errors=True)

    def _serve_page(self):
        body = PAGE.replace("__TOKEN__", TOKEN).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _stream_file(self, filepath):
        name = os.path.basename(filepath)
        ext = os.path.splitext(name)[1].lower()
        size = os.path.getsize(filepath)
        quoted = urllib.parse.quote(name)
        self.send_response(200)
        self.send_header("Content-Type", CONTENT_TYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(size))
        self.send_header(
            "Content-Disposition",
            f"attachment; filename=\"{name}\"; filename*=UTF-8''{quoted}",
        )
        self.end_headers()
        with open(filepath, "rb") as fh:
            shutil.copyfileobj(fh, self.wfile, length=1024 * 256)


def _sweep_temp():
    root = tempfile.gettempdir()
    try:
        for name in os.listdir(root):
            if name.startswith("videodl_"):
                shutil.rmtree(os.path.join(root, name), ignore_errors=True)
    except OSError:
        pass


def main():
    if not TOKEN:
        sys.exit("VIDEODL_TOKEN is required")
    _sweep_temp()
    server = _bind_with_retry()
    server.daemon_threads = True
    sys.stderr.write(f"videodl listening on {BIND}:{PORT}\n")
    server.serve_forever()


def _bind_with_retry(attempts=20, delay=3):
    """Tolerate the Tailscale IP not being assigned yet at boot."""
    for i in range(attempts):
        try:
            return ThreadingHTTPServer((BIND, PORT), Handler)
        except OSError as exc:
            if i == attempts - 1:
                raise
            sys.stderr.write(f"bind {BIND}:{PORT} failed ({exc}); retrying…\n")
            time.sleep(delay)
    raise RuntimeError("unreachable")


if __name__ == "__main__":
    main()
