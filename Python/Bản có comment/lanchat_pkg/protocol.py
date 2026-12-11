"""[BƯỚC ĐỌC 2/7] Giao thức tầng ứng dụng: UDP hiện diện & TCP đóng khung (Framing).

================================================================================
TỔNG QUAN FILE NÀY (Chấm 10% tiêu chí "Thiết kế giao thức và đóng khung"):
1. Giao thức UDP (Datagram - có sẵn ranh giới từng gói tin):
   - HELLO|<name>|<tcp_port>|<status>               (khi chưa vào nhóm nào)
   - HELLO|<name>|<tcp_port>|<status>|<g1,g2,...>   (mở rộng chat nhóm, tương thích ngược)
   - GOODBYE|<name>|<tcp_port>                      (báo thoát ngay khi /quit)

2. Giao thức TCP (Byte Stream - KHÔNG có ranh giới gói tin -> BẮT BUỘC đóng khung):
   - IDENT|<name>|<tcp_port>|                       (xưng danh ngay khi vừa mở kết nối TCP)
   - MSG|<byte_length>|<utf-8 text>                 (tin nhắn 1-1)
   - GMSG|<group_name>|<byte_length>|<utf-8 text>   (tin nhắn nhóm)
   - FILE|<filename>|<size_in_bytes>|<raw bytes>    (truyền tệp nhị phân/văn bản)
   - FILE_ACK|<status>|                             (bên nhận xác nhận đã lưu xong tệp)
   - BYE|                                           (đóng phiên trò chuyện lịch sự)

[CÂU HỎI VẤN ĐÁP HAY GẶP TRONG FILE NÀY]:
1. "TCP đã đảm bảo không mất dữ liệu, tại sao vẫn phải đóng khung (framing)?"
   -> Vì TCP là luồng byte (byte stream), không giữ ranh giới lệnh send().
      1 tin gửi đi có thể bị cắt làm nhiều lần recv() (partial read), hoặc 2 tin
      gửi sát nhau có thể dính vào 1 lần recv() (coalescing). Phải gửi kèm độ dài
      `<byte_length>` và lặp recv() cho tới khi đủ chính xác số byte đó.
2. "Tại sao dùng len(text.encode('utf-8')) chứ không dùng len(text)?"
   -> Vì 1 ký tự tiếng Việt có dấu (như 'ệ', 'ư') chiếm 2-3 byte trong UTF-8.
      Socket TCP đếm theo BYTE, không đếm theo ký tự!
3. "Chỗ nào trong code xử lý partial recv?"
   -> Mở ngay lớp `BufferedSocketReader` bên dưới: các hàm `read_until()`,
      `read_exact()` và `stream_exact()`.
4. "Chỗ nào chống lỗ hổng Path Traversal khi nhận tệp?"
   -> Mở ngay hàm `sanitize_filename()` bên dưới.
================================================================================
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

# Biểu thức chính quy khớp mọi ký tự CẤM xuất hiện trong tên tệp Windows và ký tự điều khiển
_ILLEGAL_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class ProtocolError(Exception):
    """Ngoại lệ riêng khi dữ liệu nhận được sai cú pháp giao thức (header rác, số âm...)."""


class IncompleteReadError(ProtocolError, EOFError):
    """Ngoại lệ khi kết nối bị đứt giữa chừng trước khi nhận đủ số byte khai báo.

    [VẤN ĐÁP]: Khi truyền tệp bị rớt mạng giữa chừng, `stream_exact()` ném lỗi này
    để `transport.py` bắt được và XÓA NGAY tệp `.part` nhận dở (mục 5.3).
    """


@dataclass(frozen=True)  # frozen=True: gói tin sau khi giải mã không bị sửa đổi nhầm
class UdpPresencePacket:
    """Cấu trúc dữ liệu đại diện cho 1 gói tin UDP hiện diện đã giải mã hợp lệ."""

    kind: str                   # "HELLO" hoặc "GOODBYE"
    name: str                   # Tên hiển thị người dùng
    tcp_port: int               # Cổng TCP mà người dùng đó đang lắng nghe
    status: str = "online"      # "online" hoặc "away"
    groups: tuple[str, ...] = ()  # Danh sách nhóm chat người đó đang tham gia


def sanitize_header_field(value: str) -> str:
    """Làm sạch trường văn bản đặt trong header (tên người dùng, trạng thái...).

    [TẠI SAO?]: Vì giao thức dùng ký tự '|' làm dấu phân tách các trường header.
    Nếu người dùng đặt tên "Quan|Admin" mà không thay '|' thành '_', bên nhận sẽ
    tách sai số cột của header!
    """
    cleaned = value.replace("\r", " ").replace("\n", " ").replace("|", "_").strip()
    return cleaned or "Unknown"


def sanitize_group_name(raw_name: str) -> str:
    """Chuẩn hóa tên nhóm chat để mọi máy hiểu thống nhất một tên duy nhất.

    Ví dụ: "#Nhom 1", "NHOM_1", "nhom 1" đều chuẩn hóa thành "nhom_1".
    Loại bỏ dấu ',' và '|' vì UDP dùng ',' nối danh sách nhóm và '|' tách trường.
    """
    cleaned = raw_name.strip().lstrip("#")
    cleaned = re.sub(r"[\s|,\\/\r\n]+", "_", cleaned).strip("_").lower()
    return cleaned[:48]


def sanitize_filename(raw_filename: str) -> str:
    """Chuẩn hóa tên tệp nhận được, chống tấn công Path Traversal.

    [TẠI SAO? - CÂU HỎI BẢO MẬT HAY GẶP]:
    Giả sử máy gửi độc hại gửi khung `FILE|../../Windows/evil.exe|100|...`.
    Nếu nối thẳng `os.path.join("downloads", raw_filename)` thì tệp sẽ bị ghi
    ra NGOÀI thư mục `downloads/`!
    Hàm này cắt theo cả '/' lẫn '\\' lấy đúng phần tên tệp cuối cùng (`evil.exe`),
    thay ký tự cấm thành '_', và chặn các tên đặc biệt như "", ".", "..".
    """
    parts = [p for p in re.split(r"[\\/]+", raw_filename) if p]
    base = parts[-1] if parts else ""
    base = _ILLEGAL_FILENAME_CHARS.sub("_", base).strip(" .")
    if base in ("", ".", ".."):
        return "received_file"
    # Giới hạn độ dài tên tệp tránh lỗi MAX_PATH trên Windows
    if len(base) > 180:
        stem, ext = os.path.splitext(base)
        base = stem[: 180 - len(ext)] + ext
    return base


def format_size(num_bytes: int) -> str:
    """Đổi số byte thành chuỗi dễ đọc cho người dùng (ví dụ: 2516582 -> '2.4 MB')."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    value = float(num_bytes)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}"
    return f"{num_bytes} B"


