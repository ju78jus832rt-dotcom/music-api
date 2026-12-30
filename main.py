import os
import glob
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
import yt_dlp

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

def cleanup_file(filepath: str):
    if os.path.exists(filepath):
        try:
            os.remove(filepath)
        except Exception:
            pass

@app.get("/")
def health_check():
    return {"status": "ok", "message": "Music API is running"}

@app.get("/search")
def search_music(q: str, platform: str = "youtube", limit: int = 8):
    search_query = f"bilisearch{limit}:{q}" if platform == "bilibili" else f"ytsearch{limit}:{q}"
    ydl_opts = {"quiet": True, "extract_flat": True, "skip_download": True}
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(search_query, download=False)
            results = []
            for entry in info.get("entries", []):
                if not entry:
                    continue
                results.append({
                    "id": entry.get("id"),
                    "title": entry.get("title"),
                    "uploader": entry.get("uploader") or entry.get("channel") or "未知演出者",
                    "url": entry.get("url") or entry.get("webpage_url"),
                    "thumbnail": entry.get("thumbnail") or (
                        entry.get("thumbnails")[0]["url"] if entry.get("thumbnails") else None
                    ),
                    "platform": platform
                })
            return {"status": "success", "results": results}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/download")
def download_music(url: str, background_tasks: BackgroundTasks):
    output_template = os.path.join(DOWNLOAD_DIR, "%(id)s.%(ext)s")
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "writethumbnail": True,
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "m4a", "preferredquality": "192"},
            {"key": "FFmpegMetadata", "add_metadata": True},
            {"key": "EmbedThumbnail"},
        ],
        "quiet": True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            video_id = info.get("id")
            title = info.get("title", "audio").replace("/", "_").replace("\\", "_")
            expected_file = os.path.join(DOWNLOAD_DIR, f"{video_id}.m4a")
            if not os.path.exists(expected_file):
                raise HTTPException(status_code=500, detail="轉檔失敗")
            for leftover in glob.glob(os.path.join(DOWNLOAD_DIR, f"{video_id}.*")):
                if leftover != expected_file:
                    cleanup_file(leftover)
            background_tasks.add_task(cleanup_file, expected_file)
            return FileResponse(path=expected_file, media_type="audio/mp4", filename=f"{title}.m4a")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
