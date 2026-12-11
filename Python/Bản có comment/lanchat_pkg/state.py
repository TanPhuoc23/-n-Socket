"""[BƯỚC ĐỌC 3/7] Quản lý trạng thái dùng chung và đồng bộ đa luồng bằng Lock.

================================================================================
TỔNG QUAN FILE NÀY (Ánh xạ mục 5.1: "Dữ liệu dùng chung phải được bảo vệ bằng khóa"):
Ứng dụng có nhiều luồng chạy song song cùng đọc/ghi các biến chung:
  - Luồng `udp-listener` thêm/xóa peer trong `self._peers`.
  - Luồng `Main` duyệt `self._peers` khi gõ `/list`, đổi `current_partner` khi `/chat`.
  - Các luồng `tcp-recv` ghi tin nhắn vào `chat_history` và `unread_messages`.

Nếu KHÔNG dùng khóa (Lock), 2 luồng đụng nhau sẽ gây:
  - `RuntimeError: dictionary changed size during iteration`
  - Sai bộ đếm tin chưa đọc hoặc mất dữ liệu (Race Condition).

[CÂU HỎI VẤN ĐÁP HAY GẶP TRONG FILE NÀY]:
1. "Tại sao dùng `RLock` thay vì `Lock` thường?"
   -> `RLock` (Reentrant Lock) cho phép cùng 1 luồng khóa lồng nhau (nếu hàm A
      đã giữ lock gọi sang hàm B cũng cần lock) mà KHÔNG bị tự deadlock chính mình.
2. "Tại sao các hàm `get_peer()`, `list_online_peers()` lại trả về BẢN SAO (`PeerInfo(**p.__dict__)`)?"
   -> Vì sau khi thoát khỏi khối `with self._lock:`, luồng UDP có thể sửa đổi
      trực tiếp đối tượng `PeerInfo` gốc. Trả về bản sao giúp luồng gọi đọc dữ liệu
      nhất quán 100%, không bị thay đổi nửa chừng.
3. "Tại sao `make_peer_key()` lại phân biệt `local:<port>` và `<ip>:<port>`?"
   -> Khi chạy 2 phiên bản trên CÙNG 1 máy Windows có nhiều card mạng, gói UDP
      từ phiên bản kia có thể tới từ cả IP Wi-Fi (10.11.x.x), card ảo (192.168.137.1)
      và loopback (127.0.0.1). Gom chung về 1 khóa `local:<port>` giúp KHÔNG bị
      trùng 1 người thành 3 dòng trong `/list`!
4. "Tại sao lại cần thêm `self._send_locks` riêng cho từng kết nối TCP?"
   -> Để 2 luồng không bao giờ gọi `sock.sendall()` đan xen byte lên CÙNG một socket
      TCP (ví dụ Main đang gửi tin chat trong lúc luồng khác gửi `BYE|`).
================================================================================
"""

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

    peer_key: str               # Khóa định danh duy nhất ('local:5001' hoặc '192.168.1.12:5000')
    name: str                   # Tên hiển thị (vd 'Minh')
    ip: str                     # Địa chỉ IP dùng để mở kết nối TCP tới máy này
    tcp_port: int               # Cổng TCP máy này đang lắng nghe
    status: str = "online"      # 'online' hoặc 'away'
    last_seen: float = 0.0      # Mốc thời gian (monotonic) lần cuối nhận gói HELLO (để tính timeout 10s)
    groups: tuple[str, ...] = ()  # Các nhóm chat mà máy này đang tham gia


@dataclass(frozen=True)
class ChatMessage:
    """Một dòng tin nhắn lưu trong lịch sử hoặc hàng đợi tin chưa đọc."""

    timestamp: float
    sender: str
    text: str
    outgoing: bool = False      # True nếu là tin do chính mình gửi đi


