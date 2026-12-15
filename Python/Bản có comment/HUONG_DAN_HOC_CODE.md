# HƯỚNG DẪN ĐỌC CODE & ÔN VẤN ĐÁP NHANH (CẤU TRÚC 4 TỆP)
*(Dành cho bản có comment chi tiết trong `D:\Python\Bản có comment\code có comment\`)*

> **Lưu ý:** Toàn bộ mã nguồn trong thư mục `code có comment\` **chạy được hoàn toàn bình thường** giống bản chính trong `code\` — chạy thử từ `D:\Python` bằng lệnh `py "Bản có comment/code có comment/lanchat.py" --name Quan`.

---

## 1. Chia 4 tệp cho 3 thành viên (đọc cực nhanh, ~30 phút hiểu trọn hệ thống)

1. **Thành viên 1 — Mảng UDP (`code có comment/udp.py`, 249 dòng — bản chính 210 dòng):** Đọc kèm [THANH_VIEN_1_UDP.md](file:///d:/Python/Bản%20có%20comment/THANH_VIEN_1_UDP.md).
2. **Thành viên 2 — Mảng TCP (`code có comment/tcp.py`, 591 dòng — bản chính 540 dòng):** Đọc kèm [THANH_VIEN_2_TCP.md](file:///d:/Python/Bản%20có%20comment/THANH_VIEN_2_TCP.md).
3. **Thành viên 3 — Mảng Console (`code có comment/console.py` + `lanchat.py`, 402 + 53 dòng — bản chính 364 + 48 dòng):** Đọc kèm [THANH_VIEN_3_CONSOLE.md](file:///d:/Python/Bản%20có%20comment/THANH_VIEN_3_CONSOLE.md).

---

## 2. Bảng tra cứu nhanh khi giảng viên hỏi vấn đáp

| Câu hỏi giảng viên hay hỏi | Mở ngay tệp & hàm này (`code có comment\`) | Ý trả lời ngắn gọn (2 câu) |
|---|---|---|
| **Tại sao dùng cả UDP và TCP?** | `udp.py` & `tcp.py` | UDP hỗ trợ **broadcast 1-tới-nhiều** để tìm máy mới trong LAN khi chưa biết IP (mất 1 gói 3s sau gửi lại). TCP **hướng kết nối, tin cậy, đúng thứ tự** nên dùng cho tin nhắn chat và truyền tệp nhị phân. |
| **Chỗ nào xử lý `partial recv` (đóng khung TCP)?** | `tcp.py` → `StreamReader` (`L95`: `read_field`, `read_exact`, `stream_exact`) | TCP là luồng byte không ranh giới; ta gửi kèm độ dài byte UTF-8 (`MSG\|<len>\|...`) và lặp `while rem > 0: recv(...)` kèm bộ đệm `self.buf` để giữ byte dư cho khung kế tiếp. |
| **Tại sao `len(text.encode('utf-8'))` thay vì `len(text)`?** | `tcp.py` → `send_msg()` (`L471`, dòng `L483`) | Tiếng Việt có dấu chiếm 2–3 byte/ký tự trong UTF-8; socket đếm theo byte nên phải lấy độ dài sau khi `.encode('utf-8')`. |
| **Cờ `SO_REUSEADDR`, `SO_BROADCAST` và `SO_EXCLUSIVEADDRUSE` để làm gì?** | `udp.py` (`L129`) & `tcp.py` (`L207`) | Ở UDP: `SO_BROADCAST` cho gửi `255.255.255.255`, `SO_REUSEADDR` cho nhiều phiên bản cùng nhận trên cổng `9999`. Ở TCP Windows: `SO_EXCLUSIVEADDRUSE` ngăn 2 tiến trình chiếm trùng 1 cổng `5000` để cơ chế tự đổi cổng `5000→5001` hoạt động đúng! |
| **Chỗ nào xử lý timeout 10 giây xóa người ngoại tuyến?** | `udp.py` → `_listener()` (`L184`) | Mỗi lần nhận `HELLO` cập nhật `last_seen = time.monotonic()`; cứ mỗi 1s luồng listener quét và xóa mọi peer có `now - p["last_seen"] > 10.0`. |
| **Tại sao gửi tệp lớn mà vẫn chat được bình thường?** | `tcp.py` → `send_file()` (`L547`) & `_file_worker()` (`L566`) | Mỗi lần `/send` tạo 1 luồng `File sender` riêng mở **kết nối TCP riêng biệt** (gửi từng khối `64 KB`), không dùng chung socket chat nên không gây nghẽn (head-of-line blocking). |
| **Làm sao bên gửi biết chắc bên nhận đã lưu tệp xong, và nếu rớt mạng hoặc gõ `/quit` giữa chừng thì sao?** | `tcp.py` → `wait_file_ack()` (`L48`), `_recv_file()` (`L398`), `stop()` (`L224`) | Bên nhận ghi vào `.part`, xong mới `os.replace()` rồi gửi `FILE_ACK\|OK\|`; bên gửi gọi `wait_file_ack()` chờ đủ gói này mới báo hoàn tất. Nếu đứt mạng hoặc `/quit`, `stop()` đóng socket nhận tệp và `join()` luồng `_file_receivers` để xóa sạch `.part` (`L432`) trước khi thoát. |
| **Chống tấn công Path Traversal ở đâu?** | `tcp.py` → `safe_filename()` (`L69`) | Tách tên cơ sở theo cả `/` và `\` để loại bỏ `../../` hoặc ổ đĩa, thay ký tự cấm thành `_`, đảm bảo tệp luôn nằm trong `downloads/`. |
| **Làm sao nhiều luồng không xung đột dữ liệu (Race Condition)?** | `console.py` → `SharedState` (`L67`: `self.lock`, `self.print_lock`, `send_lock`) | Mọi dữ liệu chung (`peers`, `unread`, `chat_socks`, `my_groups`) đều khóa bằng `RLock`; mỗi socket có `send_lock` riêng tránh ghi xen byte; xuất màn hình bảo vệ bằng `print_lock`. |
| **Đang gõ dở mà có tin đến sao không bị vỡ dòng?** | `console.py` → `LanChatCLI.run()` (`L360`, dòng `L378`) | Dùng `prompt_toolkit.PromptSession` trong `with patch_stdout():`; thư viện tự xóa tạm dòng đang gõ, in tin đến lên trên rồi vẽ lại nguyên vẹn dấu nhắc `> ` và chữ đang gõ dở. |
| **Chat nhóm P2P không có server trung gian chạy thế nào?** | `udp.py` (`L36`) + `tcp.py` → `send_group_msg()` (`L497`) | Danh sách nhóm đính ở trường thứ 5 gói UDP `HELLO`; khi nhắn nhóm, máy gửi fan-out khung `GMSG\|<nhóm>\|<len>\|<utf-8>` qua TCP tới từng thành viên trực tuyến. |
