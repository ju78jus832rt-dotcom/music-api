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
    return {"status": "ok", "message": "Music API v3 is running"}

@app.get("/search")
def search_music(q: str, platform: str = "youtube", limit: int = 8):
    q = q.strip()
    if q.startswith("http://") or q.startswith("https://"):
        return {
            "status": "success",
            "results": [{
                "id": "direct_url",
                "title": "直接下載連結：" + q,
                "uploader": "網址直連",
                "url": q,
                "thumbnail": None,
                "platform": "bilibili" if "bilibili" in q else "youtube"
            }]
        }

    if platform == "bilibili":
        try:
            encoded_q = urllib.parse.quote(q)
            api_url = f"https://api.bilibili.com/x/web-interface/search/type?search_type=video&keyword={encoded_q}&page=1&page_size={limit}"
            req = urllib.request.Request(
                api_url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                    "Referer": "https://www.bilibili.com/",
                    "Cookie": "buvid3=infoc;"
                }
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
                items = raw.get("data", {}).get("result", [])
                results = []
                for item in items[:limit]:
                    bvid = item.get("bvid")
                    if not bvid:
                        continue
                    title = item.get("title", "").replace('<em class="keyword">', "").replace("</em>", "")
                    pic = item.get("pic", "")
                    if pic.startswith("//"):
                        pic = "https:" + pic
                    results.append({
                        "id": bvid,
                        "title": title or "未知標題",
                        "uploader": item.get("author") or "Bilibili UP主",
                        "url": f"https://www.bilibili.com/video/{bvid}",
                        "thumbnail": pic,
                        "platform": "bilibili"
                    })
                return {"status": "success", "results": results}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"B站搜尋錯誤: {str(e)}")

    ydl_opts = {"quiet": True, "extract_flat": True, "skip_download": True}
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{q}", download=False)
            results = []
            for entry in info.get("entries", []):
                if not entry:
                    continue
                vid = entry.get("id")
                url = f"https://www.youtube.com/watch?v={vid}" if vid else (entry.get("url") or entry.get("webpage_url"))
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
    if not url or url in ("null", "None"):
        raise HTTPException(status_code=400, detail="無效的影片網址")

    output_template = os.path.join(DOWNLOAD_DIR, "%(id)s.%(ext)s")
    is_bili = "bilibili" in url

    base_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Referer": "https://www.bilibili.com/" if is_bili else "https://www.youtube.com/"
        },
        "quiet": True,
        "noplaylist": True,
    }

    if not is_bili:
        base_opts["extractor_args"] = {
            "youtube": {
                "player_client": ["tv_embedded", "ios", "mweb", "android"]
            }
        }

    # 先嘗試含封面嵌入，若失敗則自動退回純音訊轉檔
    attempts = [
        {
            **base_opts,
            "writethumbnail": True,
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "m4a", "preferredquality": "192"},
                {"key": "FFmpegMetadata", "add_metadata": True},
                {"key": "EmbedThumbnail"},
            ],
        },
        {
            **base_opts,
            "writethumbnail": False,
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "m4a", "preferredquality": "192"},
            ],
        }
    ]

    last_error = ""
    for opts in attempts:
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                video_id = info.get("id")
                title = info.get("title", "audio").replace("/", "_").replace("\", "_")
                expected_file = os.path.join(DOWNLOAD_DIR, f"{video_id}.m4a")
                if os.path.exists(expected_file):
                    for leftover in glob.glob(os.path.join(DOWNLOAD_DIR, f"{video_id}.*")):
                        if leftover != expected_file:
                            cleanup_file(leftover)
                    background_tasks.add_task(cleanup_file, expected_file)
                    return FileResponse(path=expected_file, media_type="audio/mp4", filename=f"{title}.m4a")
        except Exception as e:
            last_error = str(e)
            continue

    raise HTTPException(status_code=500, detail=f"下載失敗: {last_error}")
