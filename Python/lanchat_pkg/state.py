"""Quản lý trạng thái dùng chung của ứng dụng với đồng bộ luồng (Lock)."""

from __future__ import annotations

import socket
import threading
import time
from dataclasses import dataclass
from typing import Iterable

from .config import VALID_STATUSES
from .protocol import sanitize_group_name


@dataclass
class PeerInfo:
    """Thông tin của một máy ngang hàng đang trực tuyến trong mạng LAN."""

    peer_key: str
    name: str
    ip: str
    tcp_port: int
    status: str = "online"
    last_seen: float = 0.0
    groups: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChatMessage:
    """Một tin nhắn trong lịch sử trò chuyện."""

    timestamp: float
    sender: str
    text: str
    outgoing: bool = False


def get_local_ip_addresses() -> set[str]:
    """Thu thập các địa chỉ IPv4 nội bộ của máy hiện tại để nhận diện chính mình và local peer."""
    ips: set[str] = {"127.0.0.1", "0.0.0.0"}

    # Xác định IP giao diện mạng chính (không gửi gói tin ra ngoài vì dùng UDP connect)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))
            primary_ip = probe.getsockname()[0]
            if primary_ip:
                ips.add(primary_ip)
    except OSError:
        pass

    # Thu thập thêm các IP gắn với hostname
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            addr = info[4][0]
            if addr:
                ips.add(addr)
    except OSError:
        pass

    return ips


