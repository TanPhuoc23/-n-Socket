import argparse   # Thư viện đọc tham số từ dòng lệnh (ví dụ: --name, --port)
import getpass    # Thư viện lấy tên tài khoản máy tính hiện tại (dự phòng khi không nhập tên)
import sys        # Thư viện tương tác hệ thống (kiểm tra stdin, in lỗi ra stderr)

from console import LanChatCLI  # Nhập lớp điều phối chính từ console.py
from udp import UDP_PORT        # Nhập cổng UDP mặc định (9999) từ udp.py


def main():
    # Tạo bộ phân tích tham số dòng lệnh kèm mô tả ứng dụng
    parser = argparse.ArgumentParser(description="Ứng dụng trò chuyện & chia sẻ tệp mạng LAN (TCP/UDP).")
    # Khai báo các tham số tùy chọn mà người dùng có thể truyền khi chạy
    parser.add_argument("--name", "-n", default=None, help="Tên hiển thị trong mạng LAN")
    parser.add_argument("--port", "-p", type=int, default=None, help="Cổng TCP lắng nghe (mặc định: 5000)")
    parser.add_argument("--udp-port", type=int, default=UDP_PORT, help="Cổng UDP quảng bá (mặc định: 9999)")
    parser.add_argument("--downloads-dir", default="downloads", help="Thư mục lưu tệp nhận")
    parser.add_argument("--broadcast-addr", default=None, help="Ghi đè địa chỉ quảng bá UDP")
    # Đọc toàn bộ tham số người dùng đã truyền vào biến args
    args = parser.parse_args()

    # Ưu tiên lấy tên từ --name; nếu không có thì hỏi trực tiếp (nếu chạy ở terminal thật); vẫn rỗng thì lấy tên user máy
    name = args.name or (input("Nhập tên của bạn: ").strip() if sys.stdin.isatty() else "") or getpass.getuser()
    # Nếu không truyền --port thì mặc định dùng 5000, ngược lại dùng cổng người dùng truyền
    tcp_port = 5000 if args.port is None else args.port
    # Kiểm tra cả hai cổng TCP và UDP có nằm trong khoảng hợp lệ 1..65535 không
    if not (1 <= tcp_port <= 65535 and 1 <= args.udp_port <= 65535):
        print("[!] Cổng TCP/UDP phải trong khoảng 1..65535.", file=sys.stderr)
        return 2  # Mã lỗi 2: tham số dòng lệnh không hợp lệ

    # Khởi tạo đối tượng LanChatCLI; auto_port=True nếu người dùng không ép --port
    app = LanChatCLI(
        name=name,
        tcp_port=tcp_port,
        udp_port=args.udp_port,
        downloads_dir=args.downloads_dir,
        broadcast_addr=args.broadcast_addr,
        auto_port=(args.port is None),
    )
    try:
        # Bắt đầu chạy ứng dụng (mở TCP, UDP và vòng lặp nhập lệnh)
        app.run()
    except OSError as exc:
        # Bắt lỗi hệ điều hành (ví dụ: không bind được cổng bị chiếm khi auto_port=False)
        print(f"[!] Không thể khởi động: {exc}", file=sys.stderr)
        return 1
    return 0  # Thoát bình thường


# Chỉ chạy hàm main() khi thực thi trực tiếp file lanchat.py (không chạy nếu bị file khác import)
if __name__ == "__main__":
    raise SystemExit(main())
```[cite: 3]

---

### 2. Toàn bộ `console.py` (có comment từng dòng)
```python
import re         # Thư viện biểu thức chính quy (dùng chuẩn hóa tên nhóm)
import socket     # Thư viện socket (dùng để tìm IP card mạng chính của máy)
import sys        # Thư viện hệ thống (cấu hình UTF-8, kiểm tra isatty)
import threading  # Thư viện đa luồng (RLock, Lock, Event)

from tcp import TcpService            # Dịch vụ mạng TCP từ tcp.py
from udp import UDP_PORT, UdpService  # Cổng UDP và dịch vụ UDP từ udp.py

# Chuỗi hướng dẫn hiển thị khi người dùng gõ /help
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
    # Tập hợp mọi IP của chính máy này để tự lọc gói UDP broadcast của chính mình
    ips, primary = {"127.0.0.1", "0.0.0.0"}, "127.0.0.1"
    try:
        # Tạo socket UDP giả kết nối tới 8.8.8.8:80 (không gửi gói thật ra ngoài)
        # chỉ để HĐH cho biết IP của card mạng chính đang dùng để ra mạng LAN
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as p:
            p.connect(("8.8.8.8", 80))
            primary = p.getsockname()[0]
            ips.add(primary)
    except OSError:
        pass
    try:
        # Lấy thêm tất cả địa chỉ IPv4 gắn với hostname của máy (phòng máy có nhiều card mạng/VPN)
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return ips, primary


