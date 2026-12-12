# TÀI LIỆU HỌC & ÔN VẤN ĐÁP — THÀNH VIÊN 3: MẢNG CONSOLE & ĐIỀU PHỐI
*(Giao diện nhập liệu không gián đoạn, Bộ lệnh CLI, Dữ liệu dùng chung & Điều phối Demo)*

---

## 1. Phạm vi đảm nhiệm trong đồ án & Thang điểm liên quan

Bạn phụ trách tệp **`console.py`** (~359 dòng) và **`lanchat.py`** (~48 dòng):
- **Tiêu chí chính:** *Giao diện console: việc nhập liệu không bị gián đoạn bởi tin nhắn đến* (**15% tổng điểm**).
- **Phần phối hợp:**
  - `SharedState` bảo vệ dữ liệu dùng chung bằng `RLock`, chụp danh sách `/list` và `/group`, xử lý 9 lệnh CLI và báo lỗi đầu vào (**một phần Xử lý lỗi & ổn định – 10%**).
  - Quản lý `README.md`/`README.docx`, điều phối **Demo trực tiếp 10 phút** (**Demo & chất lượng mã nguồn – 5%**, **Báo cáo – 10%**).

---

## 2. Bản đồ tệp & số dòng code cần nắm chắc
*(Đọc trực tiếp trong `D:\Python\bản có comment\`)*

| Tệp nguồn | Vị trí cần đọc kỹ | Nội dung chính |
|---|---|---|
| `lanchat.py` | **Toàn bộ tệp (`L1–L52`)** | `main()` (`L19`): `argparse` (`--name`, `--port`, `--udp-port`, `--downloads-dir`, `--broadcast-addr`), kiểm tra cổng `1..65535`, bật `auto_port` khi không ép `--port`, lý do bỏ shebang Windows. |
| `console.py` | **Toàn bộ tệp (`L1–L390`)** | `detect_local_ips` (`L48`), **lớp `SharedState` (`L67–L190`: `output`, `clean_group`, `is_self`, `peer_key`, `send_lock`, `list_peers`, `resolve_peer`, `group_members`, `list_groups`, `resolve_group`)**, và **lớp `LanChatCLI` (`L193–L390`: `start`, `stop`, `handle_line`, `_handle_cmd`, `_toolbar`, `run`)**. |
| `docs/KICH_BAN_DEMO_10_PHUT.md` | Toàn bộ (thư mục gốc) | Lịch trình từng phút để điều phối cả nhóm trong 10 phút demo trên ≥ 2 laptop. |

---

## 3. Hiểu bản chất tầng Console & Luồng Main trong 3 phút

```mermaid
flowchart TD
    KB["Người dùng gõ bàn phím<br/>(PromptSession + patch_stdout)"] --> HL["handle_line(raw)"]
    HL -->|"Bắt đầu bằng '/'"| CMD["_handle_cmd()"]
    HL -->|"Văn bản thường"| CHK{"Đang mở<br/>nhóm chat?"}
    CHK -->|"Có (state.group)"| GMSG["tcp.send_group_msg()<br/>In: [#nhom | Tôi] nội dung"]
    CHK -->|"Không"| MSG["tcp.send_msg()<br/>In: [Tôi] nội dung"]

    CMD --> L1["/list -> state.list_peers()"]
    CMD --> L2["/chat -> state.resolve_peer() + tcp.open_chat()"]
    CMD --> L3["/group -> danh sách nhóm hoặc vào nhóm + udp.trigger()"]
    CMD --> L4["/send -> tcp.send_file() (luồng nền)"]
    CMD --> L5["/leave -> rời nhóm hoặc tcp.leave_chat()"]
    CMD --> L6["/status -> đổi my_status + udp.trigger()"]
    CMD --> L7["/quit -> trả False -> finally: stop()"]

    BG["Các luồng nền<br/>(UDP / TCP / File sender)"] -->|"state.output(msg)"| LOCK["print_lock + patch_stdout()"]
    LOCK -->|"Chèn lên TRÊN dòng đang gõ"| SCR["Màn hình Console<br/>(Dòng đang gõ & _toolbar nguyên vẹn)"]
```

### Nguyên lý nhập liệu không gián đoạn (Mục 4.3a – 15% điểm):
- Nếu chỉ dùng `input("> ")` chuẩn, tin nhắn từ luồng nền `print()` ra sẽ chèn thẳng vào giữa dòng bạn đang gõ dở!
- Trong `LanChatCLI.run()` (`console.py:L368`), ta dùng `prompt_toolkit.PromptSession` trong khối `with patch_stdout():`:
  1. `patch_stdout()` tạm xóa dòng đang nhập (`\r\033[K`), in tin mới ở phía trên rồi xuống dòng.
  2. Tự vẽ lại dấu nhắc `> `, **nguyên vẹn chuỗi đang gõ dở và đúng vị trí con trỏ** (hỗ trợ đầy đủ tiếng Việt Unikey và phím mũi tên).
  3. Thanh trạng thái `_toolbar()` (`L343`) tự làm mới mỗi `1 giây` (`refresh_interval=1.0`) hiển thị tên, trạng thái, cổng TCP, đối tác/nhóm, số người online và số tin chưa đọc.

---

## 4. 7 kỹ thuật cốt lõi bạn BẮT BUỘC phải hiểu rõ

1. **Khóa `print_lock` kết hợp `patch_stdout()` (`console.py:L72, L94`):**
   - `patch_stdout()` bảo vệ dòng đang gõ; `print_lock` bảo vệ chống 2 luồng nền (UDP và TCP) in chồng chữ lên nhau.
2. **Thứ tự khởi động `start()` và dừng `stop()` (`console.py:L203-L221`):**
   - `start()`: bật **TCP trước → UDP sau** để chốt đúng cổng TCP thực tế (nếu `5000` bận → `5001`) và sẵn sàng `listen()` trước khi phát `HELLO`.
   - `stop()`: tắt **UDP trước → TCP sau** để gửi `GOODBYE` báo rời mạng trước khi đóng các phiên TCP (`BYE|`).
3. **Bản chụp danh sách `_last_peers` & `_last_groups` (`console.py:L122, L165`):**
   - Giữ cố định thứ tự sau khi gõ `/list` hoặc `/group` để lệnh `/chat 2` hay `/group 1` luôn mở đúng người/nhóm vừa thấy kể cả khi có người mới vừa online!
4. **Chuyển qua lại giữa Chat 1-1 và Chat nhóm mượt mà (`console.py:L278, L309`):**
   - Gõ `/chat Minh` khi đang ở `#nhom1` chỉ chuyển khung hiển thị sang Minh (vẫn giữ tư cách thành viên `#nhom1` và nhận thông báo tin nhóm chưa đọc).
   - Gõ `/leave` khi đang ở `#nhom1` sẽ rời hẳn nhóm và gọi `udp.trigger()` báo cả nhóm biết ngay.
5. **Tách lệnh với `line.split(None, 1)` (`console.py:L250`):**
   - Chỉ tách 1 lần tại khoảng trắng đầu tiên để đường dẫn tệp có dấu cách (`/send C:\My Docs\bao cao.pdf`) không bị vỡ.
6. **UTF-8 Windows & chế độ Fallback không crash (`console.py:L357-L388`):**
   - Gọi `reconfigure(encoding="utf-8", errors="replace")` tránh lỗi font tiếng Việt trên Windows.
   - Tự chuyển sang `input("> ")` nếu stdin là pipe không phải TTY (test tự động) hoặc terminal không hỗ trợ `prompt_toolkit`.
7. **Bắt `Ctrl+C`, `EOF` và `finally: self.stop()` (`console.py:L374-L390`):**
   - Mọi kiểu thoát đều đảm bảo chạy `stop()` gửi `GOODBYE` + `BYE|` và đóng sạch mọi socket.

---

## 5. Bộ 10 câu hỏi vấn đáp chuyên sâu (Mảng Console & Điều phối) & Đáp án mẫu

1. **Làm sao đang gõ dở câu mà tin nhắn đến không bị vỡ dòng?**
   > *Trả lời:* Dùng `prompt_toolkit.PromptSession` kết hợp `with patch_stdout():` (`console.py:L368`) theo phương án 4.3a của đề bài; thư viện tự xóa tạm dòng đang gõ, in tin mới phía trên rồi vẽ lại nguyên vẹn dấu nhắc `> ` và văn bản đang gõ.

2. **Tại sao chọn `prompt_toolkit` (4.3a) thay vì tự đọc phím `msvcrt.getch()` (4.3b)?**
   > *Trả lời:* `prompt_toolkit` hỗ trợ tốt bộ gõ tiếng Việt Unikey/IME, phím mũi tên sửa giữa dòng, dòng dài xuống dòng, chạy đa nền tảng và có thêm thanh trạng thái `bottom_toolbar`.

3. **Tại sao trong `start()` (`console.py:L203`) lại bật TCP trước UDP?**
   > *Trả lời:* Để biết cổng TCP thực tế (phòng khi cổng `5000` bận tự đổi sang `5001`) trước khi UDP gửi `HELLO`, và đảm bảo socket TCP đã sẵn sàng `listen()` ngay khi máy khác thấy ta online.

4. **Nếu 2 người đặt trùng tên `"Minh"` thì `/chat Minh` xử lý thế nào?**
   > *Trả lời:* `resolve_peer()` (`console.py:L141`) phát hiện `len(matches) > 1` và nhắc người dùng gõ `/list` rồi chọn bằng `/chat <số thứ tự>`.

5. **Tại sao lưu `_last_peers` lúc gõ `/list`?**
   > *Trả lời:* Để lệnh `/chat 2` mở đúng người đứng thứ 2 trong bảng vừa in, tránh bị lệch nếu có người mới vừa online làm đổi thứ tự bảng chữ cái.

6. **Đang ở trong nhóm `#nhom1` mà gõ `/chat Minh` có bị rời nhóm không?**
   > *Trả lời:* Không — chỉ chuyển khung hiển thị sang Minh, vẫn giữ thành viên `#nhom1` để nhận thông báo tin nhóm chưa đọc. Chỉ khi đang mở nhóm và gõ `/leave` mới rời hẳn nhóm.

7. **Gõ lệnh sai (`/abc`), trạng thái sai (`/status busy`) hoặc nhắn khi chưa chọn ai thì sao?**
   > *Trả lời:* `handle_line()` và `_handle_cmd()` (`console.py:L223-L341`) đều kiểm tra và in thông báo lỗi `[!]` kèm cú pháp ngắn (mục 5.3), không bao giờ crash.

8. **Tại sao bỏ dòng `#!/usr/bin/env python3` ở đầu `lanchat.py`?**
   > *Trả lời:* Trên Windows, `py.exe` đọc shebang đó có thể gọi nhầm alias Microsoft Store bị khóa (`WindowsApps\python3.exe`). Bỏ đi giúp `py lanchat.py` luôn chạy đúng Python 3 đã cài.

9. **Thanh trạng thái cuối màn hình làm sao tự cập nhật số người online dù không gõ phím?**
   > *Trả lời:* Nhờ `refresh_interval=1.0` trong `session.prompt()` (`console.py:L372`), `prompt_toolkit` tự gọi `_toolbar()` mỗi giây.

10. **Nếu chạy qua pipe stdin (như test tự động) không có TTY thì có lỗi không?**
    > *Trả lời:* Không — `run()` (`console.py:L364`) kiểm tra `sys.stdin.isatty() and sys.stdout.isatty()`, nếu không phải TTY sẽ tự chuyển sang vòng `input("> ")` dự phòng.

---

## 6. Bài tập tự kiểm tra & Checklist Demo (15 phút trước giờ thi)
1. Mở 2 cửa sổ Quân (`5000`) & Minh (`5001`), kết nối `/chat` → gõ dở câu ở Quân (chưa Enter) → gửi 2 tin tiếng Việt từ Minh → xác nhận dòng đang gõ ở Quân nguyên vẹn.
2. Chạy bài test 2 tiến trình CLI thật: `py -m unittest tests.test_integration.TestIntegration.test_cli_subprocesses_end_to_end -v`
3. Đọc kỹ mốc thời gian trong `docs/KICH_BAN_DEMO_10_PHUT.md` để điều phối Thành viên 1 (UDP) và Thành viên 2 (TCP) gọn gàng trong đúng 10 phút!
