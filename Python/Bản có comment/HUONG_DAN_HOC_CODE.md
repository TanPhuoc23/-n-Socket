# HƯỚNG DẪN ĐỌC CODE & ÔN VẤN ĐÁP NHANH
*(Dành cho bản có comment chi tiết trong `D:\Python\bản có comment\`)*

> **Lưu ý:** Trong Python, chú thích dùng ký tự `#` (tương đương `//` trong C/C++/Java). Toàn bộ mã nguồn trong thư mục này **chạy được hoàn toàn bình thường** giống bản chính — bạn có thể chạy thử ngay bằng lệnh `py lanchat.py --name Quan` ngay tại thư mục này.

---

## 1. Thứ tự đọc 7 tệp để hiểu trọn hệ thống (từ dưới lên trên)

Hãy đọc lần lượt theo số thứ tự đã đánh dấu ở dòng đầu mỗi tệp:

1. **`lanchat_pkg/config.py`** *(2 phút)* — Nắm các hằng số: cổng TCP `5000`, cổng UDP `9999`, chu kỳ quảng bá `3s`, timeout `10s`, khối truyền tệp `64 KB`.
2. **`lanchat_pkg/protocol.py`** *(10 phút — RẤT QUAN TRỌNG)* — Hiểu định dạng gói UDP (`HELLO`/`GOODBYE`), khung TCP (`IDENT`/`MSG`/`GMSG`/`FILE`/`BYE`), hàm chống *path traversal* `sanitize_filename()`, và đặc biệt là lớp **`BufferedSocketReader`** (xử lý `partial recv` và gộp gói TCP).
3. **`lanchat_pkg/state.py`** *(8 phút)* — Hiểu cách gom toàn bộ dữ liệu dùng chung (`_peers`, `_unread_messages`, `_chat_sockets`, nhóm chat) vào 1 lớp bảo vệ bằng `threading.RLock`, và cách chuẩn hóa `peer_key` (`local:<port>` vs `<ip>:<port>`).
4. **`lanchat_pkg/discovery.py`** *(8 phút)* — Hiểu 2 luồng UDP (`udp-broadcaster` + `udp-listener`), các cờ `SO_BROADCAST` / `SO_REUSEADDR`, cách phát quảng bá trên nhiều card mạng Windows và cơ chế xóa peer quá hạn 10s.
5. **`lanchat_pkg/transport.py`** *(12 phút — TRỌNG TÂM)* — Hiểu 3 luồng TCP (`tcp-acceptor`, `tcp-recv` mỗi kết nối, `file-sender` mỗi lần gửi), cách tái sử dụng socket 2 chiều, cách ghi tệp `.part` rồi xóa khi đứt kết nối, và cách chat nhóm gửi fan-out qua TCP.
6. **`lanchat_pkg/cli.py`** *(5 phút)* — Hiểu luồng `Main`, cách xử lý các lệnh `/list`, `/chat`, `/group`, `/send`, `/leave`, `/status` và cơ chế `prompt_toolkit` + `patch_stdout()`.
7. **`lanchat.py`** *(2 phút)* — Hiểu điểm khởi chạy, phân tích tham số `--name`, `--port`, `--downloads-dir` và tự động dò cổng dự phòng.

---

## 2. Bảng tra cứu nhanh khi giảng viên hỏi vấn đáp

| Câu hỏi giảng viên hay hỏi | Mở ngay tệp & hàm này | Ý trả lời ngắn gọn (2 câu) |
|---|---|---|
| **Tại sao dùng cả UDP và TCP?** | `discovery.py` & `transport.py` | UDP hỗ trợ **broadcast 1-tới-nhiều** để tìm máy mới trong LAN khi chưa biết IP (mất 1 gói 3s sau gửi lại). TCP **hướng kết nối, tin cậy, đúng thứ tự** nên dùng cho tin nhắn chat và truyền tệp nhị phân. |
| **Chỗ nào xử lý `partial recv` (đóng khung TCP)?** | `protocol.py` → `BufferedSocketReader` (`read_exact`, `stream_exact`, `read_until`) | TCP là luồng byte không ranh giới; ta gửi kèm độ dài byte UTF-8 (`MSG\|<len>\|...`) và dùng vòng lặp `while remaining > 0: recv(...)` kèm bộ đệm `_buf` để giữ byte dư cho khung kế tiếp. |
| **Tại sao `len(text.encode('utf-8'))` thay vì `len(text)`?** | `protocol.py` → `encode_msg()` | Tiếng Việt có dấu chiếm 2–3 byte/ký tự trong UTF-8; socket đếm theo byte nên phải lấy độ dài sau khi `.encode('utf-8')`. |
| **Cờ `SO_REUSEADDR` và `SO_BROADCAST` để làm gì?** | `discovery.py` → `start()` & `_create_broadcast_sockets()` | `SO_BROADCAST` cho phép gửi tới `255.255.255.255`; `SO_REUSEADDR` cho phép nhiều phiên bản trên cùng 1 máy cùng `bind` cổng UDP `9999` và cùng nhận gói broadcast. |
| **Chỗ nào xử lý timeout 10 giây xóa người ngoại tuyến?** | `discovery.py` → `_listener_loop()` gọi `state.prune_expired_peers()` | Mỗi lần nhận `HELLO` cập nhật `last_seen = time.monotonic()`; mỗi 1s luồng listener quét và xóa mọi peer có `now - last_seen > 10.0`. |
| **Tại sao gửi tệp lớn mà vẫn chat được bình thường?** | `transport.py` → `start_file_send()` & `_file_sender_worker()` | Mỗi lần `/send` tạo 1 luồng `File sender` riêng mở **kết nối TCP riêng biệt** (gửi từng khối `64 KB`), không dùng chung socket chat nên không gây nghẽn (head-of-line blocking). |
| **Truyền tệp bị rớt mạng giữa chừng thì sao?** | `transport.py` → `_receive_file()` | Dữ liệu ghi vào tệp tạm `.part`; khi `stream_exact()` ném `IncompleteReadError`/`TimeoutError`, khối `except` xóa ngay tệp `.part` bằng `os.remove()` rồi báo lỗi; chỉ `os.replace()` sang tên thật khi đủ 100% byte. |
| **Chống tấn công Path Traversal ở đâu?** | `protocol.py` → `sanitize_filename()` | Tách tên cơ sở theo cả `/` và `\` để loại bỏ `../../` hoặc ổ đĩa, thay ký tự cấm thành `_`, đảm bảo tệp luôn nằm trong `downloads/`. |
| **Làm sao nhiều luồng không xung đột dữ liệu (Race Condition)?** | `state.py` → `AppState._lock` (`RLock`), `_send_locks`; `cli.py` → `_print_lock` | Mọi dữ liệu chung (`_peers`, `_unread_messages`, `_chat_sockets`) đều khóa bằng `RLock` và trả bản sao; mỗi socket có `send_lock` riêng tránh ghi xen byte; xuất màn hình bảo vệ bằng `_print_lock`. |
| **Đang gõ dở mà có tin đến sao không bị vỡ dòng?** | `cli.py` → `_run_prompt_toolkit_loop()` | Dùng `prompt_toolkit.PromptSession` trong `with patch_stdout():`; thư viện tự xóa tạm dòng đang gõ, in tin đến lên trên rồi vẽ lại nguyên vẹn dấu nhắc `> ` và chữ đang gõ dở. |
| **Chat nhóm P2P không có server trung gian chạy thế nào?** | `discovery.py` + `transport.py` → `send_group_message()` | Danh sách nhóm mỗi người tham gia được đính ở trường thứ 5 gói UDP `HELLO`; khi nhắn nhóm, máy gửi fan-out khung `GMSG\|<nhóm>\|<len>\|<utf-8>` qua TCP tới từng thành viên trực tuyến. |
