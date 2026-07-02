# videodl

Download any video to your iPhone via an iOS Share-Sheet shortcut (or a web
page). The heavy lifting runs on a home Linux box (`yt-dlp` + `ffmpeg`,
residential IP so YouTube works), reached privately over Tailscale. No cloud,
no open ports, no cost.

```
iPhone (Share Sheet) ──Tailscale──▶ host:8787 /dl ──yt-dlp──▶ streams .mp4 back ──▶ Photos
```

## Backend

Pure-stdlib Python HTTP service, run by a systemd **user** unit
(`videodl.service`, linger enabled so it survives reboot/logout).

- **Binds to the Tailscale IP only** (`VIDEODL_BIND`) — not reachable from the LAN;
  every request is token-gated on top.
- Endpoints:
  - `POST /dl` — URL via JSON `{"url":"...","audio":false}`, raw text body, or
    `?url=` query. Auth via `X-Token`/`Authorization: Bearer`/`?token=`.
  - `GET  /dl?url=...&token=...&audio=1`
  - `GET  /` — web UI (paste a link, download; Add to Home Screen for a PWA)
  - `GET  /health`
- Prefers **H.264/AAC in MP4** so Apple Photos can play it; caps resolution at
  `VIDEODL_MAXHEIGHT` (default 1080). `"audio":true` returns an `.m4a`.
- **Self-updates yt-dlp before a download** (throttled): standalone binary on the
  **nightly** channel (freshest YouTube fixes).
- YouTube 403 hardening: `player_client=default,ios,tv,web_safari` + `--force-ipv4`.
- Cleans its temp dirs per request and sweeps orphans on startup.

### Config (`~/.config/videodl/env`, chmod 600)

| var | default | meaning |
|-----|---------|---------|
| `VIDEODL_TOKEN` | — (required) | shared secret |
| `VIDEODL_BIND` | `0.0.0.0` | listen address (set to the Tailscale IP) |
| `VIDEODL_PORT` | `8787` | |
| `VIDEODL_MAXHEIGHT` | `1080` | max video height; `0` = unlimited |
| `VIDEODL_YTDLP` | `~/.local/bin/yt-dlp` | self-updating binary |
| `VIDEODL_UPDATE_INTERVAL` | `21600` (6h) | update throttle; `0` = every request, `-1` = off |
| `VIDEODL_UPDATE_CHANNEL` | `nightly` | `nightly` \| `stable` |
| `VIDEODL_COOKIES` | `~/.config/videodl/cookies.txt` | Netscape cookie file for gated content |
| `VIDEODL_TIMEOUT` | `900` | per-download wall-clock seconds |

### Cookies (login-gated / age-restricted content)

Export a Netscape `cookies.txt` from a logged-in browser and drop it at
`~/.config/videodl/cookies.txt`. When present and non-empty it's passed to
yt-dlp automatically; otherwise ignored.

### Manage / redeploy
```
ssh <host> systemctl --user status videodl
ssh <host> journalctl --user -u videodl -f
scp videodl.py <host>:~/.local/share/videodl/videodl.py && \
  ssh <host> systemctl --user restart videodl
```

## iOS Share-Sheet shortcut

**Apple removed unsigned-shortcut file import** (macOS 26 / iOS 27:
"Importing unsigned shortcut files is not supported"), so the shortcut is built
by hand once in the Shortcuts app — it then iCloud-syncs to all your devices.

1. **Get Contents of URL** — URL `http://<tailscale-ip>:8787/dl?token=<TOKEN>`,
   Method **POST**, Request Body **JSON**, one field: key `url` = **Shortcut Input**.
2. **Save to Photos Album** (input = Contents of URL).
3. *(optional)* **Quick Look** on Contents of URL to preview when done.
4. Details → enable **Show in Share Sheet**; rename to `Download Video`.

`build_shortcut.py` generates the equivalent WFWorkflow plist — kept for
reference only (unsigned import no longer works; it can't be signed without an
app-exported file).

## Web UI

Zero-install fallback: open `http://<tailscale-ip>:8787` in Safari, paste a link,
Download. Add to Home Screen for an app-like icon.

## Notes

- `yt-dlp` supports ~1000 sites.
- Requires Tailscale active on the phone and the host online.
