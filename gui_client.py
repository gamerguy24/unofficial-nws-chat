import threading
import json
import time
import queue
import tkinter as tk
from tkinter import scrolledtext
from tkinter import messagebox
from tkinter import filedialog
from urllib.parse import urlsplit

try:
    from websocket import WebSocketApp
except ImportError:
    raise SystemExit("Install dependency first: pip install websocket-client")

try:
    import requests
except ImportError:
    requests = None  # Will prompt user when trying to upload

SERVER_URL = "ws://localhost:8000/ws"  # Change to your server if remote
RECONNECT_SECONDS = 3

def http_base_from_ws(ws_url: str) -> str:
    parts = urlsplit(ws_url)
    scheme = "https" if parts.scheme == "wss" else "http"
    netloc = parts.netloc
    return f"{scheme}://{netloc}"

class ChatGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Unofficical NWS Chat")
        self.root.geometry("700x500")
        self.msg_queue = queue.Queue()
        self.ws_app = None
        self.ws_thread = None
        self.stop_flag = threading.Event()
        self.http_base = http_base_from_ws(SERVER_URL)

        self._build_widgets()
        self._start_ws()
        self._drain_queue()

    def _build_widgets(self):
        top = tk.Frame(self.root)
        top.pack(fill="x", padx=8, pady=6)

        tk.Label(top, text="Name:").pack(side="left")
        self.name_entry = tk.Entry(top, width=18)
        self.name_entry.pack(side="left", padx=(4, 12))
        self.name_entry.insert(0, "Anonymous")

        tk.Label(top, text="Message:").pack(side="left")
        self.text_entry = tk.Entry(top)
        self.text_entry.pack(side="left", fill="x", expand=True, padx=4)
        self.text_entry.bind("<Return>", lambda e: self.send_message())

        send_btn = tk.Button(top, text="Send", command=self.send_message)
        send_btn.pack(side="left", padx=(8, 0))

        img_btn = tk.Button(top, text="Add Image", command=self.upload_image)
        img_btn.pack(side="left", padx=(8, 0))

        self.status_var = tk.StringVar(value="Connecting...")
        status_label = tk.Label(self.root, textvariable=self.status_var, anchor="w")
        status_label.pack(fill="x", padx=8)

        self.log = scrolledtext.ScrolledText(self.root, state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True, padx=8, pady=6)

    def _append(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.configure(state="disabled")
        self.log.see("end")

    def send_message(self):
        if not self.ws_app or not getattr(self.ws_app, "sock", None):
            return
        user = self.name_entry.get().strip()[:30] or "Anonymous"
        msg = self.text_entry.get().strip()
        if not msg:
            return
        payload = json.dumps({"type": "chat", "user": user, "text": msg})
        try:
            self.ws_app.send(payload)
        except Exception as ex:
            messagebox.showerror("Send Error", f"Failed to send message:\n{ex}")
        self.text_entry.delete(0, "end")

    def _on_open(self, _ws):
        self.msg_queue.put(("status", "Connected"))

    def _on_close(self, _ws, code, reason):
        self.msg_queue.put(("status", f"Disconnected (retrying in {RECONNECT_SECONDS}s)"))
        if not self.stop_flag.is_set():
            time.sleep(RECONNECT_SECONDS)
            self._start_ws()

    def _on_error(self, _ws, error):
        self.msg_queue.put(("status", f"Error: {error}"))

    def _on_message(self, _ws, message):
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            return
        self.msg_queue.put(("msg", data))

    def _start_ws(self):
        def run():
            self.ws_app = WebSocketApp(
                SERVER_URL,
                on_open=self._on_open,
                on_close=self._on_close,
                on_message=self._on_message,
                on_error=self._on_error,
            )
            try:
                self.ws_app.run_forever()
            except Exception as ex:
                self.msg_queue.put(("status", f"Connection failed: {ex}"))
                if not self.stop_flag.is_set():
                    time.sleep(RECONNECT_SECONDS)
                    self._start_ws()

        self.ws_thread = threading.Thread(target=run, daemon=True)
        self.ws_thread.start()

    def _format_alert(self, data):
        title = data.get("title", "Weather Alert")
        summary = (data.get("summary") or "").strip()
        published = data.get("published", "")
        parts = [f"[ALERT] {title}"]
        if published:
            parts.append(f"  Time: {published}")
        if summary:
            parts.append(f"  {summary}")
        if data.get("link"):
            parts.append(f"  Link: {data['link']}")
        return "\n".join(parts)

    def upload_image(self):
        if requests is None:
            messagebox.showinfo("Dependency missing", "Install: pip install requests")
            return
        path = filedialog.askopenfilename(
            title="Select an image",
            filetypes=[
                ("Image files", "*.png;*.jpg;*.jpeg;*.gif;*.webp"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        user = self.name_entry.get().strip()[:30] or "Anonymous"
        url = f"{self.http_base}/upload"
        try:
            with open(path, "rb") as fh:
                files = {"file": (path.split("/")[-1], fh, "application/octet-stream")}
                data = {"user": user}
                res = requests.post(url, files=files, data=data, timeout=20)
            if not res.ok:
                try:
                    detail = res.json().get("detail")
                except Exception:
                    detail = None
                raise RuntimeError(detail or f"Upload failed ({res.status_code})")
            # Server broadcasts the image; no local send needed.
        except Exception as ex:
            messagebox.showerror("Upload Error", f"Failed to upload image:\n{ex}")

    def _drain_queue(self):
        try:
            while True:
                kind, payload = self.msg_queue.get_nowait()
                if kind == "status":
                    self.status_var.set(payload)
                    self._append(f"[SYSTEM] {payload}")
                elif kind == "msg":
                    msg_type = payload.get("type")
                    if msg_type == "system":
                        self._append(f"[SYSTEM] {payload.get('text','')}")
                    elif msg_type == "chat":
                        user = payload.get("user", "Anonymous")
                        text = payload.get("text", "")
                        self._append(f"{user}: {text}")
                    elif msg_type == "alert":
                        self._append(self._format_alert(payload))
                    elif msg_type == "image":
                        user = payload.get("user", "Anonymous")
                        url = payload.get("url", "")
                        fname = payload.get("filename", "image")
                        self._append(f"[IMAGE] {user}: {fname} -> {url}")
                    else:
                        self._append(f"[UNKNOWN] {payload}")
        except queue.Empty:
            pass
        if not self.stop_flag.is_set():
            self.root.after(200, self._drain_queue)

    def shutdown(self):
        self.stop_flag.set()
        try:
            if self.ws_app:
                self.ws_app.close()
        except Exception:
            pass

def main():
    root = tk.Tk()
    gui = ChatGUI(root)
    def on_close():
        gui.shutdown()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()

if __name__ == "__main__":
    main()
