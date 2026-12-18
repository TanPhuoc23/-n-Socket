# TỔNG HỢP 22 ĐỀ FEATURE MỚI (5–10 DÒNG CODE) KHI VẤN ĐÁP

Với yêu cầu **Nhóm code thêm feature mới từ 5 đến 10 dòng code (2 điểm)** tại buổi vấn đáp, giảng viên (hoặc AI do giảng viên dùng để đọc code nhóm) sẽ chọn các tính năng nhỏ gắn trực tiếp vào 1 trong 4 tệp (`console.py`, `tcp.py`, `udp.py`, `lanchat.py`) để kiểm tra mức độ hiểu mã nguồn của nhóm.

---

## PHẦN A — 12 ĐỀ PHỔ THÔNG THEO 4 MẢNG CHỨC NĂNG

### 1. Nhóm 1 — Giao diện & Lệnh CLI (`code/console.py`) *(xác suất ra cao nhất)*

1. **Thêm mốc thời gian `[HH:MM:SS]` trước mỗi tin nhắn gửi/nhận**
   - **Chỗ sửa:** `console.py` → `handle_line()` và `tcp.py` → `_receiver()`.
   - **Cách làm (~4 dòng):** Dùng `time.strftime("%H:%M:%S")` ghép vào trước `[Tên] nội dung`, ví dụ `[14:32:05] [Phong] Xin chào`.
2. **Thêm lệnh `/clear` để xóa sạch màn hình console**
   - **Chỗ sửa:** `console.py` → `_handle_cmd()`.
   - **Cách làm (~3 dòng):** `elif cmd == "/clear": os.system("cls" if os.name == "nt" else "clear")`.
3. **Thêm lệnh `/info` (hoặc `/whoami`) hiển thị tên, IP, cổng TCP, trạng thái, thư mục `downloads` của mình**
   - **Chỗ sửa:** `console.py` → `_handle_cmd()`.
   - **Cách làm (~5 dòng):** Đọc trực tiếp `self.state.my_name`, `my_ip`, `my_tcp_port`, `my_status`, `downloads_dir` rồi gọi `self.state.output(...)`.
4. **Thêm lệnh `/all <nội dung>` gửi tin nhắn TCP tới TẤT CẢ mọi người đang online**
   - **Chỗ sửa:** `console.py` → `_handle_cmd()` + `tcp.py` (tương tự `send_group_msg`).
   - **Cách làm (~7 dòng):** Duyệt `for p in self.state.list_peers():` và gửi khung `MSG` lần lượt tới từng người.
5. **Ghi log lịch sử trò chuyện ra tệp `chat_history.txt`**
   - **Chỗ sửa:** `console.py` → `SharedState.output()` (hoặc chỉ ghi ở `handle_line` & `_receiver`).
   - **Cách làm (~4 dòng):** Trong `with self.print_lock:`, mở `open("chat_history.txt", "a", encoding="utf-8")` ghi thêm từng dòng kèm thời gian.

---

## 2. Nhóm 2 — Trò chuyện TCP (`code/tcp.py`)

6. **Giới hạn độ dài tin nhắn tối đa (ví dụ `> 200` ký tự thì từ chối) hoặc lọc từ cấm (`***`)**
   - **Chỗ sửa:** `tcp.py` → `send_msg()` (ngay trước dòng `text.encode("utf-8")`).
   - **Cách làm (~5 dòng):** Kiểm tra `if len(text) > 200:` báo lỗi `[!]` và `return`, hoặc `for w in BAD_WORDS: text = text.replace(w, "***")`.
7. **Thêm lệnh `/block <tên>` / `/unblock <tên>` chặn tin nhắn từ 1 người cụ thể**
   - **Chỗ sửa:** `console.py` (`SharedState` thêm `self.blocked = set()`, `_handle_cmd` thêm `/block`) + `tcp.py` (`_receiver` kiểm tra `if pk in self.state.blocked: continue`).
8. **Đếm tổng số tin nhắn đã gửi / đã nhận và hiện lên thanh trạng thái `_toolbar()`**
   - **Chỗ sửa:** `console.py` (`SharedState` thêm `sent_cnt = 0`, `recv_cnt = 0`; `_toolbar()` in thêm `Gửi:X Nhận:Y`) + `tcp.py` (tăng biến đếm trong `send_msg` và `_receiver`).

---

## 3. Nhóm 3 — Truyền tệp TCP (`code/tcp.py`)

