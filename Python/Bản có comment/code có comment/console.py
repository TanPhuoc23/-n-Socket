"""[THÀNH VIÊN 3 - MẢNG CONSOLE] Dữ liệu dùng chung (RLock), Bộ lệnh CLI & prompt_toolkit.

================================================================================
TỔNG QUAN FILE NÀY (Chấm 15% Giao diện Console không gián đoạn + Điều phối Main):
- `SharedState`: gom toàn bộ dữ liệu dùng chung giữa luồng Main, UDP và TCP vào 1 lớp
  bảo vệ bởi `threading.RLock` (mục 5.1) và khóa in màn hình `print_lock` (mục 4.3).
- `LanChatCLI`: đóng vai trò [LUỒNG MAIN] xử lý 9 lệnh (`/list`, `/chat`, `/group`,
  `/send`, `/leave`, `/status`, `/help`, `/quit`, gửi tin thường) và chạy giao diện
  `prompt_toolkit.PromptSession` + `patch_stdout()` (phương án 4.3a).

[CÂU HỎI VẤN ĐÁP HAY GẶP TRONG FILE NÀY]:
1. "Tại sao đang gõ dở câu mà tin nhắn mới đến lại không làm vỡ dòng đang gõ?"
   -> Mở `run()`: `with patch_stdout():` chặn mọi `print()` từ luồng nền, xóa tạm dòng
      nhập (`\r\033[K`), in tin mới lên trên rồi tự vẽ lại dấu nhắc `> ` và chữ đang gõ!
2. "Tại sao dùng `RLock` bảo vệ `SharedState` và trả bản sao (`dict(p)`)?"
   -> Tránh Race Condition khi luồng UDP đang sửa `peers` lúc luồng Main đọc `/list`;
      `RLock` cho phép 1 luồng khóa lồng nhau không tự deadlock.
3. "Tại sao `start()` phải bật TCP trước UDP, còn `stop()` tắt UDP trước TCP?"
   -> Lúc bật: cần chốt cổng TCP thực tế (nếu 5000 bận -> 5001) và sẵn sàng `listen()`
      TRƯỚC khi UDP phát `HELLO`. Lúc tắt: gửi `GOODBYE` báo rời mạng trước rồi mới gửi `BYE|`.
4. "Tại sao phải lưu `_last_peers` và `_last_groups`?"
   -> Chụp thứ tự lần gõ `/list` (hoặc `/group`) gần nhất để `/chat 2` mở đúng người số 2
      kể cả khi vừa có người mới online làm thay đổi thứ tự sắp xếp!
================================================================================
"""

import re
import socket
import sys
import threading

from tcp import TcpService
from udp import UDP_PORT, UdpService

HELP_TEXT = """\
Các lệnh hỗ trợ:
  /list                  Xem người dùng trực tuyến (số thứ tự, tên, IP:cổng, trạng thái)
  /chat <tên|số>         Mở/chuyển cuộc trò chuyện 1-1 với người dùng được chọn
  /group [tên|số]        Xem danh sách nhóm (không tham số) hoặc tạo/vào trò chuyện nhóm
  <văn bản bất kỳ>       Gửi tin nhắn tới đối tác hoặc nhóm trò chuyện hiện tại
  /send <đường_dẫn_tệp>  Gửi tệp tới đối tác (hoặc cả nhóm) không chặn trò chuyện
  /leave                 Đóng cuộc trò chuyện 1-1 hoặc rời nhóm trò chuyện hiện tại
  /status <online|away>  Đổi trạng thái trực tuyến (quảng bá qua UDP)
  /help                  Hiển thị danh sách lệnh
  /quit                  Thoát chương trình"""


def detect_local_ips():
    """Thu thập mọi IPv4 của chính máy này để lọc gói UDP của chính mình và tìm IP LAN chính."""
    ips, primary = {"127.0.0.1", "0.0.0.0"}, "127.0.0.1"
    try:
        # Mẹo mạng: UDP connect() tới 8.8.8.8:80 KHÔNG gửi gói ra Internet mà chỉ hỏi HĐH IP card chính
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as p:
            p.connect(("8.8.8.8", 80))
            primary = p.getsockname()[0]
            ips.add(primary)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return ips, primary


