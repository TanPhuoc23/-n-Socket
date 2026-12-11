"""[BƯỚC ĐỌC 4/7] Phát hiện máy ngang hàng & trạng thái trực tuyến qua UDP Broadcast.

================================================================================
TỔNG QUAN FILE NÀY (Chấm 15% tiêu chí "Phát hiện máy ngang hàng bằng UDP"):
Gồm đúng 2 luồng nền theo bảng Mô hình luồng mục 5.1 của đề bài:
  1. `udp-broadcaster`: Cứ 3 giây phát gói `HELLO|<tên>|<cổng_tcp>|<trạng_thái>[|<nhóm>]`
     ra địa chỉ quảng bá UDP cổng 9999.
  2. `udp-listener`: Lắng nghe trên cổng UDP 9999, cập nhật bảng `AppState._peers`,
     báo lên console khi có người trực tuyến / ngoại tuyến / đổi trạng thái / vào-rời nhóm,
     và định kỳ xóa các máy quá 10 giây không gửi tín hiệu (timeout).

[CÂU HỎI VẤN ĐÁP HAY GẶP TRONG FILE NÀY]:
1. "Tại sao phải dùng UDP (SOCK_DGRAM) chứ không dùng TCP (SOCK_STREAM)?"
   -> Vì khi mới khởi động, ta CHƯA BIẾT địa chỉ IP của các máy khác. Chỉ UDP mới
      hỗ trợ Broadcast (1-tới-tất-cả trong LAN). Mất 1 gói UDP không sao vì 3s sau gửi lại.
2. "Các dòng `setsockopt(SO_BROADCAST, 1)` và `setsockopt(SO_REUSEADDR, 1)` để làm gì?"
   -> `SO_BROADCAST`: mặc định HĐH cấm gửi gói tới `255.255.255.255` để tránh spam mạng;
      phải bật cờ này thì `sendto()` mới được phép gửi broadcast.
   -> `SO_REUSEADDR`: cho phép NHIỀU tiến trình trên CÙNG 1 máy cùng bind cổng UDP 9999
      và cùng nhận được bản sao gói broadcast (nếu thiếu -> chạy bản thứ 2 bị lỗi
      `Address already in use` ngay!).
3. "Tại sao phải tách riêng socket GỬI (`_send_socks`) và socket NHẬN (`_recv_sock`)?"
   -> (a) Trên Windows, dùng chung 1 socket vừa gửi vừa nhận có thể dính lỗi `WinError 10054`
          khi gặp ICMP Port Unreachable.
      (b) Trên máy Windows có nhiều card mạng (Wi-Fi + Mobile Hotspot + VirtualBox),
          tạo mỗi card IPv4 một socket gửi bind vào `(local_ip, 0)` giúp gói broadcast
          đi ra ĐÚNG mạng Wi-Fi/Hotspot thật, thay vì bị Windows đẩy nhầm ra card ảo!
4. "Tại sao dùng `self._wake_event.wait(timeout=3.0)` thay vì `time.sleep(3.0)`?"
   -> Nếu dùng `time.sleep(3.0)`, khi người dùng gõ `/status away`, `/group nhom1` hoặc
      `/quit`, luồng sẽ bị kẹt ngủ đủ 3 giây mới phản ứng! Dùng `Event.wait(3.0)` cho
      phép đánh thức luồng NGAY LẬP TỨC bằng `self._wake_event.set()`.
================================================================================
"""

from __future__ import annotations

import socket
import threading
import time
from typing import Callable

from .config import (
    PEER_CLEANUP_INTERVAL,
    PEER_TIMEOUT_SECONDS,
    PRESENCE_BROADCAST_INTERVAL,
    SOCKET_POLL_TIMEOUT,
)
from .protocol import decode_udp_packet, encode_goodbye, encode_hello
from .state import AppState