class SharedState:
    """Kho dữ liệu dùng chung giữa luồng Main, UDP và TCP."""

    def __init__(self, my_name, my_tcp_port, output_fn=None):
        self.lock = threading.RLock()        # Khóa dữ liệu chung (tránh race condition & tự deadlock)
        self.print_lock = threading.RLock()  # Khóa màn hình (tránh nhiều luồng in trộn chữ vào nhau)
        self.stop_event = threading.Event()  # Cờ báo hiệu cho mọi luồng nền dừng sạch khi /quit

        # Làm sạch tên hiển thị (loại bỏ ký tự '|' và xuống dòng để không làm vỡ giao thức)
        self.my_name = my_name.replace("|", "_").replace("\n", " ").strip() or "User"
        self.my_tcp_port = my_tcp_port       # Cổng TCP thực tế đang lắng nghe
        self.my_status = "online"            # Trạng thái mặc định: online
        self.self_ips, self.primary_ip = detect_local_ips()  # Lưu tập IP của chính mình

        self.peers = {}          # Danh sách người online: {peer_key: {key, name, ip, port, status, last_seen, groups}}
        self.peer_names = {}     # Lưu tên gần nhất của từng peer_key (dùng khi đối tác vừa offline)
        self.chat_socks = {}     # Các socket TCP đang mở: {peer_key: socket}
        self._send_locks = {}    # Khóa gửi riêng cho từng socket: {peer_key: threading.Lock()}
        self.unread = {}         # Tin nhắn 1-1 chưa đọc: {peer_key: [(sender, text), ...]}
        self.partner = None      # peer_key của đối tác 1-1 đang mở chat (None nếu không mở 1-1)

        self.my_groups = set()   # Tập tên các nhóm bản thân đã tham gia
        self.group = None        # Tên nhóm đang mở khung chat hiện tại (None nếu không mở nhóm)
        self.group_unread = {}   # Tin nhắn nhóm chưa đọc: {group_name: [(sender, text), ...]}
        self._last_peers = None   # Bản chụp thứ tự peer của lần gõ /list gần nhất (cho /chat <số>)
        self._last_groups = None  # Bản chụp thứ tự nhóm của lần gõ /group gần nhất (cho /group <số>)
        self._output_fn = output_fn  # Hàm in tùy chỉnh (hữu ích khi test tự động)

    def output(self, msg):
        # Khóa print_lock để mỗi dòng thông báo được in trọn vẹn, không bị luồng khác xen ngang
        with self.print_lock:
            if self._output_fn:
                self._output_fn(msg)
            else:
                print(msg, flush=True)  # flush=True để đẩy chữ ra màn hình ngay lập tức

    @staticmethod
    def clean_group(raw):
        # Xóa dấu '#' ở đầu, thay khoảng trắng/ký tự phân tách bằng '_', chuyển chữ thường, cắt tối đa 48 ký tự
        return re.sub(r"[\s|,\\/\r\n]+", "_", raw.strip().lstrip("#")).strip("_").lower()[:48]

    def is_local(self, ip):
        # Kiểm tra IP có thuộc chính máy này không (trùng self_ips hoặc bắt đầu bằng 127.)
        return ip in self.self_ips or ip.startswith("127.")

    def is_self(self, ip, tcp_port):
        # Chỉ coi là gói UDP của chính mình khi trùng CẢ IP cục bộ VÀ đúng cổng TCP của bản thân
        # (giúp chạy nhiều cửa sổ chat trên cùng 1 máy vẫn thấy nhau được)
        return tcp_port == self.my_tcp_port and self.is_local(ip)

    def peer_key(self, ip, tcp_port):
        # Nếu cùng máy -> gom về khóa "local:<port>" để không bị trùng khi máy có nhiều IP
        # Nếu khác máy -> dùng khóa "<ip>:<port>"
        return f"local:{tcp_port}" if self.is_local(ip) else f"{ip}:{tcp_port}"

    def send_lock(self, pkey):
        # Lấy khóa gửi riêng của peer_key; nếu chưa có thì tạo mới threading.Lock()
        with self.lock:
            return self._send_locks.setdefault(pkey, threading.Lock())

    def list_peers(self, snapshot=True):
        with self.lock:
            # Sắp xếp peer theo tên (không phân biệt hoa/thường), rồi tới IP, rồi tới cổng TCP
            ordered = sorted(self.peers.values(), key=lambda p: (p["name"].lower(), p["ip"], p["port"]))
            # Chụp lại danh sách key vừa in ra màn hình để /chat <số> dùng đúng thứ tự đó
            if snapshot:
                self._last_peers = [p["key"] for p in ordered]
            # Trả về bản sao dict(p) để luồng ngoài đọc an toàn, kèm số lượng tin chưa đọc
            return [(dict(p), len(self.unread.get(p["key"], []))) for p in ordered]

    def resolve_peer(self, target):
        q = target.strip()
        with self.lock:
            # Nếu người dùng nhập số (ví dụ: /chat 2)
            if q.isdigit():
                idx = int(q)
                keys = self._last_peers  # Chỉ dùng bản chụp từ lần /list gần nhất
                if keys is None:
                    return None, "Hãy gõ /list trước khi chọn người bằng số."
                if not (1 <= idx <= len(keys)):
                    return None, f"Số thứ tự {idx} không hợp lệ. Gõ /list để kiểm tra."
                peer = self.peers.get(keys[idx - 1])  # Tra lại trong self.peers xem người đó còn online không
                return (dict(peer), None) if peer else (None, "Người dùng này đã ngoại tuyến.")

            # Nếu người dùng nhập tên (không phân biệt hoa/thường)
            matches = [p for p in self.peers.values() if p["name"].lower() == q.lower()]
            if len(matches) == 1:
                return dict(matches[0]), None
            if len(matches) > 1:
                return None, f"Có {len(matches)} người trùng tên '{q}'. Hãy /list rồi /chat <số thứ tự>."
            # Dự phòng: đối tác đã nhắn TCP trước khi gói UDP HELLO kịp đến
            for k, sock in self.chat_socks.items():
                if self.peer_names.get(k, "").lower() == q.lower():
                    try:
                        ip, port = sock.getpeername()
                    except OSError:
                        ip, port = "127.0.0.1", 0
                    return {"key": k, "name": self.peer_names[k], "ip": ip, "port": port, "status": "online"}, None
            return None, f"Không tìm thấy người dùng '{q}' đang trực tuyến."

    def group_members(self, grp):
        # Lấy danh sách bản sao các peer khác đang online có tham gia nhóm grp
        with self.lock:
            return sorted(
                (dict(p) for p in self.peers.values() if grp in p["groups"]),
                key=lambda p: (p["name"].lower(), p["ip"], p["port"]),
            )

    def list_groups(self, snapshot=True):
        with self.lock:
            # Hợp tên các nhóm mình đã vào và các nhóm thấy từ UDP HELLO của người khác
            names = sorted(set(self.my_groups) | {g for p in self.peers.values() for g in p["groups"]})
            if snapshot:
                self._last_groups = list(names)  # Chụp lại thứ tự cho /group <số>
            res = []
            for g in names:
                joined = g in self.my_groups
                others = sorted((p["name"] for p in self.peers.values() if g in p["groups"]), key=str.lower)
                members = ([f"{self.my_name} (bạn)"] if joined else []) + others
                res.append((g, joined, members, len(self.group_unread.get(g, []))))
            return res

    def resolve_group(self, target):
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
        # Nếu nhập tên nhóm -> chuẩn hóa bằng clean_group()
        g = self.clean_group(q)
        return (g, None) if g else (None, "Tên nhóm không hợp lệ.")


