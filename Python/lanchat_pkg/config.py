"""Các hằng số cấu hình mặc định cho ứng dụng LAN Chat & File Sharing."""

from __future__ import annotations

DEFAULT_TCP_PORT: int = 5000
DEFAULT_UDP_PORT: int = 9999
DEFAULT_DOWNLOADS_DIR: str = "downloads"

# Thời gian phát quảng bá hiện diện và timeout loại bỏ máy ngang hàng (giây)
PRESENCE_BROADCAST_INTERVAL: float = 3.0
PEER_TIMEOUT_SECONDS: float = 10.0
PEER_CLEANUP_INTERVAL: float = 1.0

# Kích thước bộ đệm và giới hạn an toàn cho đóng khung TCP
TCP_RECV_BUFFER_SIZE: int = 4096
FILE_CHUNK_SIZE: int = 65536  # 64 KB
MAX_HEADER_FIELD_BYTES: int = 4096
MAX_MESSAGE_BYTES: int = 1024 * 1024  # 1 MB cho mỗi tin nhắn văn bản
MAX_FILE_BYTES: int = 10 * 1024 * 1024 * 1024  # 10 GB

# Timeout kết nối và socket
TCP_CONNECT_TIMEOUT: float = 5.0
FILE_TRANSFER_TIMEOUT: float = 30.0
SOCKET_POLL_TIMEOUT: float = 1.0

VALID_STATUSES: tuple[str, ...] = ("online", "away")
