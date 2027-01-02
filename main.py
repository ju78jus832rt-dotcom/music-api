import os
import glob
import json
import re
import urllib.request
import urllib.parse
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

PIPED_NODES = [
    "https://kavin.rocks",
    "https://tokhmi.xyz",
    "https://moomoo.me",
    "https://piped.yt"
]

INVIDIOUS_NODES = [
    "https://nadeko.net",
    "https://nerdvpn.de",
    "https://yewtu.be"
]

def cleanup_file(filepath: str):
    if os.path.exists(filepath):
        try:
            os.remove(filepath)
        except Exception:
            pass

def http_get_json(url: str, headers=None, timeout=8):
    req_headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))

@app.get("/")
def health_check():
    return {"status": "ok", "message": "Cloud Proxy Music API is running"}

@app.get("/search")
def search_music(q: str, platform: str = "youtube", limit: int = 8):
    q = q.strip()
    if q.startswith("http://") or q.startswith("https://"):
        return {
            "status": "success",
            "results": [{
                "id": "direct_link",
                "title": "直接網址音訊：" + q[:40],
                "uploader": "直接連結下載",
                "url": q,
                "thumbnail": None,
                "platform": "bilibili" if "bilibili" in q else "youtube"
            }]
        }

    if platform == "bilibili":
        results = []
        try:
            encoded_q = urllib.parse.quote(q)
            search_url = "https://bilibili.com" + encoded_q
            req = urllib.request.Request(search_url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Referer": "https://bilibili.com"
            })
            with urllib.request.urlopen(req, timeout=10) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
                bvids = list(dict.fromkeys(re.findall(r"BV[a-zA-Z0-9]{10}", html)))
                for bv in bvids[:limit]:
                    results.append({
                        "id": bv,
                        "title": "Bilibili 影片 (" + bv + ")",
                        "uploader": "Bilibili",
                        "url": "https://bilibili.com" + bv,
                        "thumbnail": None,
                        "platform": "bilibili"
                    })
            if results:
                return {"status": "success", "results": results}
        except Exception:
            pass
        raise HTTPException(status_code=500, detail="B站目前阻擋雲端搜尋，請直接貼上B站影片網址搜尋下載")

    encoded_q = urllib.parse.quote(q)
    for node in PIPED_NODES:
        try:
            data = http_get_json(node + "/search?q=" + encoded_q + "&filter=music_songs", timeout=6)
            items = data.get("items", [])
            if not items:
                data = http_get_json(node + "/search?q=" + encoded_q + "&filter=videos", timeout=6)
                items = data.get("items", [])
            results = []
            for item in items[:limit]:
                vid_url = item.get("url", "")
                vid = vid_url.split("v=")[-1] if "v=" in vid_url else vid_url.split("/")[-1]
                if not vid:
                    continue
                results.append({
                    "id": vid,
                    "title": item.get("title") or "未知歌曲",
                    "uploader": item.get("uploaderName") or "YouTube",
                    "url": "https://youtube.com" + vid,
                    "thumbnail": item.get("thumbnail"),
                    "platform": "youtube"
                })
            if results:
                return {"status": "success", "results": results}
        except Exception:
            continue

    for node in INVIDIOUS_NODES:
        try:
            items = http_get_json(node + "/api/v1/search?q=" + encoded_q + "&type=video", timeout=6)
            results = []
            for item in items[:limit]:
                vid = item.get("videoId")
                if not vid:
                    continue
                thumbs = item.get("videoThumbnails", [])
                thumb_url = thumbs[0].get("url") if thumbs else None
                results.append({
                    "id": vid,
                    "title": item.get("title") or "未知歌曲",
                    "uploader": item.get("author") or "YouTube",
                    "url": "https://youtube.com" + vid,
                    "thumbnail": thumb_url,
                    "platform": "youtube"
                })
            if results:
                return {"status": "success", "results": results}
        except Exception:
            continue

    raise HTTPException(status_code=500, detail="公開搜尋節點暫時忙碌，請稍後再試或改用匯入管理")

@app.get("/download")
def download_music(url: str, background_tasks: BackgroundTasks):
    vid = ""
    if "v=" in url:
        vid = url.split("v=")[-1].split("&")[0]
    elif "youtu.be/" in url:
        vid = url.split("youtu.be/")[-1].split("?")[0]

    if vid and ("youtube.com" in url or "youtu.be" in url):
        for node in PIPED_NODES:
            try:
                data = http_get_json(node + "/streams/" + vid, timeout=8)
                audio_streams = data.get("audioStreams", [])
                m4a_streams = [s for s in audio_streams if "mp4" in s.get("mimeType", "")]
                target = m4a_streams[0] if m4a_streams else (audio_streams[0] if audio_streams else None)
                if target and target.get("url"):
                    title = re.sub(r'[\\/*?:"<>|]', "_", data.get("title", vid))
                    out_file = os.path.join(DOWNLOAD_DIR, vid + ".m4a")
                    req = urllib.request.Request(target["url"], headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=25) as resp, open(out_file, "wb") as f:
                        f.write(resp.read())
                    if os.path.exists(out_file) and os.path.getsize(out_file) > 10000:
                        background_tasks.add_task(cleanup_file, out_file)
                        return FileResponse(path=out_file, media_type="audio/mp4", filename=title + ".m4a")
            except Exception:
                continue

    output_template = os.path.join(DOWNLOAD_DIR, "%(id)s.%(ext)s")
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://bilibili.com" if "bilibili" in url else "https://youtube.com"
        },
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "m4a", "preferredquality": "192"}
        ],
        "quiet": True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            video_id = info.get("id")
            title = re.sub(r'[\\/*?:"<>|]', "_", info.get("title", "audio"))
            expected_file = os.path.join(DOWNLOAD_DIR, video_id + ".m4a")
            if not os.path.exists(expected_file):
                files = glob.glob(os.path.join(DOWNLOAD_DIR, video_id + ".*"))
                if files:
                    expected_file = files[0]
                else:
                    raise HTTPException(status_code=500, detail="無法取得音訊檔案")
            background_tasks.add_task(cleanup_file, expected_file)
            return FileResponse(path=expected_file, media_type="audio/mp4", filename=title + ".m4a")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