def render_progress_bar(done: int, total: int, width: int = 20) -> str:
    """Vẽ thanh tiến độ dạng văn bản kèm phần trăm: `[##########----------]  50%`.

    [LƯU Ý]: Phải xử lý riêng trường hợp `total <= 0` (tệp rỗng 0 byte) để
    tránh lỗi chia cho 0 (`ZeroDivisionError`).
    """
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
# PHẦN 1: MÃ HÓA & GIẢI MÃ GÓI TIN UDP (PHÁT HIỆN MÁY NGANG HÀNG)
# ---------------------------------------------------------------------------

def encode_hello(
    name: str,
    tcp_port: int,
    status: str,
    groups: Iterable[str] = (),
) -> bytes:
    """Đóng gói bản tin UDP hiện diện: `HELLO|<name>|<tcp_port>|<status>[|<g1,g2>]`.

    [THIẾT KẾ TƯƠNG THÍCH NGƯỢC]:
    - Nếu người dùng chưa vào nhóm nào -> gửi đúng 4 trường `HELLO|Quan|5000|online`
      khớp 100% với ví dụ mục 5.2 của đề bài.
    - Nếu đã vào nhóm -> nối thêm trường thứ 5 ngăn cách bởi dấu phẩy (vd `|nhom1,nhom2`).
    """
    safe_name = sanitize_header_field(name)
    safe_status = status if status in VALID_STATUSES else "online"
    clean_groups = sorted({g for g in (sanitize_group_name(x) for x in groups) if g})
    if clean_groups:
        groups_csv = ",".join(clean_groups)
        return f"HELLO|{safe_name}|{tcp_port}|{safe_status}|{groups_csv}".encode("utf-8")
    return f"HELLO|{safe_name}|{tcp_port}|{safe_status}".encode("utf-8")


