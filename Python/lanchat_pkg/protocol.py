"""Giao thức tầng ứng dụng cho UDP (hiện diện) và TCP (đóng khung tin nhắn/tệp).

Định dạng gói tin UDP:
    HELLO|<name>|<tcp_port>|<status>
    HELLO|<name>|<tcp_port>|<status>|<group1,group2,...>
    GOODBYE|<name>|<tcp_port>

Định dạng khung dữ liệu TCP:
    IDENT|<name>|<tcp_port>|
    MSG|<byte_length>|<utf-8 text>
    GMSG|<group_name>|<byte_length>|<utf-8 text>
    FILE|<filename>|<size_in_bytes>|<raw file bytes>
    FILE_ACK|<status>|
    BYE|
"""

from __future__ import annotations

import os
import re
import socket
import threading
import time
from dataclasses import dataclass
from typing import Callable, Iterable

from .config import (
    FILE_CHUNK_SIZE,
    FILE_TRANSFER_TIMEOUT,
    MAX_FILE_BYTES,
    MAX_HEADER_FIELD_BYTES,
    MAX_MESSAGE_BYTES,
    TCP_RECV_BUFFER_SIZE,
    VALID_STATUSES,
)

_ILLEGAL_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class ProtocolError(Exception):
    """Lỗi định dạng hoặc vi phạm giao thức."""


class IncompleteReadError(ProtocolError, EOFError):
    """Kết nối bị ngắt trước khi nhận đủ số byte yêu cầu."""


@dataclass(frozen=True)
class UdpPresencePacket:
    """Biểu diễn một gói tin quảng bá hiện diện UDP đã giải mã."""

    kind: str  # "HELLO" hoặc "GOODBYE"
    name: str
    tcp_port: int
    status: str = "online"
    groups: tuple[str, ...] = ()


def sanitize_header_field(value: str) -> str:
    """Loại bỏ ký tự phân tách '|' và ký tự xuống dòng khỏi trường header."""
    cleaned = value.replace("\r", " ").replace("\n", " ").replace("|", "_").strip()
    return cleaned or "Unknown"


def sanitize_group_name(raw_name: str) -> str:
    """Chuẩn hóa tên nhóm (bỏ ký tự '#', khoảng trắng/phân tách -> '_', viết thường)."""
    cleaned = raw_name.strip().lstrip("#")
    cleaned = re.sub(r"[\s|,\\/\r\n]+", "_", cleaned).strip("_").lower()
    return cleaned[:48]


def sanitize_filename(raw_filename: str) -> str:
    """Chuẩn hóa tên tệp nhận được, ngăn chặn path traversal (../, ổ đĩa, ký tự cấm)."""
    # Tách theo cả '/' và '\' để an toàn trên cả Windows lẫn Linux/macOS
    parts = [p for p in re.split(r"[\\/]+", raw_filename) if p]
    base = parts[-1] if parts else ""
    base = _ILLEGAL_FILENAME_CHARS.sub("_", base).strip(" .")
    if base in ("", ".", ".."):
        return "received_file"
    # Giới hạn độ dài tên tệp tránh lỗi đường dẫn quá dài trên Windows
    if len(base) > 180:
        stem, ext = os.path.splitext(base)
        base = stem[: 180 - len(ext)] + ext
    return base