class LanChatCLI:
    """[LUỒNG MAIN]: Điều phối tầng mạng, xử lý lệnh CLI và chạy giao diện prompt_toolkit."""

    def __init__(self, name, tcp_port=5000, udp_port=UDP_PORT, downloads_dir="downloads", broadcast_addr=None, auto_port=False, output_fn=None):
        self.state = SharedState(name, tcp_port, output_fn=output_fn)  # Tạo kho dữ liệu dùng chung
        self.tcp = TcpService(self.state, tcp_port=tcp_port, downloads_dir=downloads_dir, auto_port=auto_port)
        self.udp = UdpService(self.state, udp_port=udp_port, broadcast_addr=broadcast_addr)
        self._req_port = tcp_port  # Lưu lại cổng TCP ban đầu để báo nếu có tự nhảy cổng
        self._started = False      # Cờ đánh dấu dịch vụ đã bật chưa

    def start(self):
        # Bật TCP trước để chốt cổng lắng nghe (có thể nhảy từ 5000 -> 5001)
        actual_port = self.tcp.start()
        # Sau đó mới bật UDP để phát HELLO chứa đúng cổng TCP vừa chốt
        self.udp.start()
        self._started = True
        if actual_port != self._req_port:
            self.state.output(f"[*] Cổng {self._req_port} đang bận, tự động chuyển sang cổng TCP {actual_port}.")
        self.state.output(f"[*] Người dùng: {self.state.my_name} ({self.state.primary_ip})")
        self.state.output(f"[*] Đang lắng nghe trên cổng TCP {actual_port} | UDP quảng bá cổng {self.udp.udp_port}")
        self.state.output(f"[*] Thư mục lưu tệp: {self.tcp.downloads_dir} | Gõ /help để xem lệnh.")

    def stop(self):
        if not self._started:
            return
        self._started = False
        self.state.stop_event.set()  # Báo hiệu các luồng nền dừng vòng lặp
        self.udp.stop()              # Tắt UDP trước (gửi GOODBYE báo rời mạng)
        self.tcp.stop()              # Sau đó mới đóng TCP (gửi BYE|)

    def handle_line(self, raw):
        text = raw.rstrip("\r\n")
        if not text.strip():  # Bỏ qua dòng trống
            return True
        if text.strip().startswith("/"):  # Bắt đầu bằng '/' -> xử lý lệnh
            return self._handle_cmd(text.strip())

        # Không bắt đầu bằng '/' -> nếu đang mở khung chat nhóm thì gửi tin nhóm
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

        # Ngược lại -> gửi tin nhắn 1-1 cho đối tác hiện tại
        ok, err = self.tcp.send_msg(text)
        self.state.output(f"[{self.state.my_name}] {text}" if ok else f"[!] {err}")
        return True

    def _handle_cmd(self, line):
        # split(None, 1) chỉ tách ở khoảng trắng đầu tiên -> giữ nguyên dấu cách trong đường dẫn tệp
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
            if not arg:  # Không truyền tham số -> in danh sách nhóm
                groups = self.state.list_groups()
                if not groups:
                    self.state.output("[*] Chưa có nhóm nào. Gõ /group <tên_nhóm> để tạo và vào nhóm.")
                else:
                    lines = ["[*] Danh sách nhóm chat:"]
                    for i, (g, joined, members, unread) in enumerate(groups, 1):
                        tags = (["đang mở"] if g == self.state.group else (["đã tham gia"] if joined else [])) + ([f"{unread} tin chưa đọc"] if unread else [])
                        lines.append(f"  {i}. #{g} ({len(members)} thành viên: {', '.join(members)})" + (f" [{', '.join(tags)}]" if tags else ""))
                    self.state.output("\n".join(lines))
            else:  # Có tham số -> tạo mới / tham gia / chuyển sang nhóm đó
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
                        self.udp.trigger()  # Phát UDP HELLO ngay để mọi người thấy mình đã vào nhóm mới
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
                self.udp.trigger()  # Quảng bá ngay việc rời nhóm qua UDP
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
                self.udp.trigger()  # Quảng bá trạng thái mới ngay lập tức
                self.state.output(f"[*] Đã đổi trạng thái thành: {arg.lower()}")

        elif cmd == "/help":
            self.state.output(HELP_TEXT)
        elif cmd in ("/quit", "/exit"):
            self.state.output("[*] Đang thoát chương trình...")
            return False  # Trả False để thoát vòng lặp nhập lệnh
        else:
            self.state.output(f"[!] Lệnh không hợp lệ: '{cmd}'. Gõ /help để xem danh sách lệnh.")
        return True

    def _toolbar(self):
        # Hàm tạo nội dung thanh trạng thái ở dòng dưới cùng của terminal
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
        # Cấu hình UTF-8 cho console Windows để không lỗi tiếng Việt
        for s in (sys.stdout, sys.stderr, sys.stdin):
            if hasattr(s, "reconfigure"):
                try:
                    s.reconfigure(encoding="utf-8", errors="replace")
                except OSError:
                    pass
        self.start()
        try:
            # Nếu chạy trên terminal tương tác thật -> dùng prompt_toolkit + patch_stdout()
            if sys.stdin.isatty() and sys.stdout.isatty():
                try:
                    from prompt_toolkit import PromptSession
                    from prompt_toolkit.patch_stdout import patch_stdout

                    session = PromptSession()
                    # patch_stdout() chặn mọi print() từ luồng nền, in lên TRÊN dòng đang gõ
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
            # Chế độ dự phòng khi không có prompt_toolkit hoặc đầu vào là pipe
            while True:
                try:
                    if not self.handle_line(input("> ")):
                        break
                except KeyboardInterrupt:
                    self.state.output("[*] Nhấn /quit để thoát chương trình.")
                except EOFError:
                    break
        finally:
            # Luôn đảm bảo gọi stop() khi thoát dù thoát bình thường hay gặp lỗi
            self.stop()
```[cite: 2]

---

Đọc xong bản đầy đủ trên, bạn thử chọn **1 phần bất kỳ** bạn muốn kiểm tra độ hiểu (ví dụ `_last_peers`, `patch_stdout()`, `detect_local_ips()`, hoặc `split(None, 1)` trong `_handle_cmd`) rồi giải thích ngắn gọn nó để làm gì nhé!