def encode_goodbye(name: str, tcp_port: int) -> bytes:
    """Đóng gói bản tin báo rời mạng chủ động: `GOODBYE|<name>|<tcp_port>`.

    [TẠI SAO THÊM GOODBYE?]: Khi người dùng gõ `/quit`, gửi gói này giúp máy khác
    xóa tên mình khỏi `/list` NGAY LẬP TỨC thay vì phải đợi hết 10 giây timeout.
    (Nếu máy bị sập nguồn/tắt ngang không gửi được GOODBYE thì cơ chế timeout 10s vẫn lo!)
    """
    safe_name = sanitize_header_field(name)
    return f"GOODBYE|{safe_name}|{tcp_port}".encode("utf-8")


def decode_udp_packet(data: bytes) -> UdpPresencePacket | None:
    """Giải mã datagram UDP nhận được. Trả về `None` nếu gói tin bị hỏng/không hợp lệ.

    [XỬ LÝ LỖI]: Mạng LAN có thể có thiết bị khác gửi gói UDP rác vào cổng 9999.
    Trả về `None` thay vì ném Exception giúp luồng `udp-listener` không bao giờ bị crash.
    """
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

        # Trường thứ 5 (tùy chọn): danh sách nhóm chat cách nhau bằng dấu phẩy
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
# PHẦN 2: MÃ HÓA KHUNG DỮ LIỆU TCP (FRAMING)
# ---------------------------------------------------------------------------

def encode_ident(name: str, tcp_port: int) -> bytes:
    """Tạo khung định danh phiên TCP: `IDENT|<name>|<tcp_port>|`.

    [TẠI SAO CẦN IDENT?]: Khi máy A mở kết nối TCP tới máy B, cổng nguồn TCP của A
    là một cổng ngẫu nhiên do HĐH cấp (vd 54321), KHÔNG phải cổng lắng nghe 5000.
    Nếu chạy 2 phiên bản trên cùng 1 máy (cùng IP 127.0.0.1), bên nhận không thể
    nhìn IP để đoán ai kết nối tới. Gửi `IDENT` ở đầu phiên giải quyết triệt để điều này!
    """
    safe_name = sanitize_header_field(name)
    return f"IDENT|{safe_name}|{tcp_port}|".encode("utf-8")


def encode_msg(text: str) -> bytes:
    """Tạo khung tin nhắn 1-1: `MSG|<số_byte_utf8>|<nội_dung_utf8>`.

    [LƯU Ý VẤN ĐÁP]:
    - Phải encode sang bytes TRƯỚC (`payload = text.encode("utf-8")`) rồi mới lấy `len(payload)`.
    - Nội dung `payload` có thể chứa bất kỳ ký tự nào kể cả dấu '|' hay xuống dòng '\\n'
      mà KHÔNG làm hỏng khung, vì bên nhận đọc chính xác `len(payload)` byte chứ không split('|')!
    """
    payload = text.encode("utf-8")
    if len(payload) > MAX_MESSAGE_BYTES:
        raise ProtocolError(f"Tin nhắn vượt quá giới hạn {format_size(MAX_MESSAGE_BYTES)}.")
    header = f"MSG|{len(payload)}|".encode("utf-8")
    return header + payload


def encode_group_msg(group_name: str, text: str) -> bytes:
    """Tạo khung tin nhắn nhóm: `GMSG|<tên_nhóm>|<số_byte_utf8>|<nội_dung_utf8>`."""
    safe_group = sanitize_group_name(group_name)
    if not safe_group:
        raise ProtocolError("Tên nhóm không hợp lệ.")
    payload = text.encode("utf-8")
    if len(payload) > MAX_MESSAGE_BYTES:
        raise ProtocolError(f"Tin nhắn nhóm vượt quá giới hạn {format_size(MAX_MESSAGE_BYTES)}.")
    header = f"GMSG|{safe_group}|{len(payload)}|".encode("utf-8")
    return header + payload