def format_size(num_bytes: int) -> str:
    """Định dạng kích thước tệp dễ đọc (B, KB, MB, GB)."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    value = float(num_bytes)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}"
    return f"{num_bytes} B"


def render_progress_bar(done: int, total: int, width: int = 20) -> str:
    """Tạo thanh tiến độ dạng văn bản kèm phần trăm."""
    if total <= 0:
        pct = 100
        filled = width
    else:
        ratio = min(max(done / total, 0.0), 1.0)
        pct = int(ratio * 100)
        filled = int(round(ratio * width))
    bar = "#" * filled + "-" * (width - filled)
    return f"[{bar}] {pct:3d}%"


# ---------------------------------------------------------------------------
# Mã hóa / Giải mã gói UDP
# ---------------------------------------------------------------------------

def encode_hello(
    name: str,
    tcp_port: int,
    status: str,
    groups: Iterable[str] = (),
) -> bytes:
    """Tạo gói tin quảng bá hiện diện: HELLO|<name>|<tcp_port>|<status>[|<g1,g2,...>]."""
    safe_name = sanitize_header_field(name)
    safe_status = status if status in VALID_STATUSES else "online"
    clean_groups = sorted({g for g in (sanitize_group_name(x) for x in groups) if g})
    if clean_groups:
        groups_csv = ",".join(clean_groups)
        return f"HELLO|{safe_name}|{tcp_port}|{safe_status}|{groups_csv}".encode("utf-8")
    return f"HELLO|{safe_name}|{tcp_port}|{safe_status}".encode("utf-8")


def encode_goodbye(name: str, tcp_port: int) -> bytes:
    """Tạo gói tin thông báo rời mạng chủ động: GOODBYE|<name>|<tcp_port>."""
    safe_name = sanitize_header_field(name)
    return f"GOODBYE|{safe_name}|{tcp_port}".encode("utf-8")


def decode_udp_packet(data: bytes) -> UdpPresencePacket | None:
    """Giải mã gói tin UDP hiện diện. Trả về None nếu gói tin không hợp lệ."""
    try:
        text = data.decode("utf-8").strip()
    except UnicodeDecodeError:
        return None
    if not text:
        return None

    parts = text.split("|")
    kind = parts[0].upper()

    if kind == "HELLO" and len(parts) >= 4:
        name = parts[1].strip()
        port_str = parts[2].strip()
        status = parts[3].strip().lower()
        if not name or status not in VALID_STATUSES:
            return None
        try:
            tcp_port = int(port_str)
        except ValueError:
            return None
        if not (1 <= tcp_port <= 65535):
            return None
        groups: tuple[str, ...] = ()
        if len(parts) >= 5 and parts[4].strip():
            groups = tuple(
                sorted({g for g in (sanitize_group_name(x) for x in parts[4].split(",")) if g})
            )
        return UdpPresencePacket(
            kind="HELLO",
            name=name,
            tcp_port=tcp_port,
            status=status,
            groups=groups,
        )

    if kind == "GOODBYE" and len(parts) >= 3:
        name = parts[1].strip()
        port_str = parts[2].strip()
        if not name:
            return None
        try:
            tcp_port = int(port_str)
        except ValueError:
            return None
        if not (1 <= tcp_port <= 65535):
            return None
        return UdpPresencePacket(kind="GOODBYE", name=name, tcp_port=tcp_port)

    return None


# ---------------------------------------------------------------------------
# Mã hóa khung dữ liệu TCP
# ---------------------------------------------------------------------------

def encode_ident(name: str, tcp_port: int) -> bytes:
    """Tạo khung định danh phiên TCP: IDENT|<name>|<tcp_port>|."""
    safe_name = sanitize_header_field(name)
    return f"IDENT|{safe_name}|{tcp_port}|".encode("utf-8")


def encode_msg(text: str) -> bytes:
    """Tạo khung tin nhắn trò chuyện 1-1: MSG|<byte_length>|<utf-8 text>."""
    payload = text.encode("utf-8")
    if len(payload) > MAX_MESSAGE_BYTES:
        raise ProtocolError(f"Tin nhắn vượt quá giới hạn {format_size(MAX_MESSAGE_BYTES)}.")
    header = f"MSG|{len(payload)}|".encode("utf-8")
    return header + payload


def encode_group_msg(group_name: str, text: str) -> bytes:
    """Tạo khung tin nhắn nhóm: GMSG|<group_name>|<byte_length>|<utf-8 text>."""
    safe_group = sanitize_group_name(group_name)
    if not safe_group:
        raise ProtocolError("Tên nhóm không hợp lệ.")
    payload = text.encode("utf-8")
    if len(payload) > MAX_MESSAGE_BYTES:
        raise ProtocolError(f"Tin nhắn nhóm vượt quá giới hạn {format_size(MAX_MESSAGE_BYTES)}.")
    header = f"GMSG|{safe_group}|{len(payload)}|".encode("utf-8")
    return header + payload


def encode_file_header(filename: str, size_in_bytes: int) -> bytes:
    """Tạo phần header của khung truyền tệp: FILE|<filename>|<size_in_bytes>|."""
    if size_in_bytes < 0 or size_in_bytes > MAX_FILE_BYTES:
        raise ProtocolError("Kích thước tệp không hợp lệ.")
    safe_name = sanitize_filename(filename)
    safe_name = sanitize_header_field(safe_name)
    return f"FILE|{safe_name}|{size_in_bytes}|".encode("utf-8")


def encode_file_ack(status: str = "OK") -> bytes:
    """Tạo khung xác nhận đã nhận tệp: FILE_ACK|<status>|."""
    safe_status = sanitize_header_field(status)
    return f"FILE_ACK|{safe_status}|".encode("utf-8")


def encode_bye() -> bytes:
    """Tạo khung kết thúc cuộc trò chuyện: BYE|."""
    return b"BYE|"


# ---------------------------------------------------------------------------
# Bộ đọc luồng TCP có đệm (xử lý partial recv và ranh giới thông điệp)
# ---------------------------------------------------------------------------

class BufferedSocketReader:
    """Đọc chính xác từng khung dữ liệu từ luồng byte TCP.

    TCP là luồng byte không có ranh giới gói tin; một lần recv() có thể trả về
    ít hơn hoặc nhiều hơn một khung dữ liệu. Lớp này giữ lại các byte dư trong
    bộ đệm nội bộ và luôn lặp recv() đến khi đủ số byte cần thiết.
    """

    def __init__(
        self,
        sock: socket.socket,
        stop_event: threading.Event | None = None,
        stall_timeout: float = FILE_TRANSFER_TIMEOUT,
    ) -> None:
        self._sock = sock
        self._stop_event = stop_event
        self._stall_timeout = stall_timeout
        self._buf = bytearray()

    def _should_stop(self) -> bool:
        return self._stop_event is not None and self._stop_event.is_set()

    def _fill(self, max_bytes: int = TCP_RECV_BUFFER_SIZE, wait_indefinitely: bool = False) -> bytes:
        """Nhận thêm dữ liệu từ socket, hỗ trợ timeout để kiểm tra cờ dừng."""
        last_activity = time.monotonic()
        while True:
            if self._should_stop():
                return b""
            try:
                chunk = self._sock.recv(max_bytes)
                return chunk
            except socket.timeout:
                if self._should_stop():
                    return b""
                if wait_indefinitely:
                    continue
                if time.monotonic() - last_activity >= self._stall_timeout:
                    raise TimeoutError("Hết thời gian chờ dữ liệu từ máy ngang hàng.")
                continue

    def read_frame_type(self) -> str | None:
        """Đọc loại khung tiếp theo (tới ký tự '|').

        Trả về None nếu kết nối đóng sạch (EOF) hoặc chương trình đang dừng.
        Bỏ qua các ký tự xuống dòng lẻ (\\r, \\n) giữa các khung để tương thích
        khi kiểm thử thủ công bằng netcat (nc).
        """
        # Bỏ qua \r, \n lẻ giữa hai khung (nếu có)
        while True:
            while self._buf and self._buf[0] in (10, 13):  # '\n', '\r'
                del self._buf[0]
            if self._buf:
                break
            chunk = self._fill(wait_indefinitely=True)
            if not chunk:
                return None
            self._buf.extend(chunk)

        # Đọc tiếp cho tới ký tự phân tách '|'
        while True:
            idx = self._buf.find(b"|")
            if idx != -1:
                raw = bytes(self._buf[:idx])
                del self._buf[: idx + 1]
                try:
                    return raw.decode("utf-8").strip().upper()
                except UnicodeDecodeError as exc:
                    raise ProtocolError("Header khung TCP không phải UTF-8 hợp lệ.") from exc
            if len(self._buf) > MAX_HEADER_FIELD_BYTES:
                raise ProtocolError("Header loại khung vượt quá độ dài cho phép.")
            chunk = self._fill(wait_indefinitely=False)
            if not chunk:
                raise IncompleteReadError("Kết nối đóng giữa chừng khi đang đọc header khung.")
            self._buf.extend(chunk)

    def read_until(self, delimiter: bytes = b"|", max_len: int = MAX_HEADER_FIELD_BYTES) -> bytes:
        """Đọc từ luồng cho đến khi gặp ký tự phân tách (không bao gồm delimiter)."""
        while True:
            idx = self._buf.find(delimiter)
            if idx != -1:
                result = bytes(self._buf[:idx])
                del self._buf[: idx + len(delimiter)]
                return result
            if len(self._buf) > max_len:
                raise ProtocolError("Trường header vượt quá kích thước cho phép.")
            chunk = self._fill(wait_indefinitely=False)
            if not chunk:
                raise IncompleteReadError("Kết nối đóng giữa chừng khi đang đọc trường header.")
            self._buf.extend(chunk)

    def read_exact(self, num_bytes: int) -> bytes:
        """Đọc chính xác num_bytes byte (lặp recv() cho đến khi đủ)."""
        if num_bytes < 0:
            raise ProtocolError("Số byte cần đọc không thể âm.")
        if num_bytes == 0:
            return b""

        chunks: list[bytes] = []
        remaining = num_bytes

        if self._buf:
            take = min(len(self._buf), remaining)
            chunks.append(bytes(self._buf[:take]))
            del self._buf[:take]
            remaining -= take

        while remaining > 0:
            chunk = self._fill(min(FILE_CHUNK_SIZE, remaining), wait_indefinitely=False)
            if not chunk:
                raise IncompleteReadError(
                    f"Kết nối bị ngắt trước khi nhận đủ dữ liệu (còn thiếu {remaining} byte)."
                )
            chunks.append(chunk)
            remaining -= len(chunk)

        return b"".join(chunks)

    def stream_exact(
        self,
        num_bytes: int,
        on_chunk: Callable[[bytes], None],
        chunk_size: int = FILE_CHUNK_SIZE,
    ) -> int:
        """Đọc và chuyển tiếp chính xác num_bytes byte theo từng khối mà không nạp hết vào RAM."""
        if num_bytes < 0:
            raise ProtocolError("Kích thước luồng dữ liệu không hợp lệ.")
        if num_bytes == 0:
            return 0

        received = 0
        remaining = num_bytes

        if self._buf:
            take = min(len(self._buf), remaining)
            data = bytes(self._buf[:take])
            del self._buf[:take]
            on_chunk(data)
            received += take
            remaining -= take

        while remaining > 0:
            chunk = self._fill(min(chunk_size, remaining), wait_indefinitely=False)
            if not chunk:
                raise IncompleteReadError(
                    f"Truyền dữ liệu bị gián đoạn (đã nhận {received}/{num_bytes} byte)."
                )
            on_chunk(chunk)
            received += len(chunk)
            remaining -= len(chunk)

        return received
