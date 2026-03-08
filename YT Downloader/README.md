# YouTube Downloader (Flask + HTML/CSS/JS)

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open: `http://127.0.0.1:5000`

## Deploy on Render

1. Push this folder to GitHub.
2. In Render, create a new **Web Service** from that repo.
3. Use:
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app`
4. Or keep `render.yaml` in the project and use Render Blueprint deploy.

Notes for Render:
- The folder picker (`Browse...`) is disabled on Render (no desktop GUI).
- Files saved on Render are ephemeral and may be removed on restart.

## Notes

- This app is for educational/personal use.
- Download only content you are legally allowed to download.
- Some formats may be video-only or audio-only depending on YouTube stream availability.
