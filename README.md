# UniSave v1.0

Terminal-styled YouTube & Spotify downloader. Black & white Ultrakill aesthetic.

## Features

- **YouTube**: Scan and download videos as MP4 (up to 4K) or MP3 (audio only)
- **Spotify**: Download tracks as MP3 with embedded metadata and cover art
- **Format scanning**: Shows all available video resolutions (H.264/VP9/AV1) and audio streams (Opus/AAC)
- **Auto-cleanup**: Old files deleted after 30 minutes

## Local Setup

```bash
# Install dependencies
pip install -r requirements.txt

# Install ffmpeg (Windows)
winget install ffmpeg

# Run server
cd backend
python main.py
```

Open http://localhost:8000

## Deploy to Cloud

### Option 1: Render.com (Recommended - Free)

1. Push to GitHub
2. Go to https://render.com → New → Web Service
3. Connect your GitHub repo
4. Render auto-detects `render.yaml`
5. Deploy

### Option 2: Railway.app (Free $5/month)

```bash
npm install -g @railway/cli
railway login
railway init
railway up
```

### Option 3: Docker (Any provider)

```bash
docker build -t unisave .
docker run -p 8000:8000 unisave
```

## Tech Stack

- **Backend**: FastAPI + Python
- **Downloads**: yt-dlp (YouTube) + spotdl (Spotify)
- **Conversion**: ffmpeg
- **Frontend**: Vanilla HTML/CSS/JS with Ultrakill terminal aesthetic

## Notes

- For personal use only
- Downloaded content should not be redistributed
- Spotify downloads use YouTube Music as source (via spotdl)