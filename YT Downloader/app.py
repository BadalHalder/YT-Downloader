from __future__ import annotations

import os
import re
import threading
import uuid
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, jsonify, render_template, request, send_file
from yt_dlp import YoutubeDL

app = Flask(__name__)
BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = BASE_DIR / "downloads"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
DOWNLOAD_JOBS: dict[str, dict[str, str | int | float | None]] = {}
JOBS_LOCK = threading.Lock()


def is_render_environment() -> bool:
    return os.getenv("RENDER", "").lower() == "true"

def is_valid_youtube_url(url: str) -> bool:
    url = url.strip()
    if not url:
        return False

    parsed = urlparse(url if "://" in url else f"https://{url}")
    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]

    allowed_hosts = {
        "youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
    }
    return host in allowed_hosts


def safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)[:150]


def safe_download_name(title: str, fallback: str = "video") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", (title or "").strip())
    return cleaned[:180] or fallback


def resolve_download_dir(raw_path: str) -> Path:
    if not raw_path:
        return DOWNLOAD_DIR

    chosen = Path(raw_path).expanduser()
    if not chosen.is_absolute():
        chosen = (BASE_DIR / chosen).resolve()
    chosen.mkdir(parents=True, exist_ok=True)
    return chosen


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(1, 1000):
        candidate = path.with_name(f"{stem} ({i}){suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError("Could not allocate unique filename.")


def pick_newest_download(before_files: set[Path], target_dir: Path) -> Path | None:
    after_files = set(target_dir.glob("*"))
    new_files = [p for p in (after_files - before_files) if p.is_file()]
    if not new_files:
        return None
    return max(new_files, key=lambda p: p.stat().st_mtime)


def update_job(job_id: str, **changes) -> None:
    with JOBS_LOCK:
        job = DOWNLOAD_JOBS.get(job_id)
        if not job:
            return
        job.update(changes)


def perform_download(url: str, format_id: str, download_path: str, job_id: str | None = None) -> Path:
    target_dir = resolve_download_dir(download_path)
    progress_hooks = []

    if job_id:
        def hook(data):
            status = data.get("status")
            if status == "downloading":
                downloaded = data.get("downloaded_bytes") or 0
                total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
                progress = int((downloaded / total) * 100) if total else 0
                progress = max(0, min(progress, 99))
                update_job(job_id, progress=progress, message=f"Downloading... {progress}%")
            elif status == "finished":
                update_job(job_id, progress=99, message="Finalizing file...")

        progress_hooks = [hook]

    ydl_opts = {
        "quiet": True,
        "noplaylist": True,
        "format": f"{format_id}/best",
        "outtmpl": str(target_dir / "%(id)s.%(ext)s"),
        "restrictfilenames": True,
        "progress_hooks": progress_hooks,
    }

    files_before = set(target_dir.glob("*"))
    with YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        file_path = Path(ydl.prepare_filename(info))

    if not file_path.exists():
        latest_file = pick_newest_download(files_before, target_dir)
        if latest_file:
            file_path = latest_file
        else:
            stem = safe_filename(f"{info.get('title', 'video')}-{info.get('id', '')}")
            candidates = sorted(target_dir.glob(f"{stem}*"), key=lambda p: p.stat().st_mtime, reverse=True)
            if candidates:
                file_path = candidates[0]
            else:
                raise FileNotFoundError("Downloaded file not found.")

    video_title = safe_download_name(info.get("title", "video"), "video")
    final_name = f"{video_title}{file_path.suffix or ''}"
    final_path = unique_path(target_dir / final_name)
    if final_path != file_path:
        file_path.rename(final_path)
        file_path = final_path

    return file_path


@app.route("/")
def index():
    return render_template("index.html", is_render=is_render_environment())


@app.post("/api/browse-folder")
def browse_folder():
    if is_render_environment():
        return jsonify({"error": "Folder picker is not available on Render."}), 400

    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(title="Select Download Folder")
        root.destroy()

        if not selected:
            return jsonify({"error": "No folder selected."}), 400
        return jsonify({"path": selected})
    except Exception as exc:
        return jsonify({"error": f"Failed to open folder picker: {exc}"}), 500


@app.post("/api/info")
def video_info():
    data = request.get_json(silent=True) or {}
    url = data.get("url", "").strip()

    if not is_valid_youtube_url(url):
        return jsonify({"error": "Invalid YouTube URL."}), 400

    ydl_opts = {
        "quiet": True,
        "skip_download": True,
        "noplaylist": True,
    }

    try:
        with YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        formats = []
        for f in info.get("formats", []):
            ext = f.get("ext")
            format_id = f.get("format_id")
            filesize = f.get("filesize") or f.get("filesize_approx")
            resolution = f.get("resolution") or "audio"
            note = f.get("format_note") or ""
            acodec = f.get("acodec")
            vcodec = f.get("vcodec")
            lower_note = note.lower()

            if not format_id or not ext:
                continue
            if ext in {"mhtml", "jpg", "png", "webp"}:
                continue
            if "storyboard" in lower_note:
                continue
            if vcodec == "none" and acodec == "none":
                continue

            if vcodec == "none":
                kind = "audio"
            elif acodec == "none":
                kind = "video"
            else:
                kind = "video+audio"

            formats.append(
                {
                    "format_id": format_id,
                    "ext": ext,
                    "resolution": resolution,
                    "note": note,
                    "filesize": filesize,
                    "kind": kind,
                    "label": f"{resolution} | {ext} | {note}".strip(" |"),
                }
            )

        kind_order = {"video+audio": 0, "video": 1, "audio": 2}
        formats.sort(key=lambda f: (kind_order.get(f["kind"], 3), f["label"]))

        if not formats:
            return jsonify({"error": "No downloadable formats were found."}), 404

        return jsonify(
            {
                "title": info.get("title", "Unknown Title"),
                "thumbnail": info.get("thumbnail"),
                "formats": formats,
            }
        )
    except Exception as exc:
        return jsonify({"error": f"Failed to fetch video info: {exc}"}), 500


@app.post("/api/download/start")
def start_download():
    data = request.get_json(silent=True) or request.form.to_dict() or request.args.to_dict() or {}
    url = data.get("url", "").strip()
    format_id = data.get("format_id", "").strip()
    download_path = data.get("download_path", "").strip()

    if not is_valid_youtube_url(url):
        return jsonify({"error": "Invalid YouTube URL."}), 400

    if not format_id:
        return jsonify({"error": "Missing format_id."}), 400

    job_id = uuid.uuid4().hex
    with JOBS_LOCK:
        DOWNLOAD_JOBS[job_id] = {
            "status": "queued",
            "progress": 0,
            "message": "Queued...",
            "file_path": None,
            "error": None,
        }

    def worker() -> None:
        update_job(job_id, status="running", message="Starting download...")
        try:
            file_path = perform_download(url, format_id, download_path, job_id=job_id)
            update_job(
                job_id,
                status="completed",
                progress=100,
                message="Download ready.",
                file_path=str(file_path),
            )
        except Exception as exc:
            msg = str(exc)
            if "ffmpeg is not installed" in msg.lower():
                msg = "Download requires FFmpeg for this format. Install FFmpeg or pick a format that already includes audio+video."
            update_job(job_id, status="failed", error=msg, message=f"Failed: {msg}")

    threading.Thread(target=worker, daemon=True).start()
    return jsonify({"job_id": job_id})


@app.get("/api/download/progress/<job_id>")
def download_progress(job_id: str):
    with JOBS_LOCK:
        job = DOWNLOAD_JOBS.get(job_id)
        if not job:
            return jsonify({"error": "Download job not found."}), 404
        return jsonify(job)


@app.get("/api/download/file/<job_id>")
def download_file(job_id: str):
    with JOBS_LOCK:
        job = DOWNLOAD_JOBS.get(job_id)
        if not job:
            return jsonify({"error": "Download job not found."}), 404
        status = job.get("status")
        file_path = job.get("file_path")
        error = job.get("error")

    if status == "failed":
        return jsonify({"error": error or "Download failed."}), 500
    if status != "completed" or not file_path:
        return jsonify({"error": "Download is not ready yet."}), 409

    path = Path(str(file_path))
    if not path.exists():
        return jsonify({"error": "Downloaded file is missing."}), 404
    return send_file(path, as_attachment=True, download_name=path.name)


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=True)
