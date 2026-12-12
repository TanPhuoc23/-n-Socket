"""[THÀNH VIÊN 1 - MẢNG UDP] Phát hiện máy ngang hàng, trạng thái & đồng bộ nhóm P2P.

================================================================================
TỔNG QUAN FILE NÀY (Chấm 15% tiêu chí UDP Discovery & Status):
- Sử dụng 100% thư viện chuẩn Python (`socket`, `threading`, `time`).
- Chạy 2 luồng nền theo đúng Mô hình luồng mục 5.1:
  1. `udp-broadcaster`: cứ 3 giây phát gói `HELLO|<tên>|<cổng_tcp>|<trạng_thái>[|<nhóm>]`
     lên cổng UDP 9999.
  2. `udp-listener`: lắng nghe cổng UDP 9999, cập nhật bảng `state.peers`,
     báo trực tuyến/ngoại tuyến/đổi trạng thái/vào-rời nhóm, và quét xóa peer
     sau 10 giây không phản hồi (timeout).

[CÂU HỎI VẤN ĐÁP HAY GẶP TRONG FILE NÀY]:
1. Tại sao dùng UDP (SOCK_DGRAM) mà không dùng TCP? -> Vì chưa biết IP đối phương;
   chỉ UDP mới hỗ trợ gửi Broadcast 1-tới-tất-cả trong LAN, nhẹ, mất 1 gói 3s sau gửi lại.
2. Cờ `SO_BROADCAST` và `SO_REUSEADDR` để làm gì? -> `SO_BROADCAST` cho phép gửi tới
   `255.255.255.255`; `SO_REUSEADDR` cho phép nhiều cửa sổ trên cùng 1 máy cùng bind
   cổng UDP 9999 và cùng nhận bản sao gói quảng bá.
3. Tại sao tách riêng socket gửi `_send_socks` theo từng card mạng Windows? -> Tránh
   Windows đẩy nhầm gói broadcast ra card ảo (VirtualBox/WSL) thay vì Wi-Fi, đồng thời
   tránh lỗi `WinError 10054` (ICMP Port Unreachable) khi dùng chung socket gửi & nhận.
4. Tại sao dùng `_wake.wait(3.0)` thay vì `time.sleep(3.0)`? -> Để đánh thức gửi ngay
   khi người dùng `/status`, `/group`, `/quit` hoặc khi thấy máy mới vào mạng.
================================================================================
"""

import socket
import threading
import time

UDP_PORT = 9999           # Cổng UDP cố định để mọi máy cùng gửi/nhận hiện diện (mục 3.1)
BROADCAST_INTERVAL = 3.0  # Chu kỳ phát gói HELLO (3 giây/lần)
PEER_TIMEOUT = 10.0       # Quá 10 giây (> 3 chu kỳ) không thấy HELLO -> xóa khỏi danh sách


def encode_hello(name, tcp_port, status, groups=()):
    """Đóng gói bản tin UDP: `HELLO|<tên>|<cổng_tcp>|<trạng_thái>[|<nhóm1,nhóm2>]`.

    [TẠI SAO THAY '|' THÀNH '_'?]: Vì '|' là ký tự phân tách cột.
    [TƯƠNG THÍCH NGƯỢC]: Nếu chưa vào nhóm nào thì chỉ gửi đúng 4 trường mẫu của đề bài.
    """
    safe_name = name.replace("|", "_").replace("\n", " ").strip() or "Unknown"
    clean_groups = sorted({g for g in groups if g})
    if clean_groups:
        return f"HELLO|{safe_name}|{tcp_port}|{status}|{','.join(clean_groups)}".encode("utf-8")
    return f"HELLO|{safe_name}|{tcp_port}|{status}".encode("utf-8")