class SharedState:
    """Kho dữ liệu dùng chung giữa luồng Main, UDP và TCP — bảo vệ bằng `threading.RLock`."""

    def __init__(self, my_name, my_tcp_port, output_fn=None):
        self.lock = threading.RLock()        # Khóa bảo vệ toàn bộ dict/set dùng chung (mục 5.1)
        self.print_lock = threading.RLock()  # Khóa bảo vệ xuất màn hình (mục 4.3)
        self.stop_event = threading.Event()  # Cờ báo mọi luồng nền dừng sạch khi /quit

        self.my_name = my_name.replace("|", "_").replace("\n", " ").strip() or "User"
        self.my_tcp_port = my_tcp_port
        self.my_status = "online"
        self.self_ips, self.primary_ip = detect_local_ips()

        self.peers = {}          # {peer_key: {key, name, ip, port, status, last_seen, groups}}
        self.peer_names = {}     # {peer_key: tên gần nhất (dùng khi đối tác vừa offline)}
        self.chat_socks = {}     # {peer_key: socket TCP trò chuyện đang mở}
        self._send_locks = {}    # {peer_key: Lock riêng cho từng socket tránh ghi xen byte}
        self.unread = {}         # {peer_key: [(sender, text), ...]} — tin chưa đọc 1-1
        self.partner = None      # peer_key đối tác 1-1 hiện tại (None nếu chưa chọn / đang mở nhóm)

        self.my_groups = set()   # Các nhóm chat bản thân đã tham gia
        self.group = None        # Tên nhóm đang mở khung chat hiện tại
        self.group_unread = {}   # {group_name: [(sender, text), ...]} — tin chưa đọc theo nhóm
        self._last_peers = None   # None khi chưa /list, [] khi đã /list nhưng không có ai (cho `/chat <số>`)
        self._last_groups = None  # None khi chưa /group, [] khi đã /group nhưng chưa có nhóm nào (cho `/group <số>`)
        self._output_fn = output_fn

    def output(self, msg):
        """In thông báo ra màn hình an toàn đa luồng (bọc dưới `print_lock`)."""
        with self.print_lock:
            if self._output_fn:
                self._output_fn(msg)
            else:
                print(msg, flush=True)

    @staticmethod
    def clean_group(raw):
        """Chuẩn hóa tên nhóm (bỏ '#', đổi khoảng trắng/phân tách -> '_', chữ thường)."""
        return re.sub(r"[\s|,\\/\r\n]+", "_", raw.strip().lstrip("#")).strip("_").lower()[:48]

    def is_local(self, ip):
        return ip in self.self_ips or ip.startswith("127.")

    def is_self(self, ip, tcp_port):
        """Chỉ bỏ qua gói UDP của chính mình: cùng IP cục bộ VÀ trùng đúng cổng TCP của bản thân."""
        return tcp_port == self.my_tcp_port and self.is_local(ip)

    def peer_key(self, ip, tcp_port):
        """Gom peer cùng máy về `local:<port>` (khử trùng lặp đa card mạng), máy khác là `<ip>:<port>`."""
        return f"local:{tcp_port}" if self.is_local(ip) else f"{ip}:{tcp_port}"

    def send_lock(self, pkey):
        with self.lock:
            return self._send_locks.setdefault(pkey, threading.Lock())

    def list_peers(self, snapshot=True):
        """Trả về bản sao danh sách peer trực tuyến sắp theo tên + số tin chưa đọc."""
        with self.lock:
            ordered = sorted(self.peers.values(), key=lambda p: (p["name"].lower(), p["ip"], p["port"]))
            if snapshot:
                self._last_peers = [p["key"] for p in ordered]
            return [(dict(p), len(self.unread.get(p["key"], []))) for p in ordered]

    def resolve_peer(self, target):
        """Tìm đối tác cho `/chat <tên|số>` theo số thứ tự `/list` hoặc theo tên không phân biệt hoa/thường."""
        q = target.strip()
        with self.lock:
            if q.isdigit():
                idx = int(q)
                # UDP có thể vừa phát hiện người mới. Chỉ dùng số đã in ra màn hình.
                keys = self._last_peers
                if keys is None:
                    return None, "Hãy gõ /list trước khi chọn người bằng số."
                if not (1 <= idx <= len(keys)):
                    return None, f"Số thứ tự {idx} không hợp lệ. Gõ /list để kiểm tra."
                peer = self.peers.get(keys[idx - 1])
                return (dict(peer), None) if peer else (None, "Người dùng này đã ngoại tuyến.")

            matches = [p for p in self.peers.values() if p["name"].lower() == q.lower()]
            if len(matches) == 1:
                return dict(matches[0]), None
            if len(matches) > 1:
                return None, f"Có {len(matches)} người trùng tên '{q}'. Hãy /list rồi /chat <số thứ tự>."
            # Nếu đối tác đã nhắn TCP cho ta trước khi gói UDP HELLO kịp đến -> vẫn cho chuyển sang ngay!
            for k, sock in self.chat_socks.items():
                if self.peer_names.get(k, "").lower() == q.lower():
                    try:
                        ip, port = sock.getpeername()
                    except OSError:
                        ip, port = "127.0.0.1", 0
                    return {"key": k, "name": self.peer_names[k], "ip": ip, "port": port, "status": "online"}, None
            return None, f"Không tìm thấy người dùng '{q}' đang trực tuyến."

    def group_members(self, grp):
        """Lấy danh sách các peer trực tuyến khác đang tham gia nhóm `grp`."""
        with self.lock:
            return sorted(
                (dict(p) for p in self.peers.values() if grp in p["groups"]),
                key=lambda p: (p["name"].lower(), p["ip"], p["port"]),
            )

    def list_groups(self, snapshot=True):
        """Tổng hợp toàn bộ nhóm chat trên mạng LAN (từ bản thân + gói UDP HELLO của các máy khác)."""
        with self.lock:
            names = sorted(set(self.my_groups) | {g for p in self.peers.values() for g in p["groups"]})
            if snapshot:
                self._last_groups = list(names)
            res = []
            for g in names:
                joined = g in self.my_groups
                others = sorted((p["name"] for p in self.peers.values() if g in p["groups"]), key=str.lower)
                members = ([f"{self.my_name} (bạn)"] if joined else []) + others
                res.append((g, joined, members, len(self.group_unread.get(g, []))))
            return res

    def resolve_group(self, target):
        """Hỗ trợ cả `/group <số thứ tự>` (chỉ dùng bản chụp `/group` gần nhất) lẫn `/group <tên nhóm>`."""
        q = target.strip()
        if q.isdigit():
            with self.lock:
                names = self._last_groups
            if names is None:
                return None, "Hãy gõ /group trước khi chọn nhóm bằng số."
            idx = int(q)
            if not (1 <= idx <= len(names)):
                return None, f"Số thứ tự nhóm {idx} không hợp lệ. Gõ /group để xem danh sách."
            return names[idx - 1], None
        g = self.clean_group(q)
        return (g, None) if g else (None, "Tên nhóm không hợp lệ.")


