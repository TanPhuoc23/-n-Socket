"""[THÀNH VIÊN 1 - MẢNG UDP] Phát hiện máy ngang hàng, trạng thái & đồng bộ nhóm P2P.

Gồm 2 luồng nền:
- udp-broadcaster: gửi gói HELLO|<tên>|<cổng_tcp>|<trạng_thái>[|<nhóm1,nhóm2>] mỗi 3 giây.
- udp-listener   : lắng nghe cổng UDP 9999, cập nhật danh sách trực tuyến và xóa peer quá 10 giây.
"""

import socket
import threading
import time

UDP_PORT = 9999
BROADCAST_INTERVAL = 3.0  # Chu kỳ quảng bá (giây)
PEER_TIMEOUT = 10.0       # Quá 10 giây không nhận tín hiệu -> xóa khỏi danh sách


def encode_hello(name, tcp_port, status, groups=()):
    """Tạo gói tin UDP hiện diện (trường thứ 5 chứa danh sách nhóm, tùy chọn)."""
    safe_name = name.replace("|", "_").replace("\n", " ").strip() or "Unknown"
    clean_groups = sorted({g for g in groups if g})
    if clean_groups:
        return f"HELLO|{safe_name}|{tcp_port}|{status}|{','.join(clean_groups)}".encode("utf-8")
    return f"HELLO|{safe_name}|{tcp_port}|{status}".encode("utf-8")


def decode_udp(data):
    """Giải mã gói UDP HELLO hoặc GOODBYE. Trả về tuple hoặc None nếu gói sai định dạng."""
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
        groups = tuple(sorted({g.strip().lower() for g in parts[4].split(",") if g.strip()})) if len(parts) >= 5 else ()
        return ("HELLO", name, port, status, groups)
    if kind == "GOODBYE":
        return ("GOODBYE", name, port, "offline", ())
    return None


class UdpService:
    """Dịch vụ UDP Broadcast phát hiện máy ngang hàng trong mạng LAN."""

    def __init__(self, state, udp_port=UDP_PORT, broadcast_addr=None, interval=BROADCAST_INTERVAL, timeout=PEER_TIMEOUT):
        self.state = state
        self.udp_port = udp_port
        self.broadcast_addr = broadcast_addr
        self.interval = interval
        self.timeout = timeout
        self._wake = threading.Event()  # Đánh thức luồng gửi ngay khi /status, /group hoặc có peer mới
        self._send_socks = []
        self._recv_sock = None
        self._threads = []

    def _make_send_socks(self):
        """Tạo socket gửi quảng bá trên từng card mạng IPv4 (Wi-Fi/Hotspot) + 127.255.255.255."""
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
                s.bind((ip, 0))  # Ép gói broadcast đi đúng card mạng này trên Windows nhiều NIC
                pairs.append((s, "255.255.255.255"))
            except OSError:
                s.close()

        # Luôn gửi thêm loopback broadcast để test nhiều cửa sổ trên cùng 1 máy cả khi ngoại tuyến
        lb = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        lb.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        pairs.append((lb, "127.255.255.255"))
        if not lan_ips:
            fb = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            fb.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            pairs.append((fb, "255.255.255.255"))
        return pairs

    def start(self):
        """Mở socket UDP (SO_REUSEADDR + SO_BROADCAST) và khởi chạy 2 luồng nền."""
        self._send_socks = self._make_send_socks()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("", self.udp_port))
        sock.settimeout(0.5)
        self._recv_sock = sock

        for name, target in (("udp-listener", self._listener), ("udp-broadcaster", self._broadcaster)):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def trigger(self):
        """Gửi gói HELLO cập nhật ngay lập tức (không chờ hết 3 giây)."""
        self._wake.set()

    def stop(self):
        """Gửi gói GOODBYE báo rời mạng ngay, đóng socket và dừng 2 luồng UDP."""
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
        for sock, target in list(self._send_socks):
            try:
                sock.sendto(payload, (target, self.udp_port))
            except OSError:
                continue

    def _broadcaster(self):
        while not self.state.stop_event.is_set():
            with self.state.lock:
                pkt = encode_hello(self.state.my_name, self.state.my_tcp_port, self.state.my_status, self.state.my_groups)
            self._send_all(pkt)
            self._wake.wait(timeout=self.interval)
            self._wake.clear()

    def _listener(self):
        last_prune = time.monotonic()
        while not self.state.stop_event.is_set():
            try:
                data, (src_ip, _) = self._recv_sock.recvfrom(4096)
            except (socket.timeout, ConnectionResetError):  # Bỏ qua timeout & WinError 10054 trên Windows
                data, src_ip = None, ""
            except OSError:
                break

            if data:
                self._handle_packet(data, src_ip)

            # Quét xóa các peer quá 10 giây không gửi tín hiệu HELLO
            now = time.monotonic()
            if now - last_prune >= 1.0:
                last_prune = now
                with self.state.lock:
                    expired = [k for k, p in self.state.peers.items() if now - p["last_seen"] > self.timeout]
                    removed = [self.state.peers.pop(k) for k in expired]
                for p in removed:
                    self.state.output(f"[*] {p['name']} ({p['ip']}:{p['port']}) đã ngoại tuyến.")

    def _handle_packet(self, data, src_ip):
        pkt = decode_udp(data)
        if not pkt or self.state.is_self(src_ip, pkt[2]):
            return
        kind, name, port, status, groups = pkt
        pkey = self.state.peer_key(src_ip, port)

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
            # Ưu tiên giữ IP LAN chính khi chạy nhiều phiên bản trên cùng 1 máy
            ip = src_ip
            if old and pkey.startswith("local:") and ip != self.state.primary_ip and not old["ip"].startswith("127."):
                ip = old["ip"]
            self.state.peers[pkey] = {
                "key": pkey, "name": name, "ip": ip, "port": port,
                "status": status, "last_seen": now, "groups": groups,
            }
            self.state.peer_names[pkey] = name
            my_groups = set(self.state.my_groups)

        if old is None:
            self.state.output(f"[*] {name} ({ip}:{port}) đã trực tuyến [{status}].")
            self.trigger()  # Phản hồi HELLO ngay để máy mới thấy lại mình tức thì
        elif old_status != status:
            self.state.output(f"[*] {name} đã đổi trạng thái: {old_status} -> {status}.")
        for g in sorted((set(groups) - old_groups) & my_groups):
            self.state.output(f"[*] {name} đã tham gia nhóm #{g}.")
        for g in sorted((old_groups - set(groups)) & my_groups):
            self.state.output(f"[*] {name} đã rời khỏi nhóm #{g}.")