def decode_udp(data):
    """Giải mã datagram UDP `HELLO` hoặc `GOODBYE`. Trả về `None` nếu gặp gói rác/lỗi.

    [XỬ LÝ LỖI]: Không bao giờ để gói UDP lạ trên mạng LAN làm crash luồng listener.
    """
    try:
        parts = data.decode("utf-8").strip().split("|")
    except UnicodeDecodeError:
        return None
    if len(parts) < 3:
        return None

    kind = parts[0].upper()
    name = parts[1].strip()
    try:
        port = int(parts[2].strip())
    except ValueError:
        return None
    if not name or not (1 <= port <= 65535):
        return None

    if kind == "HELLO" and len(parts) >= 4:
        status = parts[3].strip().lower()
        if status not in ("online", "away"):
            return None
        # Trường thứ 5 (nếu có): danh sách nhóm chat người đó đang tham gia
        groups = tuple(sorted({g.strip().lower() for g in parts[4].split(",") if g.strip()})) if len(parts) >= 5 else ()
        return ("HELLO", name, port, status, groups)
    if kind == "GOODBYE":
        return ("GOODBYE", name, port, "offline", ())
    return None


class UdpService:
    """Dịch vụ UDP Broadcast phát hiện máy ngang hàng trong mạng LAN."""

    def __init__(self, state, udp_port=UDP_PORT, broadcast_addr=None, interval=BROADCAST_INTERVAL, timeout=PEER_TIMEOUT):
        self.state = state            # Tham chiếu tới `SharedState` (chứa peers + RLock)
        self.udp_port = udp_port
        self.broadcast_addr = broadcast_addr
        self.interval = interval
        self.timeout = timeout
        self._wake = threading.Event()  # Cờ đánh thức luồng broadcaster phát ngay lập tức
        self._send_socks = []
        self._recv_sock = None
        self._threads = []

    def _make_send_socks(self):
        """Tạo danh sách cặp `(socket_gửi, ip_đích)` cho mọi card mạng IPv4 + `127.255.255.255`.

        [GIẢI THÍCH]:
        - Với mỗi IP LAN thật (Wi-Fi, Ethernet, Mobile Hotspot), bind vào `(ip, 0)` để ép
          HĐH Windows gửi gói `255.255.255.255` ra đúng card mạng đó.
        - Bổ sung thêm `127.255.255.255` (gợi ý mục 9) để test nhiều cửa sổ trên 1 máy cả khi tắt Wi-Fi.
        """
        if self.broadcast_addr:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            return [(s, self.broadcast_addr)]

        pairs = []
        lan_ips = sorted(ip for ip in self.state.self_ips if not ip.startswith("127.") and ip != "0.0.0.0")
        for ip in lan_ips:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                s.bind((ip, 0))  # Cổng 0 = để HĐH tự chọn cổng nguồn tạm bất kỳ
                pairs.append((s, "255.255.255.255"))
            except OSError:
                s.close()

        lb = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        lb.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        pairs.append((lb, "127.255.255.255"))
        if not lan_ips:
            fb = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            fb.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            pairs.append((fb, "255.255.255.255"))
        return pairs

    def start(self):
        """Mở socket UDP nhận (`SO_REUSEADDR` + `SO_BROADCAST`), bind cổng 9999 và chạy 2 luồng."""
        self._send_socks = self._make_send_socks()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Linux/macOS có thêm cờ SO_REUSEPORT; Windows không có nên kiểm tra bằng hasattr()
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("", self.udp_port))  # "" = 0.0.0.0: lắng nghe từ mọi card mạng
        sock.settimeout(0.5)            # Timeout 0.5s để định kỳ quét peer timeout 10s và kiểm tra dừng
        self._recv_sock = sock

        for name, target in (("udp-listener", self._listener), ("udp-broadcaster", self._broadcaster)):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def trigger(self):
        """Đánh thức luồng `udp-broadcaster` phát gói `HELLO` mới ngay lập tức."""
        self._wake.set()

    def stop(self):
        """Gửi gói `GOODBYE` thông báo thoát ngay (không cần máy khác chờ 10s) rồi đóng sạch."""
        self._send_all(f"GOODBYE|{self.state.my_name}|{self.state.my_tcp_port}".encode("utf-8"))
        self._wake.set()
        for s in [self._recv_sock] + [pair[0] for pair in self._send_socks]:
            if s:
                try:
                    s.close()
                except OSError:
                    pass
        for t in self._threads:
            t.join(timeout=1.5)

    def _send_all(self, payload):
        """Phát 1 datagram trên toàn bộ các socket quảng bá đang mở."""
        for sock, target in list(self._send_socks):
            try:
                sock.sendto(payload, (target, self.udp_port))
            except OSError:
                continue  # Nếu 1 card mạng đang ngắt kết nối thì bỏ qua, gửi tiếp các card còn lại

    def _broadcaster(self):
        """[LUỒNG UDP BROADCASTER]: Lặp gửi HELLO mỗi 3 giây hoặc ngay khi `_wake` được bật."""
        while not self.state.stop_event.is_set():
            with self.state.lock:
                pkt = encode_hello(self.state.my_name, self.state.my_tcp_port, self.state.my_status, self.state.my_groups)
            self._send_all(pkt)
            self._wake.wait(timeout=self.interval)
            self._wake.clear()

    def _listener(self):
        """[LUỒNG UDP LISTENER]: Nhận gói UDP đến và mỗi 1 giây quét xóa peer quá hạn 10 giây."""
        last_prune = time.monotonic()  # Dùng monotonic (luôn tăng đều, không bị lệch khi đổi giờ hệ thống)
        while not self.state.stop_event.is_set():
            try:
                # `recvfrom(4096)` trả về `(dữ_liệu, (ip_nguồn_thật, cổng_nguồn_udp))`
                data, (src_ip, _) = self._recv_sock.recvfrom(4096)
            except (socket.timeout, ConnectionResetError):  # Bỏ qua timeout 0.5s & lỗi WinError 10054 Windows
                data, src_ip = None, ""
            except OSError:
                break

            if data:
                self._handle_packet(data, src_ip)

            # [MỤC 3.1]: Quét và loại bỏ mọi peer không nhận được HELLO quá 10 giây
            now = time.monotonic()
            if now - last_prune >= 1.0:
                last_prune = now
                with self.state.lock:
                    expired = [k for k, p in self.state.peers.items() if now - p["last_seen"] > self.timeout]
                    removed = [self.state.peers.pop(k) for k in expired]
                for p in removed:
                    self.state.output(f"[*] {p['name']} ({p['ip']}:{p['port']}) đã ngoại tuyến.")

    def _handle_packet(self, data, src_ip):
        """Xử lý 1 gói UDP hợp lệ: bỏ qua gói của chính mình, cập nhật `state.peers` dưới RLock."""
        pkt = decode_udp(data)
        if not pkt or self.state.is_self(src_ip, pkt[2]):
            return
        kind, name, port, status, groups = pkt
        pkey = self.state.peer_key(src_ip, port)  # 'local:<port>' nếu cùng máy, ngược lại '<ip>:<port>'

        if kind == "GOODBYE":
            with self.state.lock:
                removed = self.state.peers.pop(pkey, None)
            if removed:
                self.state.output(f"[*] {removed['name']} ({removed['ip']}:{removed['port']}) đã ngoại tuyến.")
            return

        now = time.monotonic()
        with self.state.lock:
            old = self.state.peers.get(pkey)
            old_groups = set(old["groups"]) if old else set()
            old_status = old["status"] if old else None
            # Với peer chạy cùng máy, ưu tiên giữ IP LAN chính thay vì ghi đè bằng 127.0.0.1
            ip = src_ip
            if old and pkey.startswith("local:") and ip != self.state.primary_ip and not old["ip"].startswith("127."):
                ip = old["ip"]
            self.state.peers[pkey] = {
                "key": pkey, "name": name, "ip": ip, "port": port,
                "status": status, "last_seen": now, "groups": groups,
            }
            self.state.peer_names[pkey] = name
            my_groups = set(self.state.my_groups)

        # Thông báo sự kiện lên màn hình console
        if old is None:
            self.state.output(f"[*] {name} ({ip}:{port}) đã trực tuyến [{status}].")
            self.trigger()  # Phản hồi HELLO ngay để máy mới bật lên thấy lại mình trong <0.1s!
        elif old_status != status:
            self.state.output(f"[*] {name} đã đổi trạng thái: {old_status} -> {status}.")
        for g in sorted((set(groups) - old_groups) & my_groups):
            self.state.output(f"[*] {name} đã tham gia nhóm #{g}.")
        for g in sorted((old_groups - set(groups)) & my_groups):
            self.state.output(f"[*] {name} đã rời khỏi nhóm #{g}.")
