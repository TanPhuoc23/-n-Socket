"""Phát hiện máy ngang hàng và cập nhật trạng thái trực tuyến qua UDP broadcast.

Gồm 2 luồng nền theo mô hình mục 5.1:
- UDP broadcaster: định kỳ 3 giây phát gói HELLO|<name>|<tcp_port>|<status>
  (hoặc phát ngay lập tức khi người dùng đổi trạng thái bằng /status hoặc khi có
  máy ngang hàng mới vừa tham gia mạng LAN).
- UDP listener: lắng nghe trên cổng UDP cố định (mặc định 9999), cập nhật bảng
  người dùng trực tuyến và tự động loại bỏ máy ngang hàng quá 10 giây không phản hồi.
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
        self.output = output
        self.broadcast_addr = broadcast_addr
        self.broadcast_interval = broadcast_interval
        self.peer_timeout = peer_timeout

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._send_socks: list[tuple[socket.socket, str]] = []
        self._recv_sock: socket.socket | None = None
        self._broadcaster_thread: threading.Thread | None = None
        self._listener_thread: threading.Thread | None = None

    def _create_broadcast_sockets(self) -> list[tuple[socket.socket, str]]:
        """Tạo các cặp `(socket, target_ip)` để phát quảng bá UDP tin cậy trên Windows/Linux.

        Trên Windows có nhiều card mạng (Wi-Fi, Ethernet, Mobile Hotspot, WSL/VirtualBox),
        một socket không bind gửi tới 255.255.255.255 thường chỉ đi ra một card mạng duy nhất.
        Việc bind từng socket vào mỗi IPv4 nội bộ giúp gói quảng bá đi ra đúng mạng LAN/Wi-Fi
        đồng thời vẫn gửi tới 127.255.255.255 để kiểm thử nhiều phiên bản trên một máy khi ngoại tuyến.
        """
        pairs: list[tuple[socket.socket, str]] = []

        if self.broadcast_addr:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            pairs.append((sock, self.broadcast_addr))
            return pairs

        # 1. Quảng bá 255.255.255.255 trên từng giao diện IPv4 không phải loopback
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

        # 2. Luôn bổ sung socket gửi tới 127.255.255.255 (chạy nhiều phiên bản cùng máy/ngoại tuyến)
        loopback_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        loopback_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        loopback_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        pairs.append((loopback_sock, "127.255.255.255"))

        # Nếu máy không có IPv4 LAN nào, vẫn giữ dự phòng 255.255.255.255
        if not lan_ips:
            fallback_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            fallback_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            fallback_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            pairs.append((fallback_sock, "255.255.255.255"))

        return pairs

    def start(self) -> None:
        """Khởi tạo socket UDP và chạy 2 luồng broadcaster & listener."""
        self._send_socks = self._create_broadcast_sockets()

        # Socket lắng nghe gói tin hiện diện từ các máy ngang hàng
        recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        recv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                recv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        recv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        recv_sock.bind(("", self.udp_port))
        recv_sock.settimeout(min(SOCKET_POLL_TIMEOUT, 0.5))
        self._recv_sock = recv_sock

        self._stop_event.clear()
        self._wake_event.clear()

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
        """Yêu cầu luồng broadcaster gửi gói HELLO ngay lập tức."""
        self._wake_event.set()

    def stop(self) -> None:
        """Gửi gói GOODBYE thông báo ngoại tuyến và dừng cả 2 luồng UDP."""
        if self._stop_event.is_set():
            return
        # Gửi GOODBYE để các máy khác cập nhật ngoại tuyến ngay (không cần đợi hết 10 giây)
        try:
            goodbye = encode_goodbye(self.state.my_name, self.state.my_tcp_port)
            self._send_datagram(goodbye)
        except OSError:
            pass

        self._stop_event.set()
        self._wake_event.set()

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
        for sock, target in list(self._send_socks):
            try:
                sock.sendto(payload, (target, self.udp_port))
            except OSError:
                # Tiếp tục thử các giao diện mạng khác nếu một card mạng đang ngoại tuyến
                continue

    def _broadcaster_loop(self) -> None:
        while not self._stop_event.is_set():
            payload = encode_hello(
                self.state.my_name,
                self.state.my_tcp_port,
                self.state.my_status,
                groups=self.state.get_my_groups(),
            )
            self._send_datagram(payload)

            self._wake_event.wait(timeout=self.broadcast_interval)
            self._wake_event.clear()

    def _listener_loop(self) -> None:
        last_cleanup = time.monotonic()
        while not self._stop_event.is_set():
            sock = self._recv_sock
            if sock is None:
                break
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                pass
            except ConnectionResetError:
                # Lỗi ICMP Port Unreachable (WinError 10054) thường gặp trên Windows UDP
                continue
            except OSError:
                if self._stop_event.is_set():
                    break
                continue
            else:
                self._handle_packet(data, addr[0])

            now = time.monotonic()
            if now - last_cleanup >= PEER_CLEANUP_INTERVAL:
                last_cleanup = now
                expired = self.state.prune_expired_peers(self.peer_timeout, now=now)
                for peer in expired:
                    self.output(f"[*] {peer.name} ({peer.ip}:{peer.tcp_port}) đã ngoại tuyến.")

    def _handle_packet(self, data: bytes, src_ip: str) -> None:
        packet = decode_udp_packet(data)
        if packet is None:
            return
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
                # Phản hồi HELLO ngay để máy mới tham gia phát hiện lại ta tức thì
                self.trigger_broadcast()
            elif event == "status_changed":
                self.output(
                    f"[*] {peer.name} đã đổi trạng thái: {old_status} -> {peer.status}."
                )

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