class LanChatCLI:
    """[LUỒNG MAIN]: Khởi động tầng mạng, xử lý lệnh người dùng và chạy giao diện prompt_toolkit."""

    def __init__(self, name, tcp_port=5000, udp_port=UDP_PORT, downloads_dir="downloads", broadcast_addr=None, auto_port=False, output_fn=None):
        self.state = SharedState(name, tcp_port, output_fn=output_fn)
        self.tcp = TcpService(self.state, tcp_port=tcp_port, downloads_dir=downloads_dir, auto_port=auto_port)
        self.udp = UdpService(self.state, udp_port=udp_port, broadcast_addr=broadcast_addr)
        self._req_port = tcp_port
        self._started = False

    def start(self):
        """Khởi động TCP TRƯỚC để chốt cổng lắng nghe, rồi mới khởi động UDP broadcast."""
        actual_port = self.tcp.start()
        self.udp.start()
        self._started = True
        if actual_port != self._req_port:
            self.state.output(f"[*] Cổng {self._req_port} đang bận, tự động chuyển sang cổng TCP {actual_port}.")
        self.state.output(f"[*] Người dùng: {self.state.my_name} ({self.state.primary_ip})")
        self.state.output(f"[*] Đang lắng nghe trên cổng TCP {actual_port} | UDP quảng bá cổng {self.udp.udp_port}")
        self.state.output(f"[*] Thư mục lưu tệp: {self.tcp.downloads_dir} | Gõ /help để xem lệnh.")

    def stop(self):
        """Tắt UDP TRƯỚC (gửi GOODBYE báo rời mạng) rồi mới đóng các phiên TCP (gửi BYE|)."""
        if not self._started:
            return
        self._started = False
        self.state.stop_event.set()
        self.udp.stop()
        self.tcp.stop()

    def handle_line(self, raw):
        """Phân loại 1 dòng nhập từ bàn phím: bắt đầu bằng `/` là lệnh, ngược lại là tin nhắn."""
        text = raw.rstrip("\r\n")
        if not text.strip():
            return True
        if text.strip().startswith("/"):
            return self._handle_cmd(text.strip())

        # Nếu đang mở khung chat nhóm -> gửi GMSG tới toàn bộ thành viên nhóm
        with self.state.lock:
            grp = self.state.group
        if grp:
            sent, failed = self.tcp.send_group_msg(grp, text)
            self.state.output(f"[#{grp} | {self.state.my_name}] {text}")
            if sent == 0 and not failed:
                self.state.output(f"[*] Hiện chưa có thành viên nào khác trực tuyến trong nhóm #{grp}.")
            for err in failed:
                self.state.output(f"[!] Không gửi được tin nhóm tới {err}")
            return True

        # Ngược lại -> gửi MSG cho đối tác 1-1 hiện tại
        ok, err = self.tcp.send_msg(text)
        self.state.output(f"[{self.state.my_name}] {text}" if ok else f"[!] {err}")
        return True

    def _handle_cmd(self, line):
        """Thực thi các lệnh bắt đầu bằng `/`; `split(None, 1)` giữ nguyên dấu cách trong đường dẫn tệp."""
        parts = line.split(None, 1)
        cmd, arg = parts[0].lower(), (parts[1].strip() if len(parts) > 1 else "")

        if cmd == "/list":
            peers = self.state.list_peers()
            if not peers:
                self.state.output("[*] Hiện chưa phát hiện người dùng nào khác trực tuyến.")
            else:
                lines = []
                for i, (p, unread) in enumerate(peers, 1):
                    tags = (["đang trò chuyện"] if p["key"] == self.state.partner else []) + ([f"{unread} tin chưa đọc"] if unread else [])
                    lines.append(f"  {i}. {p['name']} ({p['ip']}:{p['port']}) {p['status']}" + (f" ({', '.join(tags)})" if tags else ""))
                self.state.output("\n".join(lines))

        elif cmd == "/chat":
            peer, err = self.state.resolve_peer(arg) if arg else (None, "Cú pháp: /chat <tên|số>")
            if err:
                self.state.output(f"[!] {err}")
            else:
                ok, msg, unread = self.tcp.open_chat(peer)
                if not ok:
                    self.state.output(f"[!] {msg}")
                elif unread:
                    self.state.output("\n".join([f"[*] Đã chuyển sang {peer['name']} – {len(unread)} tin chưa đọc:"] + [f"[{s}] {t}" for s, t in unread]))
                else:
                    self.state.output(f"[*] {msg}")

        elif cmd == "/group":
            if not arg:  # Không tham số -> liệt kê toàn bộ nhóm & thành viên
                groups = self.state.list_groups()
                if not groups:
                    self.state.output("[*] Chưa có nhóm nào. Gõ /group <tên_nhóm> để tạo và vào nhóm.")
                else:
                    lines = ["[*] Danh sách nhóm chat:"]
                    for i, (g, joined, members, unread) in enumerate(groups, 1):
                        tags = (["đang mở"] if g == self.state.group else (["đã tham gia"] if joined else [])) + ([f"{unread} tin chưa đọc"] if unread else [])
                        lines.append(f"  {i}. #{g} ({len(members)} thành viên: {', '.join(members)})" + (f" [{', '.join(tags)}]" if tags else ""))
                    self.state.output("\n".join(lines))
            else:        # Có tên hoặc số -> tạo mới / tham gia / chuyển sang nhóm đó
                grp, err = self.state.resolve_group(arg)
                if err:
                    self.state.output(f"[!] {err}")
                else:
                    with self.state.lock:
                        new_join = grp not in self.state.my_groups
                        self.state.my_groups.add(grp)
                        self.state.group, self.state.partner = grp, None
                        unread = self.state.group_unread.pop(grp, [])
                    if new_join:
                        self.udp.trigger()  # Quảng bá ngay tên nhóm mới qua UDP HELLO
                    members = [f"{self.state.my_name} (bạn)"] + [m["name"] for m in self.state.group_members(grp)]
                    if unread:
                        self.state.output("\n".join([f"[*] Đã chuyển sang nhóm #{grp} ({len(members)} TV: {', '.join(members)}) – {len(unread)} tin chưa đọc:"] + [f"[#{grp} | {s}] {t}" for s, t in unread]))
                    else:
                        self.state.output(f"[*] {'Đã vào' if new_join else 'Đã chuyển sang'} nhóm #{grp} ({len(members)} TV: {', '.join(members)})")

        elif cmd == "/send":
            ok, err = self.tcp.send_file(arg) if arg else (False, "Cú pháp: /send <đường_dẫn_tệp>")
            if not ok:
                self.state.output(f"[!] {err}")

        elif cmd == "/leave":
            with self.state.lock:
                grp = self.state.group
                if grp:
                    self.state.my_groups.discard(grp)
                    self.state.group_unread.pop(grp, None)
                    self.state.group = None
            if grp:
                self.udp.trigger()  # Cập nhật UDP ngay để các thành viên khác biết ta đã rời nhóm
                self.state.output(f"[*] Đã rời khỏi nhóm #{grp}.")
            else:
                ok, msg = self.tcp.leave_chat()
                self.state.output(f"{'[*]' if ok else '[!]'} {msg}")

        elif cmd == "/status":
            if arg.lower() not in ("online", "away"):
                self.state.output("[!] Cú pháp: /status <online|away>")
            else:
                with self.state.lock:
                    self.state.my_status = arg.lower()
                self.udp.trigger()
                self.state.output(f"[*] Đã đổi trạng thái thành: {arg.lower()}")

        elif cmd == "/help":
            self.state.output(HELP_TEXT)
        elif cmd in ("/quit", "/exit"):
            self.state.output("[*] Đang thoát chương trình...")
            return False
        else:
            self.state.output(f"[!] Lệnh không hợp lệ: '{cmd}'. Gõ /help để xem danh sách lệnh.")
        return True

    def _toolbar(self):
        """Thanh trạng thái dòng cuối màn hình (tự động cập nhật mỗi 1 giây)."""
        with self.state.lock:
            if self.state.group:
                cnt = sum(1 for p in self.state.peers.values() if self.state.group in p["groups"]) + 1
                target = f"Nhóm: #{self.state.group} ({cnt} TV)"
            else:
                target = f"Đối tác: {self.state.peer_names.get(self.state.partner, 'Chưa chọn') if self.state.partner else 'Chưa chọn'}"
            online = len(self.state.peers)
            unread = sum(len(v) for v in self.state.unread.values()) + sum(len(v) for v in self.state.group_unread.values())
        return f" {self.state.my_name} [{self.state.my_status}] | TCP:{self.state.my_tcp_port} | {target} | Online:{online}" + (f" | Chưa đọc:{unread}" if unread else "") + " | /help "

    def run(self):
        """[TRỌNG TÂM MỤC 4.3a - 15% ĐIỂM]: Vòng lặp `prompt_toolkit` + `patch_stdout()`."""
        # Bật UTF-8 trên Windows console để hiển thị đúng tiếng Việt có dấu
        for s in (sys.stdout, sys.stderr, sys.stdin):
            if hasattr(s, "reconfigure"):
                try:
                    s.reconfigure(encoding="utf-8", errors="replace")
                except OSError:
                    pass
        self.start()
        try:
            if sys.stdin.isatty() and sys.stdout.isatty():
                try:
                    from prompt_toolkit import PromptSession
                    from prompt_toolkit.patch_stdout import patch_stdout

                    session = PromptSession()
                    # `patch_stdout()` tự chèn mọi `print()` từ luồng nền lên TRÊN dòng đang gõ
                    with patch_stdout():
                        while True:
                            try:
                                line = session.prompt("> ", bottom_toolbar=self._toolbar, refresh_interval=1.0)
                            except KeyboardInterrupt:
                                self.state.output("[*] Nhấn /quit để thoát chương trình.")
                                continue
                            except EOFError:
                                break
                            if not self.handle_line(line):
                                break
                    return
                except Exception:
                    pass
            # Chế độ dự phòng khi stdin là pipe (chạy test tự động) hoặc terminal không hỗ trợ prompt_toolkit
            while True:
                try:
                    if not self.handle_line(input("> ")):
                        break
                except KeyboardInterrupt:
                    self.state.output("[*] Nhấn /quit để thoát chương trình.")
                except EOFError:
                    break
        finally:
            self.stop()  # Luôn gửi GOODBYE + BYE| và đóng sạch socket khi thoát