9. **Giới hạn dung lượng tệp tối đa khi gửi (ví dụ chỉ cho phép `≤ 10 MB`)**
   - **Chỗ sửa:** `tcp.py` → `send_file()`.
   - **Cách làm (~4 dòng):** `if os.path.getsize(path) > 10 * 1024 * 1024:` báo lỗi `[!] Tệp vượt quá 10 MB.` rồi `return`.
10. **Chặn gửi tệp nguy hiểm (`.exe`, `.bat`) hoặc chỉ cho gửi ảnh/tài liệu (`.txt`, `.pdf`, `.png`, `.jpg`)**
    - **Chỗ sửa:** `tcp.py` → `send_file()`.
    - **Cách làm (~4 dòng):** Lấy đuôi `ext = os.path.splitext(path)[1].lower()`, nếu `ext in (".exe", ".bat")` thì báo lỗi và `return`.
11. **Hiển thị tốc độ truyền (`MB/s`) và tổng thời gian truyền (`s`) khi gửi/nhận xong**
    - **Chỗ sửa:** `tcp.py` → `_file_worker()` và `_recv_file()`.
    - **Cách làm (~5 dòng):** Ghi `t0 = time.monotonic()` lúc bắt đầu; xong tính `dt = max(time.monotonic() - t0, 1e-6)` và `mbps = (size / 1048576) / dt` rồi in kèm dòng `100% Hoàn tất`.

---

## 4. Nhóm 4 — Phát hiện UDP & Trạng thái (`code/udp.py`)

12. **Thêm trạng thái thứ 3 (`/status busy`) hoặc lọc `/list online` (chỉ hiện người đang `online`)**
    - **Chỗ sửa:**
      - Thêm `busy` (~2 dòng): sửa `("online", "away")` → `("online", "away", "busy")` ở đúng 2 chỗ: `udp.py` → `decode_udp()` và `console.py` → `_handle_cmd()`.
      - Lọc `/list online` (~4 dòng): trong `console.py` → `_handle_cmd()` nhánh `/list`, kiểm tra nếu có tham số `online`/`away` thì lọc `[p for p in peers if p["status"] == arg]`.

---

## PHẦN B — 10 ĐỀ SÁT CODE NHÓM (KIỂU AI ĐỌC TRỰC TIẾP 4 FILE CODE ĐỂ RA ĐỀ)

13. **Đổi tên hiển thị ngay khi đang chạy — `/nick <tên_mới>` (~6 dòng)**
    - **Vì sao hay ra:** `self.state.my_name` chỉ nhập lúc khởi động ở `lanchat.py`, trong khi `udp.trigger()` đã có sẵn để phát lại `HELLO` tức thì.
    - **Chỗ sửa:** `console.py` → `_handle_cmd()`: lọc ký tự `|`, cập nhật `self.state.my_name = new_name` dưới `self.state.lock` rồi gọi `self.udp.trigger()`.
14. **Tự động trả lời (*Auto-Reply*) khi đang ở trạng thái `away` (~6 dòng)**
    - **Vì sao hay ra:** Hiện `my_status == "away"` mới đổi chữ trên `/list` chứ chưa có hành vi phản hồi tự động.
    - **Chỗ sửa:** `tcp.py` → `_receiver()` (nhánh `ftype == "MSG"`): nếu `self.state.my_status == "away"` và tin đến không bắt đầu bằng `[Auto]` (tránh 2 máy tự rep nhau vô hạn) thì gửi ngay khung `MSG` trả lời `"[Auto] Mình đang away, sẽ trả lời sau!"`.
15. **Tự quay về `online` ngay khi người dùng gõ tin nhắn (Auto-Online) (~5 dòng)**
    - **Vì sao hay ra:** `handle_line()` xử lý mọi tin nhắn gửi đi và đã có `self.udp.trigger()`.
    - **Chỗ sửa:** `console.py` → `handle_line()`: trước khi gửi tin nhắn thường, nếu `self.state.my_status == "away"` thì tự đổi thành `"online"`, gọi `self.udp.trigger()` và in `[*] Tự động chuyển sang online.`.
16. **Thêm khung TCP mới `PING|` / `PONG|` và lệnh `/ping <tên|số>` đo độ trễ `ms` (~9 dòng)**
    - **Vì sao hay ra:** `StreamReader.read_type()` trong `tcp.py` chia nhánh rõ theo `ftype` → bài test kinh điển kiểm tra hiểu đóng khung giao thức.
    - **Chỗ sửa:** `console.py` → `_handle_cmd()` thêm `/ping` lưu `t0 = time.monotonic()` và gửi `b"PING|"`; `tcp.py` → `_receiver()` gặp `PING` gửi ngược `b"PONG|"`, gặp `PONG` tính `(time.monotonic() - t0) * 1000` in ra `[*] Pong từ <Tên>: X.X ms`.
