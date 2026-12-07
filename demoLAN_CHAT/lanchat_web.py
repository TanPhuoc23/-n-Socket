import argparse
import json
import socket
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from lanchat import Chat, background


def get_local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class WebBridge:
    def __init__(self, chat: Chat, tcp_port: int):
        self.chat = chat
        self.tcp_port = tcp_port
        self.ip = get_local_ip()
        self.lock = threading.Lock()
        self.events = []

    def push_log(self, text: str):
        with self.lock:
            event_id = len(self.events) + 1
            self.events.append({"id": event_id, "text": text})

    def get_state(self, since_id: int):
        with self.lock:
            new_events = [e for e in self.events if e["id"] > since_id]
            last_id = self.events[-1]["id"] if self.events else since_id

        with self.chat.lock:
            peers = [
                {"name": name, "ip": addr[0], "port": addr[1], "status": status}
                for name, (addr, status, _) in self.chat.peers.items()
            ]
            state = {
                "me": self.chat.name,
                "endpoint": f"{self.ip}:{self.tcp_port}",
                "status": self.chat.status,
                "prompt": self.chat.prompt(),
                "partner": self.chat.partner,
                "group": sorted(self.chat.group),
                "peers": peers,
            }
        return {"last_id": last_id, "events": new_events, "state": state}


def run_web_server(bridge: WebBridge, html_path: Path, web_port: int):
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
                    self._send_json(bridge.get_state(since))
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
                    bridge.chat.command(line)
                    self._send_json({"ok": True})
                except (ValueError, OSError) as exc:
                    bridge.push_log(f"[!] {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
            else:
                self._send_bytes(b"Not Found", "text/plain; charset=utf-8", 404)

    server = ThreadingHTTPServer(("127.0.0.1", web_port), Handler)
    url = f"http://127.0.0.1:{web_port}"
    print(f"[*] Giao dien Web dang chay tai: {url}")
    threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description="LAN Chat Web UI Bridge")
    parser.add_argument("--name", required=True, help="Tên hiển thị của bạn")
    parser.add_argument("--port", type=int, default=5001, help="Cổng TCP chat P2P")
    parser.add_argument("--udp-port", type=int, default=9999, help="Cổng UDP tìm peer")
    parser.add_argument("--bcast", default="255.255.255.255", help="Địa chỉ broadcast")
    parser.add_argument("--web-port", type=int, default=8081, help="Cổng mở giao diện Web")
    args = parser.parse_args()

    html_file = Path(__file__).resolve().parent / "index.html"
    if not html_file.is_file():
        raise FileNotFoundError(f"Thiếu file {html_file}. Hãy đặt index.html cùng thư mục với lanchat_web.py.")

    bridge_holder = {}
    chat = Chat(args.name.strip(), lambda msg: bridge_holder["bridge"].push_log(msg))
    folder = Path.home() / ".lanchat"
    folder.mkdir(exist_ok=True)
    chat.enable_history(folder / "history.sqlite3")

    bridge = WebBridge(chat, args.port)
    bridge_holder["bridge"] = bridge

    background(run_web_server, bridge, html_file, args.web_port)

    class WebTerminal:
        def lines(self):
            chat.stopped.wait()
            return iter(())

    chat.run(SimpleNamespace(port=args.port, udp_port=args.udp_port, bcast=args.bcast), WebTerminal())


if __name__ == "__main__":
    main()