def encode_file_header(filename: str, size_in_bytes: int) -> bytes:
    """Tạo phần header truyền tệp: `FILE|<filename>|<size_in_bytes>|`.

    Phần dữ liệu thô (`<raw file bytes>`) sẽ được `transport.py` đọc từng khối 64 KB
    từ đĩa và gọi `sendall()` nối tiếp ngay sau header này.
    """
    if size_in_bytes < 0 or size_in_bytes > MAX_FILE_BYTES:
        raise ProtocolError("Kích thước tệp không hợp lệ.")
    safe_name = sanitize_filename(filename)
    safe_name = sanitize_header_field(safe_name)
    return f"FILE|{safe_name}|{size_in_bytes}|".encode("utf-8")


def encode_file_ack(status: str = "OK") -> bytes:
    """Tạo khung xác nhận đã nhận và lưu tệp xong: `FILE_ACK|OK|`."""
    safe_status = sanitize_header_field(status)
    return f"FILE_ACK|{safe_status}|".encode("utf-8")


def encode_bye() -> bytes:
    """Tạo khung thông báo đóng cuộc trò chuyện sạch: `BYE|`."""
    return b"BYE|"


# ---------------------------------------------------------------------------
# PHẦN 3: BỘ ĐỌC LUỒNG TCP CÓ ĐỆM (TRÁI TIM CỦA PHẦN ĐÓNG KHUNG - 10% ĐIỂM)
# ---------------------------------------------------------------------------

