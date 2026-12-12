# HƯỚNG DẪN ĐỌC CODE & ÔN VẤN ĐÁP NHANH (CẤU TRÚC 4 TỆP)
*(Dành cho bản có comment chi tiết trong `D:\Python\bản có comment\`)*

> **Lưu ý:** Toàn bộ mã nguồn trong thư mục này **chạy được hoàn toàn bình thường** giống bản chính — chỉ có đúng 4 tệp `.py` chia gọn cho 3 thành viên.

---

## 1. Chia 4 tệp cho 3 thành viên (đọc cực nhanh, ~30 phút hiểu trọn hệ thống)

1. **Thành viên 1 — Mảng UDP (`udp.py`, ~210 dòng):** Đọc kèm [THANH_VIEN_1_UDP.md](file:///d:/Python/bản%20có%20comment/THANH_VIEN_1_UDP.md).
2. **Thành viên 2 — Mảng TCP (`tcp.py`, ~496 dòng):** Đọc kèm [THANH_VIEN_2_TCP.md](file:///d:/Python/bản%20có%20comment/THANH_VIEN_2_TCP.md).
3. **Thành viên 3 — Mảng Console (`console.py` + `lanchat.py`, ~407 dòng):** Đọc kèm [THANH_VIEN_3_CONSOLE.md](file:///d:/Python/bản%20có%20comment/THANH_VIEN_3_CONSOLE.md).

---

## 2. Bảng tra cứu nhanh khi giảng viên hỏi vấn đáp

| Câu hỏi giảng viên hay hỏi | Mở ngay tệp & hàm này | Ý trả lời ngắn gọn (2 câu) |
|---|---|---|
| **Tại sao dùng cả UDP và TCP?** | `udp.py` & `tcp.py` | UDP hỗ trợ **broadcast 1-tới-nhiều** để tìm máy mới trong LAN khi chưa biết IP (mất 1 gói 3s sau gửi lại). TCP **hướng kết nối, tin cậy, đúng thứ tự** nên dùng cho tin nhắn chat và truyền tệp nhị phân. |
| **Chỗ nào xử lý `partial recv` (đóng khung TCP)?** | `tcp.py` → `StreamReader` (`L73`: `read_field`, `read_exact`, `stream_exact`) | TCP là luồng byte không ranh giới; ta gửi kèm độ dài byte UTF-8 (`MSG\|<len>\|...`) và lặp `while rem > 0: recv(...)` kèm bộ đệm `self.buf` để giữ byte dư cho khung kế tiếp. |
| **Tại sao `len(text.encode('utf-8'))` thay vì `len(text)`?** | `tcp.py` → `send_msg()` (`L423`) | Tiếng Việt có dấu chiếm 2–3 byte/ký tự trong UTF-8; socket đếm theo byte nên phải lấy độ dài sau khi `.encode('utf-8')`. |
| **Cờ `SO_REUSEADDR` và `SO_BROADCAST` để làm gì?** | `udp.py` → `start()` (`L129`) & `_make_send_socks()` (`L96`) | `SO_BROADCAST` cho phép gửi tới `255.255.255.255`; `SO_REUSEADDR` cho phép nhiều phiên bản trên cùng 1 máy cùng `bind` cổng UDP `9999` và cùng nhận gói broadcast. |
| **Chỗ nào xử lý timeout 10 giây xóa người ngoại tuyến?** | `udp.py` → `_listener()` (`L184`) | Mỗi lần nhận `HELLO` cập nhật `last_seen = time.monotonic()`; cứ mỗi 1s luồng listener quét và xóa mọi peer có `now - p["last_seen"] > 10.0`. |
| **Tại sao gửi tệp lớn mà vẫn chat được bình thường?** | `tcp.py` → `send_file()` (`L499`) & `_file_worker()` (`L518`) | Mỗi lần `/send` tạo 1 luồng `File sender` riêng mở **kết nối TCP riêng biệt** (gửi từng khối `64 KB`), không dùng chung socket chat nên không gây nghẽn (head-of-line blocking). |
| **Truyền tệp bị rớt mạng giữa chừng thì sao?** | `tcp.py` → `_recv_file()` (`L350`) | Dữ liệu ghi vào tệp tạm `.part`; khi `stream_exact()` ném `EOFError`/`TimeoutError`, khối `except` xóa ngay tệp `.part` bằng `os.remove()` rồi báo lỗi; chỉ `os.replace()` sang tên thật khi đủ 100% byte. |
| **Chống tấn công Path Traversal ở đâu?** | `tcp.py` → `safe_filename()` (`L47`) | Tách tên cơ sở theo cả `/` và `\` để loại bỏ `../../` hoặc ổ đĩa, thay ký tự cấm thành `_`, đảm bảo tệp luôn nằm trong `downloads/`. |
| **Làm sao nhiều luồng không xung đột dữ liệu (Race Condition)?** | `console.py` → `SharedState` (`L67`: `self.lock`, `self.print_lock`, `send_lock`) | Mọi dữ liệu chung (`peers`, `unread`, `chat_socks`, `my_groups`) đều khóa bằng `RLock`; mỗi socket có `send_lock` riêng tránh ghi xen byte; xuất màn hình bảo vệ bằng `print_lock`. |
| **Đang gõ dở mà có tin đến sao không bị vỡ dòng?** | `console.py` → `LanChatCLI.run()` (`L355`) | Dùng `prompt_toolkit.PromptSession` trong `with patch_stdout():`; thư viện tự xóa tạm dòng đang gõ, in tin đến lên trên rồi vẽ lại nguyên vẹn dấu nhắc `> ` và chữ đang gõ dở. |
| **Chat nhóm P2P không có server trung gian chạy thế nào?** | `udp.py` (`L36`) + `tcp.py` → `send_group_msg()` (`L449`) | Danh sách nhóm đính ở trường thứ 5 gói UDP `HELLO`; khi nhắn nhóm, máy gửi fan-out khung `GMSG\|<nhóm>\|<len>\|<utf-8>` qua TCP tới từng thành viên trực tuyến. |