def get_primary_lan_ip() -> str:
    """Lấy địa chỉ IP mạng LAN ưu tiên (trả về 127.0.0.1 nếu đang ngoại tuyến)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))
            ip = probe.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass

    for ip in sorted(get_local_ip_addresses()):
        if not ip.startswith("127.") and ip != "0.0.0.0":
            return ip
    return "127.0.0.1"


class AppState:
    """Lưu trữ tập trung dữ liệu dùng chung giữa các luồng, bảo vệ bằng RLock.

    Dữ liệu được bảo vệ gồm:
    - Danh sách người dùng trực tuyến (`peers`) và bản chụp danh sách `/list`
    - Trạng thái hiện tại của bản thân (`my_status`)
    - Đối tác trò chuyện hiện tại (`current_partner_key`)
    - Lịch sử trò chuyện (`chat_history`) và hàng đợi tin nhắn chưa đọc (`unread_messages`)
    - Bảng kết nối TCP trò chuyện đang mở (`chat_sockets`) và khóa gửi từng kết nối (`send_locks`)
    """

    def __init__(self, my_name: str, my_tcp_port: int, self_ips: set[str] | None = None) -> None:
        self._lock = threading.RLock()
        self.my_name = my_name
        self.my_tcp_port = my_tcp_port
        self._my_status = "online"
        self.self_ips: set[str] = set(self_ips) if self_ips is not None else get_local_ip_addresses()
        self._primary_ip: str = get_primary_lan_ip()

        self._peers: dict[str, PeerInfo] = {}
        self._peer_names: dict[str, str] = {}
        self._last_listed_keys: list[str] = []
        self._current_partner_key: str | None = None

        self._chat_history: dict[str, list[ChatMessage]] = {}
        self._unread_messages: dict[str, list[ChatMessage]] = {}

        # Trạng thái phòng chat nhóm (P2P Group Chat)
        self._my_groups: set[str] = set()
        self._current_group: str | None = None
        self._last_listed_groups: list[str] = []
        self._group_history: dict[str, list[ChatMessage]] = {}
        self._group_unread: dict[str, list[ChatMessage]] = {}

        self._chat_sockets: dict[str, socket.socket] = {}
        self._send_locks: dict[str, threading.Lock] = {}

    # ------------------------------------------------------------------
    # Định danh máy ngang hàng
    # ------------------------------------------------------------------

    def is_local_ip(self, ip: str) -> bool:
        """Kiểm tra địa chỉ IP có thuộc máy cục bộ hay không."""
        return ip in self.self_ips or ip.startswith("127.")

    def is_self(self, ip: str, tcp_port: int) -> bool:
        """Kiểm tra gói tin có phải do chính phiên bản chương trình này gửi ra hay không."""
        return tcp_port == self.my_tcp_port and self.is_local_ip(ip)

    def make_peer_key(self, ip: str, tcp_port: int) -> str:
        """Tạo khóa định danh chuẩn hóa cho máy ngang hàng.

        Nếu máy ngang hàng chạy trên cùng một máy tính (nhiều phiên bản để kiểm thử),
        khóa sẽ là `local:<tcp_port>` nhằm gom nhất quán giữa gói LAN IP và 127.0.0.1.
        Nếu là máy khác trong LAN, khóa là `<ip>:<tcp_port>`.
        """
        if self.is_local_ip(ip):
            return f"local:{tcp_port}"
        return f"{ip}:{tcp_port}"

    # ------------------------------------------------------------------
    # Trạng thái bản thân
    # ------------------------------------------------------------------

    @property
    def my_status(self) -> str:
        with self._lock:
            return self._my_status

    def set_my_status(self, new_status: str) -> bool:
        status = new_status.strip().lower()
        if status not in VALID_STATUSES:
            return False
        with self._lock:
            self._my_status = status
        return True

    # ------------------------------------------------------------------
    # Quản lý danh sách peer trực tuyến (UDP)
    # ------------------------------------------------------------------

    def upsert_peer(
        self,
        name: str,
        ip: str,
        tcp_port: int,
        status: str,
        groups: Iterable[str] = (),
        now: float | None = None,
    ) -> tuple[str, PeerInfo, str | None, set[str], set[str]]:
        """Thêm mới hoặc cập nhật peer khi nhận gói HELLO.

        Trả về `(event, peer_copy, old_status, joined_groups, left_groups)`.
        """
        ts = time.monotonic() if now is None else now
        peer_key = self.make_peer_key(ip, tcp_port)
        clean_groups = tuple(sorted({g for g in (sanitize_group_name(x) for x in groups) if g}))
        new_group_set = set(clean_groups)

        with self._lock:
            existing = self._peers.get(peer_key)
            if existing is None:
                peer = PeerInfo(
                    peer_key=peer_key,
                    name=name,
                    ip=ip,
                    tcp_port=tcp_port,
                    status=status,
                    last_seen=ts,
                    groups=clean_groups,
                )
                self._peers[peer_key] = peer
                self._peer_names[peer_key] = name
                return "joined", PeerInfo(**peer.__dict__), None, new_group_set, set()

            old_status = existing.status
            old_group_set = set(existing.groups)
            existing.name = name
            self._peer_names[peer_key] = name
            # Với peer cục bộ, ưu tiên IP LAN chính (tránh bị ghi đè bởi 127.0.0.1 hay card ảo)
            if peer_key.startswith("local:"):
                if ip == self._primary_ip or existing.ip.startswith("127."):
                    existing.ip = ip
            else:
                existing.ip = ip
            existing.tcp_port = tcp_port
            existing.status = status
            existing.last_seen = ts
            existing.groups = clean_groups

            event = "status_changed" if old_status != status else "updated"
            joined_groups = new_group_set - old_group_set
            left_groups = old_group_set - new_group_set
            return event, PeerInfo(**existing.__dict__), old_status, joined_groups, left_groups

    def remove_peer(self, peer_key: str) -> PeerInfo | None:
        """Xóa một peer khỏi danh sách trực tuyến (khi nhận GOODBYE)."""
        with self._lock:
            removed = self._peers.pop(peer_key, None)
            if removed is None:
                return None
            return PeerInfo(**removed.__dict__)

    def prune_expired_peers(self, timeout: float, now: float | None = None) -> list[PeerInfo]:
        """Xóa các peer không gửi tín hiệu quá `timeout` giây và trả về danh sách đã xóa."""
        ts = time.monotonic() if now is None else now
        expired: list[PeerInfo] = []
        with self._lock:
            to_delete = [
                key for key, peer in self._peers.items() if (ts - peer.last_seen) > timeout
            ]
            for key in to_delete:
                peer = self._peers.pop(key)
                expired.append(PeerInfo(**peer.__dict__))
        return expired

    def get_peer(self, peer_key: str) -> PeerInfo | None:
        with self._lock:
            peer = self._peers.get(peer_key)
            return PeerInfo(**peer.__dict__) if peer is not None else None

    def get_peer_display_name(self, peer_key: str) -> str:
        with self._lock:
            peer = self._peers.get(peer_key)
            if peer is not None:
                return peer.name
            return self._peer_names.get(peer_key, peer_key)

    def remember_peer_name(self, peer_key: str, name: str) -> None:
        with self._lock:
            self._peer_names[peer_key] = name

    def find_unique_peer_by_ip(self, ip: str) -> PeerInfo | None:
        """Tìm peer theo địa chỉ IP nếu chỉ có duy nhất một peer trực tuyến tại IP đó."""
        with self._lock:
            matches = [p for p in self._peers.values() if p.ip == ip]
            if len(matches) == 1:
                return PeerInfo(**matches[0].__dict__)
            return None

    def list_online_peers(self, record_snapshot: bool = True) -> list[tuple[PeerInfo, int]]:
        """Trả về danh sách `(PeerInfo, unread_count)` đã sắp xếp ổn định."""
        with self._lock:
            ordered = sorted(
                self._peers.values(),
                key=lambda p: (p.name.lower(), p.ip, p.tcp_port),
            )
            if record_snapshot:
                self._last_listed_keys = [p.peer_key for p in ordered]
            return [
                (PeerInfo(**p.__dict__), len(self._unread_messages.get(p.peer_key, [])))
                for p in ordered
            ]

    def online_count(self) -> int:
        with self._lock:
            return len(self._peers)

    def total_unread_count(self) -> int:
        with self._lock:
            direct = sum(len(msgs) for msgs in self._unread_messages.values())
            group = sum(len(msgs) for msgs in self._group_unread.values())
            return direct + group

    def resolve_peer_target(self, target: str) -> tuple[PeerInfo | None, str | None]:
        """Tìm đối tác theo số thứ tự (từ /list) hoặc theo tên.

        Trả về `(PeerInfo, None)` nếu hợp lệ, hoặc `(None, error_message)` nếu lỗi.
        """
        query = target.strip()
        if not query:
            return None, "Vui lòng nhập tên hoặc số thứ tự. Ví dụ: /chat Minh hoặc /chat 1"

        with self._lock:
            if query.isdigit():
                idx = int(query)
                keys = self._last_listed_keys
                if not keys:
                    ordered = sorted(
                        self._peers.values(),
                        key=lambda p: (p.name.lower(), p.ip, p.tcp_port),
                    )
                    keys = [p.peer_key for p in ordered]
                if idx < 1 or idx > len(keys):
                    return (
                        None,
                        f"Số thứ tự {idx} không hợp lệ. Gõ /list để xem danh sách trực tuyến.",
                    )
                key = keys[idx - 1]
                peer = self._peers.get(key)
                if peer is None:
                    name = self._peer_names.get(key, f"#{idx}")
                    return None, f"Người dùng '{name}' hiện đã ngoại tuyến."
                return PeerInfo(**peer.__dict__), None

            # Tìm theo tên (không phân biệt hoa/thường)
            q_lower = query.lower()
            matches = [p for p in self._peers.values() if p.name.lower() == q_lower]
            if len(matches) == 1:
                return PeerInfo(**matches[0].__dict__), None
            if len(matches) > 1:
                return (
                    None,
                    f"Có {len(matches)} người dùng cùng tên '{query}'. Hãy gõ /list rồi dùng /chat <số thứ tự>.",
                )

            # Nếu chưa kịp có trong bảng UDP nhưng đã có kết nối TCP trò chuyện đang mở,
            # vẫn cho phép chuyển sang đối tác đó ngay lập tức
            for key, sock in self._chat_sockets.items():
                known_name = self._peer_names.get(key, "")
                if known_name.lower() == q_lower:
                    try:
                        remote_ip, remote_port = sock.getpeername()
                    except OSError:
                        remote_ip, remote_port = "127.0.0.1", 0
                    return (
                        PeerInfo(
                            peer_key=key,
                            name=known_name,
                            ip=remote_ip,
                            tcp_port=remote_port,
                            status="online",
                            last_seen=time.monotonic(),
                        ),
                        None,
                    )

            # Nếu không có trong danh sách trực tuyến, kiểm tra xem người đó từng trực tuyến chưa
            for key, known_name in self._peer_names.items():
                if known_name.lower() == q_lower:
                    return None, f"Người dùng '{known_name}' hiện đã ngoại tuyến."
            return (
                None,
                f"Không tìm thấy người dùng '{query}' đang trực tuyến. Gõ /list để kiểm tra.",
            )

    # ------------------------------------------------------------------
    # Quản lý cuộc trò chuyện, lịch sử và tin nhắn chưa đọc
    # ------------------------------------------------------------------

    def get_current_partner(self) -> tuple[str | None, PeerInfo | None, str | None]:
        """Trả về `(peer_key, peer_info_or_none, display_name_or_none)`."""
        with self._lock:
            key = self._current_partner_key
            if key is None:
                return None, None, None
            peer = self._peers.get(key)
            peer_copy = PeerInfo(**peer.__dict__) if peer is not None else None
            name = peer.name if peer is not None else self._peer_names.get(key, key)
            return key, peer_copy, name

    def set_current_partner(self, peer_key: str | None) -> list[ChatMessage]:
        """Đặt đối tác trò chuyện 1-1 hiện tại và trả về (đồng thời xóa) danh sách tin chưa đọc."""
        with self._lock:
            self._current_partner_key = peer_key
            if peer_key is not None:
                self._current_group = None
            if peer_key is None:
                return []
            unread = self._unread_messages.pop(peer_key, [])
            return list(unread)

    def clear_current_partner_if(self, peer_key: str) -> bool:
        """Xóa đối tác hiện tại nếu đúng bằng peer_key."""
        with self._lock:
            if self._current_partner_key == peer_key:
                self._current_partner_key = None
                return True
            return False

    def record_incoming_message(self, peer_key: str, sender_name: str, text: str) -> tuple[bool, int]:
        """Ghi nhận tin nhắn đến.

        Trả về `(is_active_partner, unread_count)`:
        - `(True, 0)` nếu người gửi chính là đối tác trò chuyện hiện tại.
        - `(False, N)` nếu không phải đối tác hiện tại (đã lưu vào hàng đợi chưa đọc).
        """
        msg = ChatMessage(timestamp=time.time(), sender=sender_name, text=text, outgoing=False)
        with self._lock:
            self._peer_names[peer_key] = sender_name
            self._chat_history.setdefault(peer_key, []).append(msg)
            if self._current_partner_key == peer_key:
                return True, 0
            unread_list = self._unread_messages.setdefault(peer_key, [])
            unread_list.append(msg)
            return False, len(unread_list)

    def record_outgoing_message(self, peer_key: str, text: str) -> None:
        """Ghi nhận tin nhắn đã gửi đi vào lịch sử trò chuyện."""
        msg = ChatMessage(timestamp=time.time(), sender=self.my_name, text=text, outgoing=True)
        with self._lock:
            self._chat_history.setdefault(peer_key, []).append(msg)

    def get_history(self, peer_key: str) -> list[ChatMessage]:
        with self._lock:
            return list(self._chat_history.get(peer_key, []))

    def get_unread_count(self, peer_key: str) -> int:
        with self._lock:
            return len(self._unread_messages.get(peer_key, []))

    # ------------------------------------------------------------------
    # Quản lý phòng chat nhóm (P2P Group Chat)
    # ------------------------------------------------------------------

    def get_my_groups(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._my_groups))

    def is_in_group(self, group_name: str) -> bool:
        g = sanitize_group_name(group_name)
        with self._lock:
            return g in self._my_groups

    def get_current_group(self) -> str | None:
        with self._lock:
            return self._current_group

    def join_group(
        self, raw_group_name: str, switch_active: bool = True
    ) -> tuple[str | None, bool, list[ChatMessage]]:
        """Tham gia (hoặc tạo mới) một nhóm chat.

        Trả về `(normalized_name, newly_joined, unread_messages)`.
        """
        group = sanitize_group_name(raw_group_name)
        if not group:
            return None, False, []
        with self._lock:
            newly_joined = group not in self._my_groups
            self._my_groups.add(group)
            unread: list[ChatMessage] = []
            if switch_active:
                self._current_partner_key = None
                self._current_group = group
                unread = list(self._group_unread.pop(group, []))
            return group, newly_joined, unread

    def leave_group_membership(self, raw_group_name: str) -> tuple[str | None, bool]:
        """Rời khỏi tư cách thành viên một nhóm chat (xóa khỏi my_groups)."""
        group = sanitize_group_name(raw_group_name)
        if not group:
            return None, False
        with self._lock:
            if group not in self._my_groups:
                return group, False
            self._my_groups.discard(group)
            self._group_unread.pop(group, None)
            if self._current_group == group:
                self._current_group = None
            return group, True

    def clear_current_group(self) -> str | None:
        """Đóng khung trò chuyện nhóm hiện tại (vẫn giữ tư cách thành viên)."""
        with self._lock:
            prev = self._current_group
            self._current_group = None
            return prev

    def get_group_members(self, group_name: str) -> list[PeerInfo]:
        """Trả về danh sách các peer trực tuyến khác đang ở trong nhóm `group_name`."""
        group = sanitize_group_name(group_name)
        with self._lock:
            members = [
                PeerInfo(**p.__dict__)
                for p in self._peers.values()
                if group in p.groups
            ]
            members.sort(key=lambda p: (p.name.lower(), p.ip, p.tcp_port))
            return members

    def list_all_groups(
        self, record_snapshot: bool = True
    ) -> list[tuple[str, bool, list[str], int]]:
        """Trả về danh sách `(group_name, joined, member_names, unread_count)` toàn mạng LAN."""
        with self._lock:
            all_names: set[str] = set(self._my_groups)
            for peer in self._peers.values():
                all_names.update(peer.groups)

            ordered = sorted(all_names)
            if record_snapshot:
                self._last_listed_groups = list(ordered)

            result: list[tuple[str, bool, list[str], int]] = []
            for name in ordered:
                joined = name in self._my_groups
                members = sorted(
                    (p for p in self._peers.values() if name in p.groups),
                    key=lambda p: (p.name.lower(), p.ip, p.tcp_port),
                )
                member_names = ([f"{self.my_name} (bạn)"] if joined else []) + [
                    m.name for m in members
                ]
                unread = len(self._group_unread.get(name, []))
                result.append((name, joined, member_names, unread))
            return result

    def resolve_group_target(self, target: str) -> tuple[str | None, str | None]:
        """Xác định tên nhóm từ số thứ tự (sau lệnh /group) hoặc tên nhóm trực tiếp."""
        query = target.strip()
        if not query:
            return None, "Vui lòng nhập tên hoặc số thứ tự nhóm. Ví dụ: /group nhom1 hoặc /group 1"

        with self._lock:
            if query.isdigit():
                idx = int(query)
                names = self._last_listed_groups
                if not names:
                    all_names: set[str] = set(self._my_groups)
                    for peer in self._peers.values():
                        all_names.update(peer.groups)
                    names = sorted(all_names)
                if idx < 1 or idx > len(names):
                    return (
                        None,
                        f"Số thứ tự nhóm {idx} không hợp lệ. Gõ /group để xem danh sách nhóm.",
                    )
                return names[idx - 1], None

        normalized = sanitize_group_name(query)
        if not normalized:
            return None, "Tên nhóm không hợp lệ."
        return normalized, None

    def record_incoming_group_message(
        self, group_name: str, sender_name: str, text: str
    ) -> tuple[bool, bool, int]:
        """Ghi nhận tin nhắn nhóm đến.

        Trả về `(accepted, is_active_group, unread_count)`.
        """
        group = sanitize_group_name(group_name)
        msg = ChatMessage(timestamp=time.time(), sender=sender_name, text=text, outgoing=False)
        with self._lock:
            if group not in self._my_groups:
                return False, False, 0
            self._group_history.setdefault(group, []).append(msg)
            if self._current_group == group:
                return True, True, 0
            unread_list = self._group_unread.setdefault(group, [])
            unread_list.append(msg)
            return True, False, len(unread_list)

    def record_outgoing_group_message(self, group_name: str, text: str) -> None:
        group = sanitize_group_name(group_name)
        msg = ChatMessage(timestamp=time.time(), sender=self.my_name, text=text, outgoing=True)
        with self._lock:
            self._group_history.setdefault(group, []).append(msg)

    def get_group_history(self, group_name: str) -> list[ChatMessage]:
        group = sanitize_group_name(group_name)
        with self._lock:
            return list(self._group_history.get(group, []))

    # ------------------------------------------------------------------
    # Quản lý kết nối TCP trò chuyện và khóa gửi dữ liệu
    # ------------------------------------------------------------------

    def get_send_lock(self, peer_key: str) -> threading.Lock:
        with self._lock:
            lock = self._send_locks.get(peer_key)
            if lock is None:
                lock = threading.Lock()
                self._send_locks[peer_key] = lock
            return lock

    def register_chat_socket(self, peer_key: str, sock: socket.socket) -> socket.socket | None:
        """Gán socket trò chuyện hoạt động cho `peer_key`, trả về socket cũ (nếu có)."""
        with self._lock:
            old = self._chat_sockets.get(peer_key)
            self._chat_sockets[peer_key] = sock
            return old if old is not sock else None

    def get_chat_socket(self, peer_key: str) -> socket.socket | None:
        with self._lock:
            return self._chat_sockets.get(peer_key)

    def unregister_chat_socket(
        self, peer_key: str, expected_sock: socket.socket | None = None
    ) -> socket.socket | None:
        """Gỡ socket trò chuyện của `peer_key` nếu khớp với `expected_sock` (hoặc bất kỳ)."""
        with self._lock:
            current = self._chat_sockets.get(peer_key)
            if current is None:
                return None
            if expected_sock is not None and current is not expected_sock:
                return None
            return self._chat_sockets.pop(peer_key, None)

    def pop_all_chat_sockets(self) -> list[tuple[str, socket.socket]]:
        """Lấy và gỡ toàn bộ socket trò chuyện đang mở để đóng khi thoát chương trình."""
        with self._lock:
            items = list(self._chat_sockets.items())
            self._chat_sockets.clear()
            self._current_partner_key = None
            self._current_group = None
            return items
