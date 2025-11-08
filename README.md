# Unofficical NWS Chat

A minimal FastAPI-based team chat that broadcasts live NOAA weather alerts for:
- Tornado Warning
- Severe Thunderstorm Warning

## Setup

1) Create a virtual environment and install dependencies:
   - python -m venv .venv
   - .venv\Scripts\activate
   - pip install -r requirements.txt

2) Run the app:
   - python app.py
   - Open http://localhost:8000 in your browser.

The server polls NOAA Atom feeds every 60 seconds and pushes new alerts to all connected clients.

Note: NOAA requires a descriptive User-Agent. Update USER_AGENT in app.py with your contact if desired.

## GUI Client

Install added dependency:
- pip install websocket-client

Run server (if not already):
- python app.py

Start GUI:
- python gui_client.py

Optionally edit SERVER_URL inside gui_client.py to point to a remote host.

## Deploy to Render

1) Push this project to a Git repository (GitHub, GitLab, etc.).
2) In Render, create a “Web Service” from the repo.
3) Environment
   - Runtime: Python
4) Build Command
   - pip install -r requirements.txt
5) Start Command
   - uvicorn app:app --host 0.0.0.0 --port $PORT
6) Optional: render.yaml for declarative deploy

```yaml
services:
  - type: web
    name: unofficical-nws-chat
    env: python
    buildCommand: pip install -r requirements.txt
    startCommand: uvicorn app:app --host 0.0.0.0 --port $PORT
    autoDeploy: true
```

After deploy, your public URL will look like:
- https://unofficical-nws-chat.onrender.com

WebSockets
- The browser auto-uses wss when served over https.
- GUI client: set SERVER_URL in gui_client.py to:
  - wss://unofficical-nws-chat.onrender.com/ws

Image uploads and persistence
- /upload and /uploads work on Render. The default disk is ephemeral; uploads may reset on redeploy.
- To persist uploads: add a Render Disk and update UPLOAD_DIR in app.py to point to the mounted path.

Production notes
- Update USER_AGENT in app.py with a contact email/domain per NOAA guidance.
- Single instance is fine. For multiple instances, you’d need shared storage and a pub/sub for WebSocket fan-out.
