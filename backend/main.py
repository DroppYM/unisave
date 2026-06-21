import os
import shutil
import uuid
import subprocess
import re
import time
import json
import urllib.request
from pathlib import Path
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
import uvicorn

app = FastAPI(title="UniSave")

BASE_DIR = Path(__file__).parent.resolve()
DOWNLOADS_DIR = BASE_DIR / "downloads"
DOWNLOADS_DIR.mkdir(exist_ok=True)
TEMPLATES_DIR = BASE_DIR / "templates"
TEMPLATES_DIR.mkdir(exist_ok=True)

# ---------- Utility ----------

def sanitize_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*]', '_', name)
    name = name.strip('._ ')
    return name[:200] if len(name) > 200 else name


def get_ffmpeg_path() -> str:
    p = shutil.which("ffmpeg")
    if p:
        return p
    la = os.environ.get("LOCALAPPDATA", "")
    wb = Path(la) / "Microsoft" / "WinGet" / "Packages"
    if wb.exists():
        for f in wb.rglob("ffmpeg.exe"):
            return str(f)
    for p in [r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\ProgramData\chocolatey\bin\ffmpeg.exe"]:
        if os.path.isfile(p):
            return p
    return "ffmpeg"


FFMPEG_PATH = get_ffmpeg_path()


def get_spotdl_path() -> str:
    p = shutil.which("spotdl")
    if p:
        return p
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Packages" / "PythonSoftwareFoundation.Python.3.12_qbz5n2kfra8p0" / "LocalCache" / "local-packages" / "Python312" / "Scripts" / "spotdl.exe",
        Path(os.environ.get("APPDATA", "")) / "Python" / "Python312" / "Scripts" / "spotdl.exe",
        Path(os.path.expanduser("~")) / "AppData" / "Roaming" / "Python" / "Python312" / "Scripts" / "spotdl.exe",
        Path(os.path.expanduser("~")) / "AppData" / "Local" / "Programs" / "Python" / "Python312" / "Scripts" / "spotdl.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return "spotdl"


SPOTDL_PATH = get_spotdl_path()


def cleanup_old_files():
    now = time.time()
    for f in DOWNLOADS_DIR.iterdir():
        if f.is_file() and now - f.stat().st_mtime > 1800:
            try:
                f.unlink()
            except:
                pass


# ---------- YouTube Scan ----------

def scan_youtube(url: str) -> dict:
    try:
        import yt_dlp
        opts = {
            'quiet': True,
            'no_warnings': True,
            'ffmpeg_location': FFMPEG_PATH,
            'no_download': True,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if info is None:
                raise HTTPException(status_code=500, detail="Failed to get video info")

            video_formats = []
            audio_formats = []

            if 'formats' in info:
                for f in info['formats']:
                    vcodec = f.get('vcodec') or 'none'
                    acodec = f.get('acodec') or 'none'
                    
                    if vcodec != 'none' and acodec == 'none':
                        video_formats.append({
                            'resolution': f.get('height') or 0,
                            'fps': f.get('fps') or 0,
                            'ext': f.get('ext') or '',
                            'note': f.get('format_note') or '',
                            'vcodec': vcodec,
                            'filesize': f.get('filesize') or f.get('filesize_approx') or 0,
                            'format_id': f.get('format_id') or '',
                        })
                    
                    if vcodec == 'none' and acodec != 'none':
                        audio_formats.append({
                            'abr': f.get('abr') or 0,
                            'ext': f.get('ext') or '',
                            'acodec': acodec,
                            'note': f.get('format_note') or '',
                            'filesize': f.get('filesize') or f.get('filesize_approx') or 0,
                            'format_id': f.get('format_id') or '',
                        })
            
            seen_res = set()
            unique_video = []
            for v in sorted(video_formats, key=lambda x: x['resolution'], reverse=True):
                r = v['resolution']
                if r not in seen_res:
                    seen_res.add(r)
                    unique_video.append(v)
            
            seen_abr = set()
            unique_audio = []
            for a in sorted(audio_formats, key=lambda x: x['abr'], reverse=True):
                ab = a['abr']
                if ab not in seen_abr and ab > 0:
                    seen_abr.add(ab)
                    unique_audio.append(a)

            return {
                'title': info.get('title', 'Unknown'),
                'duration': info.get('duration', 0),
                'thumbnail': info.get('thumbnail', ''),
                'channel': info.get('channel', ''),
                'video_formats': unique_video[:12],
                'audio_formats': unique_audio[:6],
            }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Scan failed: {str(e)[:300]}")


# ---------- Spotify Scan ----------

def scan_spotify(url: str) -> dict:
    """Scan a Spotify URL using oEmbed API (no auth needed)."""
    try:
        oembed_url = f"https://open.spotify.com/oembed?url={url}"
        req = urllib.request.Request(oembed_url, headers={'User-Agent': 'Mozilla/5.0'})
        
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as e:
            raise HTTPException(status_code=400, detail=f"Could not fetch Spotify info: {e.code}")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Spotify scan failed: {str(e)[:200]}")

        title = data.get('title', 'Unknown')
        thumbnail = data.get('thumbnail_url', '')
        
        # Title usually comes as "Artist - Track" from oEmbed
        return {
            'title': title,
            'thumbnail': thumbnail,
            'type': 'track',
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Spotify scan failed: {str(e)[:300]}")


# ---------- YouTube Download ----------

def download_youtube(url: str, fmt: str, quality: str) -> dict:
    unique_id = str(uuid.uuid4())[:8]
    try:
        import yt_dlp
        yt_opts = {
            'outtmpl': str(DOWNLOADS_DIR / f"{unique_id}_%(title)s.%(ext)s"),
            'quiet': True,
            'no_warnings': True,
            'ffmpeg_location': FFMPEG_PATH,
        }
        if fmt == 'mp3':
            yt_opts['format'] = 'bestaudio/best'
            yt_opts['postprocessors'] = [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': quality or '192',
            }]
        else:
            if quality and quality.isdigit():
                yt_opts['format'] = f'bestvideo[height<={quality}]+bestaudio/best[height<={quality}]'
            else:
                yt_opts['format'] = 'bestvideo+bestaudio/best'
            yt_opts['merge_output_format'] = 'mp4'

        with yt_dlp.YoutubeDL(yt_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if info is None:
                raise HTTPException(status_code=500, detail="Failed")
            title = info.get('title', 'video')

            time.sleep(0.5)
            
            files = sorted(
                [f for f in DOWNLOADS_DIR.iterdir() if f.is_file() and f.name.startswith(unique_id)],
                key=lambda f: f.stat().st_mtime,
                reverse=True,
            )
            
            if not files:
                files = sorted(
                    [f for f in DOWNLOADS_DIR.iterdir() if f.is_file()],
                    key=lambda f: f.stat().st_mtime,
                    reverse=True,
                )[:3]
            
            if not files:
                raise HTTPException(status_code=500, detail="No output file")

            f = files[0]
            return {
                'filepath': str(f),
                'title': sanitize_filename(title),
                'ext': f.suffix.lstrip('.') or fmt,
            }
    except HTTPException:
        raise
    except Exception as e:
        m = str(e)
        if 'private' in m.lower():
            raise HTTPException(status_code=400, detail="Private video")
        if 'unavailable' in m.lower() or 'Video unavailable' in m:
            raise HTTPException(status_code=400, detail="Video unavailable")
        raise HTTPException(status_code=500, detail=f"YouTube error: {m[:300]}")


# ---------- Spotify Download ----------

def download_spotify(url: str) -> dict:
    try:
        if not os.path.isfile(SPOTDL_PATH):
            raise HTTPException(status_code=500, detail="spotdl not found")

        for old in DOWNLOADS_DIR.glob("*.mp3"):
            try:
                old.unlink()
            except:
                pass

        cmd = [
            SPOTDL_PATH,
            url,
            "--output",
            str(DOWNLOADS_DIR / "{artist} - {title}"),
            "--overwrite",
            "skip",
        ]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=str(DOWNLOADS_DIR))

        mp3s = sorted(DOWNLOADS_DIR.glob("*.mp3"), key=lambda f: f.stat().st_mtime, reverse=True)

        if not mp3s:
            for d in [x for x in DOWNLOADS_DIR.iterdir() if x.is_dir()]:
                mp3s = sorted(d.glob("*.mp3"), key=lambda f: f.stat().st_mtime, reverse=True)
                if mp3s:
                    src = mp3s[0]
                    dst = DOWNLOADS_DIR / src.name
                    shutil.move(str(src), str(dst))
                    mp3s = [dst]
                    break

        if not mp3s:
            err = (result.stderr or result.stdout or "No output").strip()
            raise HTTPException(status_code=500, detail=f"Spotify failed: {err[:300]}")

        f = mp3s[0]
        return {'filepath': str(f), 'title': sanitize_filename(f.stem)}

    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="Download timed out (5 min)")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Spotify error: {str(e)[:300]}")


# ---------- API Endpoints ----------

@app.get("/", response_class=HTMLResponse)
async def index():
    p = TEMPLATES_DIR / "index.html"
    if p.exists():
        return p.read_text(encoding="utf-8")
    return HTMLResponse("<h1>Frontend not found</h1>")


@app.post("/api/scan/youtube")
async def scan_youtube_ep(url: str = Query(...)):
    return scan_youtube(url)


@app.post("/api/scan/spotify")
async def scan_spotify_ep(url: str = Query(...)):
    return scan_spotify(url)


@app.post("/api/download/youtube")
async def youtube_download_ep(
    url: str = Query(...),
    format: str = Query("mp4", pattern="^(mp4|mp3)$"),
    quality: str = Query("1080"),
):
    cleanup_old_files()
    result = download_youtube(url, format, quality)
    filename = f"{result['title']}.{result['ext']}"
    return FileResponse(
        result['filepath'],
        media_type='application/octet-stream',
        filename=filename,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"; filename*=UTF-8\'\'{filename}'
        },
    )


@app.post("/api/download/spotify")
async def spotify_download_ep(url: str = Query(...)):
    cleanup_old_files()
    result = download_spotify(url)
    filename = f"{result['title']}.mp3"
    return FileResponse(
        result['filepath'],
        media_type='application/octet-stream',
        filename=filename,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"; filename*=UTF-8\'\'{filename}'
        },
    )


@app.post("/api/detect")
async def detect_url(url: str = Query(...)):
    u = url.lower().strip()
    if "youtu" in u:
        return {"type": "youtube"}
    elif "spotify" in u:
        return {"type": "spotify"}
    raise HTTPException(status_code=400, detail="Unsupported URL")


if __name__ == "__main__":
    print(f"FFmpeg: {FFMPEG_PATH}")
    print(f"Spotdl: {SPOTDL_PATH} (exists: {os.path.isfile(SPOTDL_PATH)})")
    print(f"Starting on http://localhost:8000")
    uvicorn.run(app, host="0.0.0.0", port=8000)