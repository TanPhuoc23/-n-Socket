"""[BƯỚC ĐỌC 1/7] Các hằng số cấu hình mặc định của ứng dụng LAN Chat & File Sharing.

================================================================================
TỔNG QUAN FILE NÀY (Ánh xạ với đề bài):
- Gom toàn bộ các "con số ma thuật" (cổng mạng, chu kỳ broadcast, timeout, kích
  thước bộ đệm) vào một nơi duy nhất để dễ đọc, dễ sửa và dễ giải thích khi demo.

[CÂU HỎI VẤN ĐÁP HAY GẶP]:
1. Tại sao chọn chu kỳ broadcast 3 giây và timeout 10 giây?
   -> 10s > 3 * 3s = 9s: cho phép mạng LAN rớt tối đa 2-3 gói UDP liên tiếp mà
      chưa vội báo người dùng ngoại tuyến nhầm, nhưng vẫn phát hiện tắt máy nhanh.
2. Tại sao gửi/nhận tệp theo khối 64 KB thay vì đọc toàn bộ tệp vào RAM?
   -> Gửi tệp 500 MB hoặc 2 GB vẫn chỉ tốn đúng ~64 KB RAM, đồng thời cập nhật
      được thanh tiến độ phần trăm mượt mà theo từng khối.
================================================================================
"""

from __future__ import annotations  # Cho phép viết type hint kiểu mới (vd: str | None) sạch sẽ

# Cổng mặc định theo ví dụ mục 4.2 và 3.1 của đề bài
DEFAULT_TCP_PORT: int = 5000        # Cổng TCP lắng nghe kết nối trò chuyện & nhận tệp
DEFAULT_UDP_PORT: int = 9999        # Cổng UDP cố định để mọi máy cùng gửi/nhận quảng bá hiện diện
DEFAULT_DOWNLOADS_DIR: str = "downloads"  # Thư mục mặc định lưu tệp nhận được (mục 3.4)

# Thời gian phát quảng bá hiện diện và timeout loại bỏ máy ngang hàng (giây) - mục 3.1
PRESENCE_BROADCAST_INTERVAL: float = 3.0  # Cứ 3 giây phát 1 gói UDP HELLO
PEER_TIMEOUT_SECONDS: float = 10.0        # Quá 10 giây không nhận được HELLO -> xóa khỏi danh sách online
PEER_CLEANUP_INTERVAL: float = 1.0        # Luồng UDP listener cứ mỗi 1 giây quét kiểm tra peer hết hạn

# Kích thước bộ đệm và giới hạn an toàn cho đóng khung TCP (mục 5.2)
TCP_RECV_BUFFER_SIZE: int = 4096          # Đọc mỗi lần tối đa 4 KB khi phân tích header khung
FILE_CHUNK_SIZE: int = 65536              # 64 KB mỗi lần đọc/ghi ổ đĩa và gửi/nhận tệp qua TCP
MAX_HEADER_FIELD_BYTES: int = 4096        # Giới hạn độ dài trường header tránh tràn RAM nếu gặp gói lỗi/tấn công
MAX_MESSAGE_BYTES: int = 1024 * 1024      # Tối đa 1 MB cho 1 tin nhắn văn bản
MAX_FILE_BYTES: int = 10 * 1024 * 1024 * 1024  # Giới hạn an toàn 10 GB cho 1 tệp

# Timeout cho socket (giây)
# [TẠI SAO CẦN TIMEOUT?] Nếu để socket blocking vô hạn, khi người dùng gõ /quit
# thì luồng nền đang đứng ở accept()/recv() sẽ bị kẹt, chương trình không thoát được.
TCP_CONNECT_TIMEOUT: float = 5.0          # Tối đa 5 giây để bắt tay TCP 3 bước khi /chat hoặc /send
FILE_TRANSFER_TIMEOUT: float = 30.0       # Quá 30 giây không nhận được thêm byte nào khi truyền tệp -> báo lỗi
SOCKET_POLL_TIMEOUT: float = 1.0          # Cứ 1 giây thức dậy 1 lần để kiểm tra cờ dừng `_stop_event`

# Chỉ chấp nhận đúng 2 trạng thái theo mục 3.2 của đề bài
VALID_STATUSES: tuple[str, ...] = ("online", "away")