class BufferedSocketReader:
    """Đọc chính xác từng khung dữ liệu từ luồng byte TCP.

    [GIẢI THÍCH CƠ CHẾ HOẠT ĐỘNG]:
    Giả sử mạng gộp 2 tin vào 1 lần `sock.recv(4096)`:
        b"MSG|5|HelloMSG|3|Bye"
    1. Lần đọc 1: `read_frame_type()` đọc được `"MSG"` -> `_buf` còn `b"5|HelloMSG|3|Bye"`.
    2. `read_until(b"|")` đọc được `b"5"` -> `_buf` còn `b"HelloMSG|3|Bye"`.
    3. `read_exact(5)` cắt đúng 5 byte `b"Hello"` từ `_buf` -> `_buf` VẪN GIỮ `b"MSG|3|Bye"`!
    4. Vòng lặp kế tiếp đọc tiếp `b"MSG|3|Bye"` từ `_buf` mà KHÔNG BỊ MẤT BYTE NÀO!

    Ngược lại, nếu mạng cắt nhỏ mỗi lần `sock.recv()` chỉ trả về 1-2 byte:
    - Các vòng lặp `while` trong `read_until()` / `read_exact()` / `stream_exact()`
      sẽ tiếp tục gọi `_fill()` cho đến khi gom đủ dấu `|` hoặc đủ đúng `num_bytes`!
    """

    def __init__(
        self,
        sock: socket.socket,
        stop_event: threading.Event | None = None,
        stall_timeout: float = FILE_TRANSFER_TIMEOUT,
    ) -> None:
        self._sock = sock
        self._stop_event = stop_event        # Cờ báo toàn chương trình đang thoát (/quit)
        self._stall_timeout = stall_timeout  # Thời gian tối đa chờ khi đang đọc DỞ một khung
        self._buf = bytearray()              # Bộ đệm nội bộ giữ các byte đọc dư cho khung sau

    def _should_stop(self) -> bool:
        return self._stop_event is not None and self._stop_event.is_set()

    def _fill(self, max_bytes: int = TCP_RECV_BUFFER_SIZE, wait_indefinitely: bool = False) -> bytes:
        """Nhận thêm dữ liệu từ socket.

        [PHÂN BIỆT 2 CHẾ ĐỘ CHỜ]:
        - `wait_indefinitely=True` (đang rảnh, chờ tin nhắn tiếp theo):
          Mỗi khi `socket.timeout` (1 giây) xảy ra -> chỉ kiểm tra `_stop_event`.
          Nếu người dùng chưa `/quit` thì tiếp tục chờ vô hạn (hai người có thể im lặng
          10 phút rồi mới nhắn tiếp mà không bị ngắt kết nối!).
        - `wait_indefinitely=False` (đang đọc DỞ một khung MSG hoặc FILE):
          Nếu quá `stall_timeout` (30 giây) không có byte nào tới nữa -> ném `TimeoutError`
          để giải phóng luồng và xóa tệp nhận dở.
        """
        last_activity = time.monotonic()
        while True:
            if self._should_stop():
                return b""
            try:
                chunk = self._sock.recv(max_bytes)
                return chunk  # Chú ý: chunk == b"" nghĩa là đầu kia đã đóng kết nối (EOF)
            except socket.timeout:
                if self._should_stop():
                    return b""
                if wait_indefinitely:
                    continue
                if time.monotonic() - last_activity >= self._stall_timeout:
                    raise TimeoutError("Hết thời gian chờ dữ liệu từ máy ngang hàng.")
                continue

    def read_frame_type(self) -> str | None:
        """Đọc tên loại khung tiếp theo (ví dụ 'IDENT', 'MSG', 'GMSG', 'FILE', 'BYE').

        Trả về `None` nếu đầu kia đóng kết nối sạch (EOF) lúc đang ở giữa 2 khung,
        hoặc chương trình đang thoát.
        """
        # Bỏ qua ký tự xuống dòng \r, \n lẻ giữa hai khung để hỗ trợ test thủ công bằng netcat (nc)
        while True:
            while self._buf and self._buf[0] in (10, 13):  # ASCII 10='\n', 13='\r'
                del self._buf[0]
            if self._buf:
                break
            chunk = self._fill(wait_indefinitely=True)
            if not chunk:
                return None  # Kết nối đóng sạch khi không có khung dở dang
            self._buf.extend(chunk)

        # Đã có byte đầu tiên của khung mới -> đọc tiếp cho tới dấu '|'
        while True:
            idx = self._buf.find(b"|")
            if idx != -1:
                raw = bytes(self._buf[:idx])
                del self._buf[: idx + 1]  # Xóa cả tên khung và dấu '|' khỏi bộ đệm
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
        """Đọc một trường header cho đến khi gặp ký tự phân tách `|`."""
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
        """[TRỌNG TÂM VẤN ĐÁP] Đọc CHÍNH XÁC `num_bytes` byte (dùng cho payload tin nhắn MSG/GMSG).

        Lặp `recv()` cho đến khi biến `remaining` giảm về 0.
        Nếu đầu kia đột ngột ngắt kết nối (`chunk == b""`) khi `remaining > 0`,
        lập tức ném `IncompleteReadError`.
        """
        if num_bytes < 0:
            raise ProtocolError("Số byte cần đọc không thể âm.")
        if num_bytes == 0:
            return b""

        chunks: list[bytes] = []
        remaining = num_bytes

        # Bước 1: Dùng trước các byte đã lỡ đọc dư trong `_buf`
        if self._buf:
            take = min(len(self._buf), remaining)
            chunks.append(bytes(self._buf[:take]))
            del self._buf[:take]
            remaining -= take

        # Bước 2: Nếu vẫn thiếu thì lặp gọi socket recv() tới khi đủ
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
        """[TRỌNG TÂM VẤN ĐÁP] Đọc chính xác `num_bytes` byte theo từng khối 64 KB (dùng cho FILE).

        Khác với `read_exact()` gom hết vào RAM rồi mới trả về, hàm này mỗi lần
        nhận được 1 khối dữ liệu sẽ gọi ngay callback `on_chunk(chunk)` để ghi thẳng
        xuống đĩa và cập nhật phần trăm tiến độ -> tốn cực ít RAM kể cả với tệp hàng GB!
        """
        if num_bytes < 0:
            raise ProtocolError("Kích thước luồng dữ liệu không hợp lệ.")
        if num_bytes == 0:
            return 0

        received = 0
        remaining = num_bytes

        # Bước 1: Xả phần dữ liệu đầu của tệp nếu đã nằm sẵn trong `_buf` (do lần đọc header đọc dư)
        if self._buf:
            take = min(len(self._buf), remaining)
            data = bytes(self._buf[:take])
            del self._buf[:take]
            on_chunk(data)
            received += take
            remaining -= take

        # Bước 2: Lặp đọc từng khối tối đa 64 KB (hoặc đúng phần `remaining` còn lại)
        # Chú ý `min(chunk_size, remaining)`: tuyệt đối KHÔNG đọc lố sang khung kế tiếp!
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
