import asyncio
import json
import logging
from pathlib import Path
from typing import Set
from contextlib import asynccontextmanager

import feedparser
import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi import UploadFile, File, Form, HTTPException
from fastapi.staticfiles import StaticFiles
from uuid import uuid4

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("team-chat-weather")

app = FastAPI(title="Unofficical NWS Chat")

BASE_DIR = Path(__file__).resolve().parent
INDEX_HTML = BASE_DIR / "static" / "index.html"
UPLOAD_DIR = BASE_DIR / "uploads"

# Serve uploaded images (allow mounting before dir exists)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR, check_dir=False), name="uploads")

# Track connected websocket clients
connections: Set[WebSocket] = set()

# Track seen alert IDs to avoid duplicate broadcasts
seen_ids: Set[str] = set()

ALERT_FEEDS = [
    "https://api.weather.gov/alerts/active.atom?event=Tornado+Warning",
    "https://api.weather.gov/alerts/active.atom?event=Severe+Thunderstorm+Warning",
]

USER_AGENT = "TeamChatWeatherAlerts/1.0 (+https://example.com; contact@example.com)"

async def broadcast(payload: dict):
    """Broadcast a JSON payload to all connected clients."""
    if not connections:
        return
    message = json.dumps(payload)
    stale: Set[WebSocket] = set()
    send_coros = []
    for ws in connections:
        send_coros.append(ws.send_text(message))
    # Try sending to all; collect broken sockets
    results = await asyncio.gather(*send_coros, return_exceptions=True)
    for ws, result in zip(list(connections), results):
        if isinstance(result, Exception):
            stale.add(ws)
    for ws in stale:
        try:
            connections.remove(ws)
        except KeyError:
            pass

async def poll_weather_alerts():
    """Poll NOAA Atom feeds and broadcast new alerts."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/atom+xml, application/xml;q=0.9, */*;q=0.8",
    }
    # Stagger initial read slightly so app starts fast
    await asyncio.sleep(1)
    async with httpx.AsyncClient(timeout=20, headers=headers, follow_redirects=True) as client:
        while True:
            try:
                for url in ALERT_FEEDS:
                    resp = await client.get(url)
                    resp.raise_for_status()
                    feed = feedparser.parse(resp.text)
                    for entry in feed.entries:
                        entry_id = getattr(entry, "id", None) or getattr(entry, "guid", None) or getattr(entry, "link", None)
                        if not entry_id or entry_id in seen_ids:
                            continue
                        seen_ids.add(entry_id)

                        title = getattr(entry, "title", "Weather Alert")
                        summary = getattr(entry, "summary", "") or getattr(entry, "description", "")
                        link = getattr(entry, "link", "")
                        published = getattr(entry, "published", "") or getattr(entry, "updated", "")

                        alert_payload = {
                            "type": "alert",
                            "title": title,
                            "summary": summary,
                            "link": link,
                            "published": published,
                            "id": entry_id,
                        }
                        await broadcast(alert_payload)

                # Poll interval
                await asyncio.sleep(60)
            except Exception as ex:
                logger.exception("Error while polling alerts: %s", ex)
                # Backoff on errors
                await asyncio.sleep(10)

@asynccontextmanager
async def lifespan(app: FastAPI):
	# Ensure uploads dir exists before serving/mounting
	UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
	# Start background weather polling
	task = asyncio.create_task(poll_weather_alerts())
	app.state.alert_task = task
	try:
		yield
	finally:
		task.cancel()
		try:
			await task
		except asyncio.CancelledError:
			pass

app = FastAPI(title="Unofficical NWS Chat", lifespan=lifespan)

@app.get("/")
async def index():
    return FileResponse(INDEX_HTML)

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    connections.add(ws)
    try:
        await broadcast({"type": "system", "text": "A user joined the chat."})
        while True:
            raw = await ws.receive_text()
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                # Ignore non-JSON messages
                continue

            msg_type = data.get("type")
            if msg_type == "chat":
                user = (data.get("user") or "Anonymous").strip()[:30]
                text = (data.get("text") or "").strip()[:1000]
                if not text:
                    continue
                await broadcast({"type": "chat", "user": user, "text": text})
            else:
                # Unknown message types are ignored
                pass
    except WebSocketDisconnect:
        pass
    except Exception as ex:
        logger.exception("WebSocket error: %s", ex)
    finally:
        if ws in connections:
            connections.remove(ws)
        await broadcast({"type": "system", "text": "A user left the chat."})

@app.post("/upload")
async def upload_image(file: UploadFile = File(...), user: str = Form("Anonymous")):
    if not file or not file.filename:
        raise HTTPException(status_code=400, detail="No file provided")
    if not (file.content_type or "").startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image uploads are allowed")
    ext = (Path(file.filename).suffix or "").lower()
    allowed_ext = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
    if ext not in allowed_ext:
        ext = ".jpg"
    fname = f"{uuid4().hex}{ext}"
    dest = UPLOAD_DIR / fname

    max_bytes = 10 * 1024 * 1024  # 10MB
    size = 0
    with dest.open("wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="Image too large (max 10MB)")
            out.write(chunk)

    url = f"/uploads/{fname}"
    payload = {
        "type": "image",
        "user": (user or "Anonymous").strip()[:30],
        "url": url,
        "filename": file.filename,
    }
    await broadcast(payload)
    return payload

if __name__ == "__main__":
    # For local runs: python app.py
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