def get_local_ip_addresses() -> set[str]:
    """Liệt kê toàn bộ địa chỉ IPv4 của chính máy đang chạy chương trình.

    [TẠI SAO?]: Để nhận diện gói UDP do CHÍNH MÌNH phát ra (bỏ qua không tự thêm
    vào `/list`) và nhận diện phiên bản khác chạy trên cùng 1 máy tính.
    """
    ips: set[str] = {"127.0.0.1", "0.0.0.0"}

    # Mẹo kinh điển trong lập trình mạng: gọi connect() trên socket UDP tới 8.8.8.8:80
    # KHÔNG hề gửi gói tin nào ra Internet, mà chỉ hỏi bảng định tuyến HĐH xem
    # "Nếu muốn đi ra mạng thì HĐH chọn địa chỉ IP card mạng chính nào?"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))
            primary_ip = probe.getsockname()[0]
            if primary_ip:
                ips.add(primary_ip)
    except OSError:
        pass

    # Thu thập thêm tất cả IPv4 của các card mạng khác (Ethernet, Mobile Hotspot, VirtualBox...)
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
    """Lấy địa chỉ IP mạng LAN chính để hiển thị cho người dùng (trả về 127.0.0.1 nếu ngoại tuyến)."""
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
    """Kho dữ liệu dùng chung trung tâm của ứng dụng, bảo vệ toàn diện bằng `RLock`."""

    def __init__(self, my_name: str, my_tcp_port: int, self_ips: set[str] | None = None) -> None:
        self._lock = threading.RLock()  # Khóa chính bảo vệ mọi dict/set bên dưới
        self.my_name = my_name
        self.my_tcp_port = my_tcp_port
        self._my_status = "online"
        self.self_ips: set[str] = set(self_ips) if self_ips is not None else get_local_ip_addresses()
        self._primary_ip: str = get_primary_lan_ip()

        # Bảng người dùng trực tuyến: key = peer_key, value = PeerInfo
        self._peers: dict[str, PeerInfo] = {}
        # Nhớ tên gần nhất của từng peer_key (để báo đúng tên kể cả khi họ vừa ngoại tuyến)
        self._peer_names: dict[str, str] = {}
        # Bản chụp thứ tự của lần gõ `/list` gần nhất -> đảm bảo `/chat 2` mở đúng người số 2 vừa thấy
        self._last_listed_keys: list[str] = []
        # Đối tác đang trò chuyện 1-1 hiện tại (None nếu chưa chọn hoặc đang chat nhóm)
        self._current_partner_key: str | None = None

        # Lịch sử chat và hàng đợi tin chưa đọc cho trò chuyện 1-1 (mục 3.3)
        self._chat_history: dict[str, list[ChatMessage]] = {}
        self._unread_messages: dict[str, list[ChatMessage]] = {}

        # Trạng thái phòng chat nhóm P2P (chỉ có 1 trong 2: _current_partner_key hoặc _current_group)
        self._my_groups: set[str] = set()
        self._current_group: str | None = None
        self._last_listed_groups: list[str] = []
        self._group_history: dict[str, list[ChatMessage]] = {}
        self._group_unread: dict[str, list[ChatMessage]] = {}

        # Bảng các socket TCP trò chuyện đang mở (key = peer_key) để tái sử dụng cho 2 chiều
        self._chat_sockets: dict[str, socket.socket] = {}
        # Khóa gửi riêng cho từng socket TCP tránh 2 luồng ghi đè byte lên nhau
        self._send_locks: dict[str, threading.Lock] = {}

    # ------------------------------------------------------------------
    # Định danh máy ngang hàng
    # ------------------------------------------------------------------

    def is_local_ip(self, ip: str) -> bool:
        """Kiểm tra một địa chỉ IP có thuộc chính máy tính này không."""
        return ip in self.self_ips or ip.startswith("127.")

    def is_self(self, ip: str, tcp_port: int) -> bool:
        """Kiểm tra gói tin UDP có phải do chính tiến trình này gửi ra không.

        Hai phiên bản trên cùng 1 máy chắc chắn KHÁC cổng TCP (vd 5000 vs 5001),
        nên chỉ bỏ qua khi VỪA trùng IP cục bộ VỪA trùng đúng cổng TCP của mình.
        """
        return tcp_port == self.my_tcp_port and self.is_local_ip(ip)

    def make_peer_key(self, ip: str, tcp_port: int) -> str:
        """Chuẩn hóa khóa định danh máy ngang hàng (khử trùng lặp đa card mạng)."""
        if self.is_local_ip(ip):
            return f"local:{tcp_port}"
        return f"{ip}:{tcp_port}"

    # ------------------------------------------------------------------
    # Trạng thái cá nhân (online / away)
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
    # Quản lý bảng người dùng trực tuyến (được gọi bởi luồng UDP listener)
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
        """Thêm mới hoặc cập nhật peer khi nhận gói UDP HELLO.

        [LƯU Ý]: Dùng `time.monotonic()` thay vì `time.time()` để đo khoảng timeout 10s
        vì đồng hồ monotonic luôn tăng đều, không bị nhảy lùi khi Windows tự đồng bộ giờ.
        """
        ts = time.monotonic() if now is None else now
        peer_key = self.make_peer_key(ip, tcp_port)
        clean_groups = tuple(sorted({g for g in (sanitize_group_name(x) for x in groups) if g}))
        new_group_set = set(clean_groups)

        with self._lock:
            existing = self._peers.get(peer_key)
            if existing is None:
                # Máy ngang hàng mới xuất hiện lần đầu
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

            # Máy ngang hàng đã tồn tại -> gia hạn `last_seen` và kiểm tra thay đổi trạng thái/nhóm
            old_status = existing.status
            old_group_set = set(existing.groups)
            existing.name = name
            self._peer_names[peer_key] = name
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
        """Xóa ngay một peer khi nhận gói UDP GOODBYE."""
        with self._lock:
            removed = self._peers.pop(peer_key, None)
            if removed is None:
                return None
            return PeerInfo(**removed.__dict__)

    def prune_expired_peers(self, timeout: float, now: float | None = None) -> list[PeerInfo]:
        """[MỤC 3.1] Quét và xóa các peer quá `timeout` (10 giây) không gửi gói HELLO."""
        ts = time.monotonic() if now is None else now
        expired: list[PeerInfo] = []
        with self._lock:
            # Gom danh sách khóa cần xóa trước rồi mới pop (không vừa duyệt vừa xóa dict)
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
        """Tìm peer theo IP khi có client thô (như netcat) kết nối TCP mà không gửi IDENT."""
        with self._lock:
            matches = [p for p in self._peers.values() if p.ip == ip]
            if len(matches) == 1:
                return PeerInfo(**matches[0].__dict__)
            return None

    def list_online_peers(self, record_snapshot: bool = True) -> list[tuple[PeerInfo, int]]:
        """Trả về danh sách người dùng trực tuyến sắp theo tên, kèm số tin chưa đọc."""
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
        """Chuyển đổi tham số của lệnh `/chat <tên|số>` thành đối tượng `PeerInfo`.

        - Nếu nhập số (vd `/chat 1`): tra theo bản chụp danh sách `/list` gần nhất.
        - Nếu nhập tên (vd `/chat Minh`): tìm không phân biệt hoa/thường trong `self._peers`;
          nếu có 2 người trùng tên thì yêu cầu chọn theo số thứ tự.
        - Trường hợp đặc biệt: nếu người đó đã mở TCP nhắn cho mình trước khi gói UDP HELLO
          kịp đến, vẫn cho phép chuyển sang socket TCP đang mở đó ngay lập tức!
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

            q_lower = query.lower()
            matches = [p for p in self._peers.values() if p.name.lower() == q_lower]
            if len(matches) == 1:
                return PeerInfo(**matches[0].__dict__), None
            if len(matches) > 1:
                return (
                    None,
                    f"Có {len(matches)} người dùng cùng tên '{query}'. Hãy gõ /list rồi dùng /chat <số thứ tự>.",
                )

            # Kiểm tra các kết nối TCP đang hoạt động (trường hợp nhận tin trước gói UDP HELLO)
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

            for key, known_name in self._peer_names.items():
                if known_name.lower() == q_lower:
                    return None, f"Người dùng '{known_name}' hiện đã ngoại tuyến."
            return (
                None,
                f"Không tìm thấy người dùng '{query}' đang trực tuyến. Gõ /list để kiểm tra.",
            )

    # ------------------------------------------------------------------
    # Quản lý cuộc trò chuyện 1-1, lịch sử và tin chưa đọc (mục 3.3)
    # ------------------------------------------------------------------

    def get_current_partner(self) -> tuple[str | None, PeerInfo | None, str | None]:
        with self._lock:
            key = self._current_partner_key
            if key is None:
                return None, None, None
            peer = self._peers.get(key)
            peer_copy = PeerInfo(**peer.__dict__) if peer is not None else None
            name = peer.name if peer is not None else self._peer_names.get(key, key)
            return key, peer_copy, name

    def set_current_partner(self, peer_key: str | None) -> list[ChatMessage]:
        """Chuyển đối tác trò chuyện 1-1 hiện tại và lấy toàn bộ tin chưa đọc của người đó."""
        with self._lock:
            self._current_partner_key = peer_key
            if peer_key is not None:
                # Thoát khung hiển thị nhóm (nhưng KHÔNG rời tư cách thành viên nhóm)
                self._current_group = None
            if peer_key is None:
                return []
            unread = self._unread_messages.pop(peer_key, [])
            return list(unread)

    def clear_current_partner_if(self, peer_key: str) -> bool:
        with self._lock:
            if self._current_partner_key == peer_key:
                self._current_partner_key = None
                return True
            return False

    def record_incoming_message(self, peer_key: str, sender_name: str, text: str) -> tuple[bool, int]:
        """[MỤC 3.3] Phân loại tin nhắn đến: in ngay nếu đúng đối tác, ngược lại lưu chưa đọc."""
        msg = ChatMessage(timestamp=time.time(), sender=sender_name, text=text, outgoing=False)
        with self._lock:
            self._peer_names[peer_key] = sender_name
            self._chat_history.setdefault(peer_key, []).append(msg)
            if self._current_partner_key == peer_key:
                return True, 0  # Đúng đối tác đang chat -> hiển thị ngay lập tức
            unread_list = self._unread_messages.setdefault(peer_key, [])
            unread_list.append(msg)
            return False, len(unread_list)  # Khác đối tác -> trả về tổng số tin chưa đọc

    def record_outgoing_message(self, peer_key: str, text: str) -> None:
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
    # Quản lý phòng chat nhóm ngang hàng (P2P Group Chat)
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
        """Tạo mới hoặc tham gia một nhóm chat, đồng thời chuyển sang khung chat nhóm đó."""
        group = sanitize_group_name(raw_group_name)
        if not group:
            return None, False, []
        with self._lock:
            newly_joined = group not in self._my_groups
            self._my_groups.add(group)
            unread: list[ChatMessage] = []
            if switch_active:
                self._current_partner_key = None  # Tạm rời khung 1-1 để mở khung nhóm
                self._current_group = group
                unread = list(self._group_unread.pop(group, []))
            return group, newly_joined, unread

    def leave_group_membership(self, raw_group_name: str) -> tuple[str | None, bool]:
        """Rời hẳn khỏi tư cách thành viên một nhóm (xóa khỏi `_my_groups`)."""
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
        with self._lock:
            prev = self._current_group
            self._current_group = None
            return prev

    def get_group_members(self, group_name: str) -> list[PeerInfo]:
        """Tìm tất cả các máy ngang hàng trực tuyến khác đang tham gia nhóm `group_name`."""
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
        """Tổng hợp toàn bộ nhóm chat đang tồn tại trên mạng LAN (từ bản thân + từ các peer)."""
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
        """Hỗ trợ cả `/group <số thứ tự>` (như `/chat 1`) lẫn `/group <tên nhóm>`."""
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
        """Ghi nhận tin nhắn nhóm đến. Chỉ chấp nhận nếu bản thân đang là thành viên nhóm."""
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
    # Quản lý bảng kết nối TCP và khóa gửi từng socket
    # ------------------------------------------------------------------

    def get_send_lock(self, peer_key: str) -> threading.Lock:
        with self._lock:
            lock = self._send_locks.get(peer_key)
            if lock is None:
                lock = threading.Lock()
                self._send_locks[peer_key] = lock
            return lock

    def register_chat_socket(self, peer_key: str, sock: socket.socket) -> socket.socket | None:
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
        with self._lock:
            current = self._chat_sockets.get(peer_key)
            if current is None:
                return None
            if expected_sock is not None and current is not expected_sock:
                return None
            return self._chat_sockets.pop(peer_key, None)

    def pop_all_chat_sockets(self) -> list[tuple[str, socket.socket]]:
        """Thu hồi toàn bộ socket trò chuyện khi thoát chương trình (/quit)."""
        with self._lock:
            items = list(self._chat_sockets.items())
            self._chat_sockets.clear()
            self._current_partner_key = None
            self._current_group = None
            return items
