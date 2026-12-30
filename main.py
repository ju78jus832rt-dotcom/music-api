import os
import glob
import urllib.request
import urllib.parse
import json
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
    return {"status": "ok", "message": "Music API v2 is running"}

@app.get("/search")
def search_music(q: str, platform: str = "youtube", limit: int = 8):
    # 1. Bilibili 改用穩定搜尋接口，避免出現 null
    if platform == "bilibili":
        try:
            encoded_q = urllib.parse.quote(q)
            api_url = f"https://bilibili.com{encoded_q}&page=1&page_size={limit}"
            req = urllib.request.Request(
                api_url,
                headers={
                    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15",
                    "Referer": "https://bilibili.com"
                }
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
                items = raw.get("data", {}).get("result", [])
                results = []
                for item in items[:limit]:
                    bvid = item.get("bvid")
                    title = item.get("title", "").replace('<em class="keyword">', "").replace("</em>", "")
                    pic = item.get("pic", "")
                    if pic.startswith("//"):
                        pic = "https:" + pic
                    results.append({
                        "id": bvid,
                        "title": title or "未知標題",
                        "uploader": item.get("author") or "Bilibili UP主",
                        "url": f"https://bilibili.com{bvid}",
                        "thumbnail": pic,
                        "platform": "bilibili"
                    })
                return {"status": "success", "results": results}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"B站搜尋錯誤: {str(e)}")

    # 2. YouTube 搜尋
    ydl_opts = {"quiet": True, "extract_flat": True, "skip_download": True}
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{q}", download=False)
            results = []
            for entry in info.get("entries", []):
                if not entry:
                    continue
                vid = entry.get("id")
                url = entry.get("url") or entry.get("webpage_url") or f"https://youtube.com{vid}"
                if url and not url.startswith("http"):
                    url = f"https://youtube.com{vid}"
                results.append({
                    "id": vid,
                    "title": entry.get("title") or "未知標題",
                    "uploader": entry.get("uploader") or entry.get("channel") or "YouTube 頻道",
                    "url": url,
                    "thumbnail": entry.get("thumbnail") or (
                        entry.get("thumbnails")[0]["url"] if entry.get("thumbnails") else None
                    ),
                    "platform": "youtube"
                })
            return {"status": "success", "results": results}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"YT搜尋錯誤: {str(e)}")

@app.get("/download")
def download_music(url: str, background_tasks: BackgroundTasks):
    if not url or url == "null" or url == "None":
        raise HTTPException(status_code=400, detail="無效的影片網址")

    output_template = os.path.join(DOWNLOAD_DIR, "%(id)s.%(ext)s")
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "writethumbnail": True,
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Referer": "https://bilibili.com" if "bilibili" in url else "https://youtube.com"
        },
        "extractor_args": {
            "youtube": {
                "player_client": ["android_vr", "ios", "android", "web"]
            }
        },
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
                raise HTTPException(status_code=500, detail="音訊轉檔失敗")
            for leftover in glob.glob(os.path.join(DOWNLOAD_DIR, f"{video_id}.*")):
                if leftover != expected_file:
                    cleanup_file(leftover)
            background_tasks.add_task(cleanup_file, expected_file)
            return FileResponse(path=expected_file, media_type="audio/mp4", filename=f"{title}.m4a")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
