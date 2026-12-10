import argparse
import json
import socket
import sqlite3
import threading
import time
import webbrowser
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from lanchat_1 import Chat


def get_local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class WebChat(Chat):
    def __init__(self, name: str, tcp_port: int, history_path: Path):
        super().__init__(name, self.push_log)
        self.tcp_port = tcp_port
        self.ip = get_local_ip()
        self.events = []
        self.history_path = history_path
        history_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(history_path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY, owner TEXT, room TEXT, sender TEXT,
                body TEXT, created INTEGER)""")
            db.execute("CREATE INDEX IF NOT EXISTS by_room ON messages(owner, room, id)")

    def remember(self, room, sender, body):
        # Keep the web app's SQLite archive alongside the core's in-memory room history.
        message_id = super().remember(room, sender, body)
        try:
            with closing(sqlite3.connect(self.history_path)) as db, db:
                db.execute("INSERT INTO messages(owner,room,sender,body,created) VALUES (?,?,?,?,?)",
                           (self.name, json.dumps(room), sender, body, int(time.time())))
        except sqlite3.Error as exc:
            self.log(f"[!] Không lưu được lịch sử: {exc}")
        return message_id

    def broadcast(self, udp, address, port):
        # The core supplies the actual listening port here, including for --port 0.
        with self.lock:
            self.tcp_port = port
        super().broadcast(udp, address, port)

    def push_log(self, text: str):
        with self.lock:
            event_id = len(self.events) + 1
            self.events.append({"id": event_id, "text": text})

    def get_state(self, since_id: int):
        with self.lock:
            new_events = self.events[max(0, since_id):]
            last_id = len(self.events)
            peers = [
                {"name": name, "ip": addr[0], "port": addr[1], "status": status}
                for name, (addr, status, _) in self.peers.items()
            ]
            state = {
                "me": self.name,
                "endpoint": f"{self.ip}:{self.tcp_port}",
                "status": self.status,
                "prompt": self.prompt(),
                "partner": self.partner,
                "group": sorted(self.group),
                "peers": peers,
            }
        return {"last_id": last_id, "events": new_events, "state": state}


def run_web_server(chat: WebChat, html_path: Path, web_port: int):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_bytes(self, content: bytes, content_type: str, status=200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

        def _send_json(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(body, "application/json; charset=utf-8", status)

        def do_GET(self):
            try:
                if self.path == "/" or self.path.startswith("/index.html"):
                    if not html_path.is_file():
                        msg = f"Khong tim thay file giao dien tai: {html_path}".encode("utf-8")
                        self._send_bytes(msg, "text/plain; charset=utf-8", 404)
                        return
                    self._send_bytes(html_path.read_bytes(), "text/html; charset=utf-8", 200)
                elif self.path.startswith("/api/poll"):
                    since = 0
                    if "since=" in self.path:
                        try:
                            since = int(self.path.split("since=")[1].split("&")[0])
                        except ValueError:
                            since = 0
                    self._send_json(chat.get_state(since))
                else:
                    self._send_bytes(b"Not Found", "text/plain; charset=utf-8", 404)
            except Exception as exc:
                self._send_bytes(f"Server Error: {exc}".encode("utf-8"), "text/plain; charset=utf-8", 500)

        def do_POST(self):
            if self.path == "/api/command":
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length).decode("utf-8")
                data = json.loads(raw or "{}")
                line = data.get("line", "")
                try:
                    chat.command(line)
                    self._send_json({"ok": True})
                except (ValueError, OSError) as exc:
                    chat.push_log(f"[!] {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
            else:
                self._send_bytes(b"Not Found", "text/plain; charset=utf-8", 404)

    with ThreadingHTTPServer(("127.0.0.1", web_port), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"[*] Giao dien Web dang chay tai: {url}", flush=True)
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
        server.timeout = 0.3
        while not chat.stopped.is_set():
            server.handle_request()


def main():
    parser = argparse.ArgumentParser(description="LAN Chat Web UI Bridge")
    parser.add_argument("--name", required=True, help="Tên hiển thị của bạn")
    parser.add_argument("--port", type=int, default=0, help="Cổng TCP chat P2P (mặc định tự chọn cổng trống)")
    parser.add_argument("--udp-port", type=int, default=9999, help="Cổng UDP tìm peer")
    parser.add_argument("--bcast", default="255.255.255.255", help="Địa chỉ broadcast")
    parser.add_argument("--web-port", type=int, default=0, help="Cổng mở giao diện Web (mặc định tự chọn cổng trống)")
    args = parser.parse_args()
    name = args.name.strip()
    if not name or "|" in name or not name.isprintable():
        parser.error("Tên phải có nội dung và không chứa dấu | hoặc ký tự điều khiển.")

    html_file = Path(__file__).resolve().parent / "index.html"
    if not html_file.is_file():
        raise FileNotFoundError(f"Thiếu file {html_file}. Hãy đặt index.html cùng thư mục với lanchat_web.py.")

    chat = WebChat(name, args.port, Path.home() / ".lanchat" / "history.sqlite3")

    class WebTerminal:
        def lines(self):
            run_web_server(chat, html_file, args.web_port)
            return iter(())

    chat.run(args, WebTerminal())


if __name__ == "__main__":
    main()