17. **Lệnh `/unread` — gom nhanh toàn bộ tin chưa đọc (cả 1-1 lẫn nhóm) (~8 dòng)**
    - **Vì sao hay ra:** `SharedState` có sẵn đúng 2 cấu trúc `self.unread` và `self.group_unread`.
    - **Chỗ sửa:** `console.py` → `_handle_cmd()`: dưới `self.state.lock`, duyệt `self.state.unread.items()` và `self.state.group_unread.items()` rồi in gọn danh sách người/nhóm còn tin chưa đọc.
18. **Lệnh `/files` — liệt kê các tệp đã tải trong `downloads/` kèm dung lượng (~7 dòng)**
    - **Vì sao hay ra:** `self.state.downloads_dir` và hàm `fmt_size()` trong `tcp.py` đã viết sẵn.
    - **Chỗ sửa:** `console.py` → `_handle_cmd()`: duyệt `os.listdir(self.state.downloads_dir)` (bỏ qua file `.part`), in tên từng tệp cùng `fmt_size(os.path.getsize(...))`.
19. **In mã kiểm tra toàn vẹn `SHA-256` (8 ký tự đầu) sau khi gửi & nhận xong tệp (~6 dòng)**
    - **Vì sao hay ra:** `_file_worker()` và `_recv_file()` đều đọc/ghi theo từng khối `64 KB` → gắn `hashlib.sha256()` vừa ngắn vừa chuẩn môn Mạng.
    - **Chỗ sửa:** `tcp.py` → `_file_worker()` & `_recv_file()`: khởi tạo `h = hashlib.sha256()`, gọi `h.update(chunk)` trong vòng lặp, rồi in `SHA256={h.hexdigest()[:8]}` ở dòng `100% Hoàn tất`.
20. **Hiện thời gian nhìn thấy gần nhất (`Xs trước`) trên lệnh `/list` (~2 dòng)**
    - **Vì sao hay ra:** Mỗi peer trong `udp.py` đã lưu sẵn `p["last_seen"] = time.monotonic()`.
    - **Chỗ sửa:** `console.py` → `_handle_cmd()` nhánh `/list`: tính `ago = int(time.monotonic() - p["last_seen"])` và nối `f"- {ago}s trước"` vào cuối mỗi dòng.
21. **Cảnh báo khi nhắn cho đối tác đang `away` (~4 dòng)**
    - **Vì sao hay ra:** `send_msg()` có sẵn `pk` và `self.state.peers`.
    - **Chỗ sửa:** `tcp.py` → `send_msg()`: kiểm tra `p = self.state.peers.get(pk)`; nếu `p and p["status"] == "away"` thì in thêm `[*] Lưu ý: {p['name']} hiện đang away.`.
22. **Cho phép chỉnh chu kỳ UDP `--interval` và `--timeout` từ dòng lệnh (~4 dòng)**
    - **Vì sao hay ra:** `UdpService.__init__(interval=3.0, timeout=10.0)` đã nhận tham số sẵn nhưng `lanchat.py` chưa mở cờ `argparse`.
    - **Chỗ sửa:** `lanchat.py` → `main()`: thêm `--interval` (`float`, mặc định `3.0`) và `--timeout` (`float`, mặc định `10.0`) rồi truyền vào `LanChatCLI(...)` → `UdpService(...)`.

---

## PHẦN C — MẸO NHỚ NHANH CHO 3 THÀNH VIÊN TRƯỚC GIỜ VẤN ĐÁP

| Thành viên | Tệp phụ trách | Các hàm chính cần nhớ tên & vị trí |
|---|---|---|
| Thành viên 1 (UDP) | `code/udp.py` | `decode_udp()`, `_broadcaster()`, `_listener()`, `_handle_packet()` |
| Thành viên 2 (TCP) | `code/tcp.py` | `send_msg()`, `send_file()`, `_receiver()`, `_recv_file()`, `_file_worker()` |
| Thành viên 3 (Console) | `code/console.py`, `code/lanchat.py` | `SharedState`, `handle_line()`, `_handle_cmd()`, `_toolbar()` |