class UdpDiscoveryService:
    """Dịch vụ phát hiện peer trong mạng LAN sử dụng UDP broadcast."""

    def __init__(
        self,
        state: AppState,
        udp_port: int,
        output: Callable[[str], None],
        broadcast_addr: str | None = None,
        broadcast_interval: float = PRESENCE_BROADCAST_INTERVAL,
        peer_timeout: float = PEER_TIMEOUT_SECONDS,
    ) -> None:
        self.state = state
        self.udp_port = udp_port
        self.output = output  # Hàm callback in thông báo an toàn đa luồng từ `cli.py`
        self.broadcast_addr = broadcast_addr
        self.broadcast_interval = broadcast_interval
        self.peer_timeout = peer_timeout

        # Hai cờ đồng bộ luồng:
        # - `_stop_event`: báo cả 2 luồng dừng lại khi người dùng gõ /quit
        # - `_wake_event`: đánh thức luồng broadcaster phát HELLO ngay lập tức (không chờ 3s)
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()

        self._send_socks: list[tuple[socket.socket, str]] = []
        self._recv_sock: socket.socket | None = None
        self._broadcaster_thread: threading.Thread | None = None
        self._listener_thread: threading.Thread | None = None

    def _create_broadcast_sockets(self) -> list[tuple[socket.socket, str]]:
        """Tạo danh sách cặp `(socket_gửi, địa_chỉ_đích)` cho mọi giao diện mạng cục bộ."""
        pairs: list[tuple[socket.socket, str]] = []

        # Trường hợp người dùng ép địa chỉ broadcast qua `--broadcast-addr`
        if self.broadcast_addr:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            pairs.append((sock, self.broadcast_addr))
            return pairs

        # 1. Phát quảng bá 255.255.255.255 ra TỪNG card mạng IPv4 thực (Wi-Fi, Ethernet, Hotspot)
        #    `bind((local_ip, 0))`: cổng 0 nghĩa là để HĐH tự chọn 1 cổng nguồn rảnh bất kỳ.
        lan_ips = sorted(
            ip for ip in self.state.self_ips if not ip.startswith("127.") and ip != "0.0.0.0"
        )
        for local_ip in lan_ips:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind((local_ip, 0))
                pairs.append((sock, "255.255.255.255"))
            except OSError:
                sock.close()

        # 2. Luôn gửi thêm vào `127.255.255.255` (đúng gợi ý mục 9 của đề bài):
        #    đảm bảo chạy nhiều cửa sổ trên cùng 1 máy vẫn thấy nhau kể cả khi TẮT Wi-Fi!
        loopback_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        loopback_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        loopback_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        pairs.append((loopback_sock, "127.255.255.255"))

        # Dự phòng nếu máy hoàn toàn không có IP LAN nào
        if not lan_ips:
            fallback_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            fallback_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            fallback_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            pairs.append((fallback_sock, "255.255.255.255"))

        return pairs

    def start(self) -> None:
        """Tạo socket UDP gửi/nhận và khởi chạy 2 luồng nền broadcaster & listener."""
        self._send_socks = self._create_broadcast_sockets()

        # Tạo socket UDP lắng nghe gói quảng bá trên cổng cố định (9999)
        recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        recv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Trên Linux/macOS có thêm cờ SO_REUSEPORT; trên Windows không có nên kiểm tra hasattr()
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                recv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        recv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        # Bind địa chỉ "" (= 0.0.0.0) để lắng nghe gói broadcast đến từ MỌI card mạng
        recv_sock.bind(("", self.udp_port))
        # Đặt timeout 0.5s để vòng lặp listener định kỳ kiểm tra timeout 10s và `_stop_event`
        recv_sock.settimeout(min(SOCKET_POLL_TIMEOUT, 0.5))
        self._recv_sock = recv_sock

        self._stop_event.clear()
        self._wake_event.clear()

        # `daemon=True`: nếu tiến trình chính kết thúc đột ngột thì HĐH tự dọn luồng nền, không treo
        self._listener_thread = threading.Thread(
            target=self._listener_loop,
            name="udp-listener",
            daemon=True,
        )
        self._broadcaster_thread = threading.Thread(
            target=self._broadcaster_loop,
            name="udp-broadcaster",
            daemon=True,
        )
        self._listener_thread.start()
        self._broadcaster_thread.start()

    def trigger_broadcast(self) -> None:
        """Đánh thức luồng `udp-broadcaster` để gửi ngay gói HELLO mới nhất."""
        self._wake_event.set()

    def stop(self) -> None:
        """Gửi gói GOODBYE thông báo thoát sạch, rồi đóng socket và đợi 2 luồng dừng."""
        if self._stop_event.is_set():
            return
        try:
            goodbye = encode_goodbye(self.state.my_name, self.state.my_tcp_port)
            self._send_datagram(goodbye)
        except OSError:
            pass

        self._stop_event.set()
        self._wake_event.set()  # Đánh thức luồng broadcaster nếu nó đang đợi 3 giây

        if self._recv_sock is not None:
            try:
                self._recv_sock.close()
            except OSError:
                pass
            self._recv_sock = None

        for sock, _ in self._send_socks:
            try:
                sock.close()
            except OSError:
                pass
        self._send_socks = []

        for thread in (self._broadcaster_thread, self._listener_thread):
            if thread is not None and thread.is_alive():
                thread.join(timeout=2.0)

    def _send_datagram(self, payload: bytes) -> None:
        """Gửi 1 datagram UDP trên toàn bộ các socket quảng bá đang mở."""
        for sock, target in list(self._send_socks):
            try:
                sock.sendto(payload, (target, self.udp_port))
            except OSError:
                # Nếu 1 card mạng đang tắt/không nối dây -> bỏ qua và tiếp tục gửi trên card khác
                continue

    def _broadcaster_loop(self) -> None:
        """[LUỒNG 2/6 - UDP broadcaster]: Lặp phát gói HELLO mỗi 3 giây cho đến khi dừng."""
        while not self._stop_event.is_set():
            payload = encode_hello(
                self.state.my_name,
                self.state.my_tcp_port,
                self.state.my_status,
                groups=self.state.get_my_groups(),
            )
            self._send_datagram(payload)

            # Chờ tối đa 3 giây; nếu `_wake_event` được set (do `/status`, `/group`, `/quit`) sẽ dậy ngay
            self._wake_event.wait(timeout=self.broadcast_interval)
            self._wake_event.clear()

    def _listener_loop(self) -> None:
        """[LUỒNG 3/6 - UDP listener]: Nhận gói UDP đến và định kỳ quét xóa peer quá hạn 10s."""
        last_cleanup = time.monotonic()
        while not self._stop_event.is_set():
            sock = self._recv_sock
            if sock is None:
                break
            try:
                # `recvfrom(4096)` trả về `(dữ_liệu_bytes, (ip_nguồn, cổng_nguồn_udp))`
                # RẤT HAY: ta lấy trực tiếp `addr[0]` (IP thực tế gửi gói tin) mà không cần tin vào IP tự khai!
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                pass  # Hết 0.5s không có gói mới -> bình thường, nhảy xuống kiểm tra peer timeout
            except ConnectionResetError:
                # Xử lý đặc thù Windows: bỏ qua lỗi ICMP WinError 10054 để luồng không chết
                continue
            except OSError:
                if self._stop_event.is_set():
                    break
                continue
            else:
                self._handle_packet(data, addr[0])

            # Cứ mỗi 1 giây, quét bảng peer xem ai quá 10 giây chưa gửi HELLO thì xóa và báo ngoại tuyến
            now = time.monotonic()
            if now - last_cleanup >= PEER_CLEANUP_INTERVAL:
                last_cleanup = now
                expired = self.state.prune_expired_peers(self.peer_timeout, now=now)
                for peer in expired:
                    self.output(f"[*] {peer.name} ({peer.ip}:{peer.tcp_port}) đã ngoại tuyến.")

    def _handle_packet(self, data: bytes, src_ip: str) -> None:
        """Giải mã gói UDP và cập nhật vào `AppState`."""
        packet = decode_udp_packet(data)
        if packet is None:
            return
        # Lọc bỏ gói quảng bá do CHÍNH MÌNH gửi ra (tránh tự thấy mình trong /list)
        if self.state.is_self(src_ip, packet.tcp_port):
            return

        if packet.kind == "HELLO":
            event, peer, old_status, joined_groups, left_groups = self.state.upsert_peer(
                name=packet.name,
                ip=src_ip,
                tcp_port=packet.tcp_port,
                status=packet.status,
                groups=packet.groups,
            )
            if event == "joined":
                self.output(
                    f"[*] {peer.name} ({peer.ip}:{peer.tcp_port}) đã trực tuyến [{peer.status}]."
                )
                # [TỐI ƯU UX]: Khi thấy 1 máy mới bật lên, lập tức phản hồi HELLO ngay
                # để máy mới đó thấy ta trong <0.1s thay vì phải đợi tới chu kỳ 3 giây tiếp theo!
                self.trigger_broadcast()
            elif event == "status_changed":
                self.output(
                    f"[*] {peer.name} đã đổi trạng thái: {old_status} -> {peer.status}."
                )

            # Thông báo khi đồng đội vào hoặc rời các nhóm chat mà mình cũng đang tham gia
            my_groups = set(self.state.get_my_groups())
            for g in sorted(joined_groups & my_groups):
                self.output(f"[*] {peer.name} đã tham gia nhóm #{g}.")
            for g in sorted(left_groups & my_groups):
                self.output(f"[*] {peer.name} đã rời khỏi nhóm #{g}.")

        elif packet.kind == "GOODBYE":
            peer_key = self.state.make_peer_key(src_ip, packet.tcp_port)
            removed = self.state.remove_peer(peer_key)
            if removed is not None:
                self.output(
                    f"[*] {removed.name} ({removed.ip}:{removed.tcp_port}) đã ngoại tuyến."
                )
