# TÀI LIỆU HỌC & ÔN VẤN ĐÁP — THÀNH VIÊN 3: MẢNG CONSOLE & ĐIỀU PHỐI
*(Giao diện nhập liệu không gián đoạn, Bộ lệnh CLI, Trạng thái hiển thị & Điều phối Demo)*

---

## 1. Phạm vi đảm nhiệm trong đồ án & Thang điểm liên quan

Bạn phụ trách toàn bộ **Giao diện dòng lệnh (Console UI)**, **luồng chính (Main Thread)**, **xử lý lệnh/lỗi đầu vào** và **điều phối kịch bản demo**:
- **Tiêu chí chính:** *Giao diện console: việc nhập liệu không bị gián đoạn bởi tin nhắn đến* (**15% tổng điểm**).
- **Phần phối hợp:**
  - Bộ xử lý 9 lệnh CLI (`/list`, `/chat`, `/group`, `/send`, `/leave`, `/status`, `/help`, `/quit`, gửi tin thường) và hiển thị tin nhắn chưa đọc.
  - Xử lý lỗi đầu vào người dùng, khởi động/thoát chương trình sạch sẽ (**một phần Xử lý lỗi & ổn định – 10%**).
  - Quản lý `README` và điều phối **Demo trực tiếp 10 phút** (**Demo & chất lượng mã nguồn – 5%**, **Báo cáo – 10%**).

---

## 2. Bản đồ tệp & số dòng code cần nắm chắc
*(Đọc trực tiếp trong thư mục `D:\Python\bản có comment\`)*

| Tệp nguồn | Vị trí cần đọc kỹ | Nội dung chính |
|---|---|---|
| `lanchat.py` | **Toàn bộ tệp (`L1–L125`)** | `parse_args` (`L27`), `main` (`L74`), kiểm tra phạm vi cổng `1..65535`, cơ chế tự dò cổng `auto_port_fallback`, lý do bỏ dòng shebang trên Windows. |
| `lanchat_pkg/cli.py` | **Toàn bộ tệp (`L50–L435`)** | `configure_console_utf8` (`L50`), `LanChatApp` (`L61`), `output` (`L97`), `start` (`L102`), `stop` (`L130`), `handle_line` (`L142`), `_handle_command` (`L177`), các hàm `_cmd_*` (`L207–L345`), `_bottom_toolbar_text` (`L350`), `run_interactive` (`L367`), `_run_prompt_toolkit_loop` (`L380`), `_run_plain_stdin_loop` (`L421`). |
| `lanchat_pkg/state.py` | `L299–L455` & `L458–L595` | `list_online_peers` (bản chụp `_last_listed_keys`), `resolve_peer_target` (`L323`), `set_current_partner` (`L410`), `list_all_groups` (bản chụp `_last_listed_groups`), `resolve_group_target` (`L547`), `join_group` (`L471`), `leave_group_membership` (`L488`), `total_unread_count`. |
| `lanchat_pkg/protocol.py` | `L126–L155` | `format_size` (`2.4 MB`) và `render_progress_bar` (`[##########----------]  50%`). |
| `docs/KICH_BAN_DEMO_10_PHUT.md` | Toàn bộ (ở thư mục gốc) | Lịch trình demo từng phút để bạn dẫn dắt cả nhóm trên 2–3 laptop. |

---

## 2.5. Giải thích các thuật ngữ khó bằng ví dụ đời thường (Đọc 1 lần là hiểu ngay!)

| Thuật ngữ trong code / đề bài | Hiểu nôm na ngoài đời thực |
|---|---|
| **`prompt_toolkit` + `patch_stdout()`** | Cửa sổ dòng lệnh giống **cái bảng đen chung**. Nếu bạn đang viết dở câu `"Chào Minh..."` mà có tin đến viết đè vào giữa sẽ bị hỏng chữ. `patch_stdout()` giống **người trợ lý nhanh tay**: chụp nhớ câu bạn đang viết dở, lau tạm dòng đó, viết tin mới lên phía trên, rồi chép lại y nguyên câu viết dở cho bạn gõ tiếp! |
| **`_print_lock`** | Giống **quy tắc nói từng người một**: nếu luồng UDP và luồng TCP cùng muốn in thông báo 1 lúc, khóa này bắt xếp hàng lần lượt để chữ không bị trộn lẫn vào nhau. |
| **Bản chụp `_last_listed_keys`** | Giống **chụp ảnh thực đơn trước khi gọi món**: bạn gõ `/list` thấy số 2 là Minh; 1 giây sau có bạn mới tên An vào làm thứ tự nhảy, nhưng nhờ có bản chụp nên gõ `/chat 2` vẫn mở đúng Minh! |
| **Khởi động TCP trước → UDP sau** | Giống **mở cửa tiệm xong xuôi rồi mới bắc loa mời khách**: nếu bắc loa trước khi mở cửa, khách nghe thấy chạy tới ngay sẽ đụng cửa đóng! |
| **Tắt UDP trước → TCP sau** | Giống **tắt loa báo nghỉ bán trước, rồi mới đóng cửa tiễn nốt khách đang ngồi trong tiệm**. |
| **`bottom_toolbar` (`refresh_interval=1.0`)** | Giống **bảng điện tử dưới đáy màn hình** tự cập nhật mỗi 1 giây cho biết bạn là ai, đang chat với ai, bao nhiêu người đang online và mấy tin chưa đọc. |
| **TTY & Fallback `input()`** | **TTY** là màn hình terminal có người thật đang ngồi gõ. Khi máy chạy test tự động (không có người thật), chương trình tự chuyển sang `input()` đơn giản để không bị báo lỗi. |
| **`auto_port_fallback`** | Khi bạn mở cửa sổ thứ 2 trên cùng 1 máy mà quên ghi `--port 5001`, chương trình thấy cổng `5000` có người dùng rồi thì **tự động nhảy sang `5001`** cho bạn luôn! |

---

## 3. Hiểu bản chất tầng Console & Luồng Main trong 3 phút

```mermaid
flowchart TD
    KB["Người dùng gõ bàn phím<br/>(PromptSession + patch_stdout)"] --> HL["handle_line(raw_line)"]
    HL -->|"Bắt đầu bằng '/'"| CMD["_handle_command()"]
    HL -->|"Văn bản thường"| CHK{"Đang ở trong<br/>nhóm chat?"}
    CHK -->|"Có (_current_group)"| GMSG["transport.send_group_message()<br/>In: [#nhom | Tôi] nội dung"]
    CHK -->|"Không"| MSG["transport.send_chat_message()<br/>In: [Tôi] nội dung"]

    CMD --> L1["/list -> state.list_online_peers()"]
    CMD --> L2["/chat -> state.resolve_peer_target() + transport.open_chat()"]
    CMD --> L3["/group -> danh sách nhóm hoặc join_group() + trigger_broadcast()"]
    CMD --> L4["/send -> transport.start_file_send() (chạy nền)"]
    CMD --> L5["/leave -> rời nhóm hoặc transport.leave_chat()"]
    CMD --> L6["/status -> set_my_status() + trigger_broadcast()"]
    CMD --> L7["/quit -> trả về False -> finally: app.stop()"]

    BG["Các luồng nền<br/>(UDP listener / TCP receiver / File sender)"] -->|"gọi app.output(msg)"| LOCK["_print_lock + patch_stdout()"]
    LOCK -->|"Chèn lên TRÊN dòng đang gõ"| SCR["Màn hình Console<br/>(Dòng đang gõ & bottom_toolbar nguyên vẹn)"]
```

### Nguyên lý "Nhập văn bản không bị gián đoạn khi tin nhắn đến" (Mục 4.3 – 15% điểm):
- **Vấn đề của `input("> ")` thuần:** Terminal chỉ có 1 luồng màn hình chung. Khi bạn gõ dở `> bạn có thể ki_` mà luồng TCP nền gọi `print("[Minh] Được, phần nào vậy?")`, chữ sẽ in nối thẳng vào giữa câu thành `> bạn có thể ki[Minh] Được, phần nào vậy?` -> hỏng hoàn toàn trải nghiệm!
- **Giải pháp (Phương án 4.3a trong đề):** Dùng `prompt_toolkit.PromptSession` kết hợp `with patch_stdout():` (`cli.py:L395`):
  1. `patch_stdout()` thay thế tạm `sys.stdout` bằng một proxy thông minh.
  2. Mỗi khi luồng nền gọi `app.output(...)` -> `print(...)`, proxy tạm xóa dòng nhập hiện tại (`\r\033[K`), in thông báo/tin nhắn mới lên dòng đó rồi xuống dòng, sau đó **tự động vẽ lại dấu nhắc `> `, nguyên vẹn chuỗi bạn đang gõ dở và đúng vị trí con trỏ** (hỗ trợ cả bộ gõ tiếng Việt Unikey và phím mũi tên!).
  3. Ngoài ra `bottom_toolbar=self._bottom_toolbar_text` với `refresh_interval=1.0` hiển thị thanh trạng thái trực tiếp ở dòng cuối màn hình (`Tên [online] | TCP:5000 | Đối tác/Nhóm | Trực tuyến | Chưa đọc`).

---

## 4. 7 kỹ thuật cốt lõi bạn BẮT BUỘC phải hiểu rõ

1. **Khóa `_print_lock` kết hợp `patch_stdout()` (`cli.py:L76, L97`):**
   - `patch_stdout()` bảo vệ dòng đang nhập khỏi các luồng nền, còn `self._print_lock = threading.RLock()` đảm bảo 2 luồng nền (ví dụ UDP báo người mới online và TCP báo tin nhắn đến cùng lúc) không in chồng ký tự lên nhau.

2. **Thứ tự khởi động `start()` và tắt `stop()` cực kỳ có chủ đích (`cli.py:L102-L136`):**
   - **Khi bật (`start()`):** Bật **TCP trước → UDP sau**. Lý do: (i) nếu cổng TCP `5000` bận và tự đổi sang `5001`, `state.my_tcp_port` phải cập nhật `5001` trước khi UDP phát `HELLO`; (ii) đảm bảo khi máy khác vừa thấy `HELLO` và kết nối TCP ngay thì cổng TCP của ta đã sẵn sàng `listen()`.
   - **Khi tắt (`stop()`):** Tắt **UDP trước → TCP sau**. Lý do: gửi gói `GOODBYE` báo mình rời mạng trước để không ai mở kết nối mới tới nữa, sau đó mới gửi `BYE|` đóng lần lượt các phiên TCP.

3. **Cơ chế chụp danh sách (`_last_listed_keys` & `_last_listed_groups`) (`state.py:L299, L520`):**
   - Giả sử bạn gõ `/list` thấy `1. Lan, 2. Minh`. Đúng 1 giây sau, `An` mới online (nếu sắp theo bảng chữ cái thì `An` nhảy lên vị trí số 1!).
   - Nhờ lưu bản chụp `_last_listed_keys` lúc gõ `/list`, khi bạn gõ `/chat 2`, chương trình **vẫn mở đúng `Minh`** chứ không mở nhầm sang `Lan`! Cơ chế tương tự áp dụng cho `/group` và `/group 1`.

4. **Chuyển đổi mượt mà giữa Chat 1-1 và Chat nhóm (`state.py:L410, L471`, `cli.py:L142, L323`):**
   - Tại mỗi thời điểm chỉ hiển thị **1 khung trò chuyện hoạt động** (`_current_partner_key` hoặc `_current_group`).
   - Khi đang ở trong nhóm `#nhom1` mà gõ `/chat Minh`: chuyển sang chat 1-1 với Minh nhưng **KHÔNG rời tư cách thành viên `#nhom1`** -> nếu nhóm có tin mới vẫn hiện `[*] Tin nhắn mới trong nhóm #nhom1 (N tin chưa đọc)`. Gõ `/group nhom1` (hoặc `/group 1`) sẽ quay lại và xả toàn bộ tin chưa đọc!
   - Khi đang ở trong nhóm `#nhom1` mà gõ `/leave`: rời hẳn tư cách thành viên nhóm và gọi `discovery.trigger_broadcast()` để cả nhóm biết ngay.

5. **Phân tích lệnh thông minh (`cli.py:L177`):**
   - Dùng `line.split(None, 1)` (chỉ tách tối đa 1 lần tại khoảng trắng đầu tiên): cực quan trọng cho lệnh `/send C:\My Documents\bai bao cao.pdf` để đường dẫn có dấu cách không bị cắt vụn!

6. **Bật UTF-8 trên Windows & Chế độ Fallback không crash (`cli.py:L50, L367-L435`):**
   - `configure_console_utf8()` gọi `stream.reconfigure(encoding="utf-8", errors="replace")` tránh lỗi `UnicodeEncodeError` khi in dấu tiếng Việt trên CMD/PowerShell cũ.
   - Nếu chạy qua pipe không phải TTY (như `subprocess` trong `test_cli_subprocesses_end_to_end`) hoặc trên terminal không hỗ trợ `prompt_toolkit`, tự động chuyển sang `_run_plain_stdin_loop()` dùng `input("> ")` thay vì crash!

7. **Xử lý `Ctrl+C`, `EOF` và Tự động dò cổng TCP (`cli.py:L402`, `lanchat.py:L93`):**
   - Bắt `KeyboardInterrupt` nhắc người dùng gõ `/quit` để thoát sạch; dùng khối `try ... finally: self.stop()` đảm bảo mọi trường hợp thoát đều đóng sạch socket và gửi `GOODBYE`.
   - Nếu người dùng chỉ gõ `py lanchat.py --name Minh` mà quên thêm `--port 5001` khi test trên cùng 1 máy, `auto_port_fallback=True` tự chuyển sang cổng `5001` và in thông báo rõ ràng!

---

## 4.5. Đọc code thật kèm `# comment` siêu dễ hiểu từng dòng

### Đoạn A: Khởi động & tắt chương trình đúng thứ tự (`cli.py:L102-L136`)
```python
def start(self) -> None:
    # Bước 1: Mở cửa tiệm (lắng nghe cổng TCP 5000) TRƯỚC để sẵn sàng đón khách
    # Nếu cổng 5000 bận, hàm này tự chuyển sang 5001 và trả về số cổng thực tế
    actual_port = self.transport.start()
    try:
        # Bước 2: Mở cửa xong xuôi mới bắc loa phường (UDP broadcast) mời bạn bè kết nối
        self.discovery.start()
    except Exception:
        # Nếu mở loa UDP bị lỗi thì đóng luôn cửa TCP vừa mở cho sạch sẽ
        self.transport.stop()
        raise

def stop(self) -> None:
    # Khi thoát thì làm NGƯỢC LẠI:
    self.discovery.stop()  # 1. Tắt loa + hô "GOODBYE" để không ai tìm mình nữa
    self.transport.stop()  # 2. Gửi "BYE|" chào tạm biệt rồi đóng hết kết nối chat đang mở
```

### Đoạn B: Phân loại dòng chữ người dùng vừa gõ (`cli.py:L142-L205`)
```python
def handle_line(self, raw_line: str) -> bool:
    text = raw_line.rstrip("\r\n")  # Bỏ ký tự xuống dòng ở cuối
    stripped = text.strip()
    if not stripped:
        return True  # Người dùng chỉ bấm Enter trống -> bỏ qua, không gửi tin rỗng

    # Nếu bắt đầu bằng dấu '/' thì đó là CÂU LỆNH (/list, /chat, /group, /send...)
    if stripped.startswith("/"):
        return self._handle_command(stripped)

    # Nếu KHÔNG bắt đầu bằng '/' thì đó là TIN NHẮN THƯỜNG:
    # -> Kiểm tra xem hiện tại bạn đang đứng trong phòng chat nhóm hay đang chat 1-1
    current_group = self.state.get_current_group()
    if current_group is not None:
        # Đang ở trong nhóm -> gửi tin nhắn tới TẤT CẢ thành viên nhóm
        ok, sent_cnt, failed, err = self.transport.send_group_message(current_group, text)
        if ok:
            self.output(f"[#{current_group} | {self.state.my_name}] {text}")
        return True

    # Đang chat 1-1 -> gửi tin nhắn cho đối tác hiện tại
    ok, err = self.transport.send_chat_message(text)
    if ok:
        self.output(f"[{self.state.my_name}] {text}")
    elif err:
        self.output(f"[!] {err}")  # Báo rõ nếu bạn chưa chọn ai để chat
    return True
```

### Đoạn C: Vòng lặp nhập liệu không bao giờ bị vỡ dòng (`cli.py:L380-L418`)
```python
session = PromptSession()

# `with patch_stdout():` chính là "phép màu" mục 4.3a:
# Mọi lệnh print() từ luồng UDP/TCP/File sẽ tự động hiện lên TRÊN dòng "> "
# mà KHÔNG làm mất dù chỉ 1 chữ bạn đang gõ dở!
with patch_stdout():
    while True:
        try:
            # Chờ người dùng gõ lệnh/tin nhắn; cứ 1 giây tự làm mới thanh trạng thái bên dưới
            line = session.prompt(
                "> ",
                bottom_toolbar=self._bottom_toolbar_text,
                refresh_interval=1.0,
            )
        except KeyboardInterrupt:
            # Người dùng bấm Ctrl+C -> nhắc nhẹ gõ /quit thay vì văng lỗi đỏ
            self.output("[*] Nhấn /quit để thoát chương trình.")
            continue
        except EOFError:
            break  # Đóng luồng nhập -> thoát vòng lặp gọn gàng

        # Xử lý dòng vừa nhập; nếu người dùng gõ /quit thì handle_line() trả False -> thoát!
        if not self.handle_line(line):
            break
```

---

## 5. Bộ 10 câu hỏi vấn đáp chuyên sâu (Mảng Console & Kiến trúc chung) & Đáp án mẫu

1. **Làm thế nào chương trình vẫn nhận và hiển thị tin nhắn mới mà không phá vỡ dòng chữ người dùng đang gõ dở?**
   > *Trả lời:* Chương trình triển khai phương án 4.3a dùng `prompt_toolkit.PromptSession` kết hợp `with patch_stdout():` (`cli.py:L395`). Khi luồng nền in tin nhắn mới qua `app.output()`, `patch_stdout()` tạm xóa dòng nhập hiện tại, in tin mới phía trên rồi vẽ lại nguyên vẹn dấu nhắc `> ` và văn bản đang gõ dở.

2. **So với phương án 4.3b (tự đọc từng phím `msvcrt.getch()` và vẽ lại bằng `\r\033[K`), dùng `prompt_toolkit` có lợi ích gì?**
   > *Trả lời:* `prompt_toolkit` hoạt động đa nền tảng (Windows/Linux/macOS), xử lý chuẩn bộ gõ tiếng Việt có dấu (Unikey/IME), phím mũi tên di chuyển giữa câu, Backspace/Delete, dòng dài tự xuống dòng và hỗ trợ thanh trạng thái `bottom_toolbar`.

3. **Tại sao trong `LanChatApp.start()` (`cli.py:L102`) lại khởi động TCP trước rồi mới khởi động UDP?**
   > *Trả lời:* Để biết chính xác cổng TCP thực tế đã `bind` (trong trường hợp cổng `5000` bận tự chuyển sang `5001`) trước khi phát gói UDP `HELLO`, đồng thời đảm bảo ngay khi máy khác nhận được `HELLO` và kết nối TCP ngay thì cổng lắng nghe của ta đã sẵn sàng.

4. **Nếu 2 người dùng trên 2 máy khác nhau đặt trùng tên (ví dụ cùng tên `"Minh"`) thì lệnh `/chat Minh` xử lý thế nào?**
   > *Trả lời:* Trong `resolve_peer_target()` (`state.py:L352`), chương trình phát hiện `len(matches) > 1` và báo rõ: *"Có 2 người dùng cùng tên 'Minh'. Hãy gõ `/list` rồi dùng `/chat <số thứ tự>`."* — không kết nối nhầm người.

5. **Tại sao khi người dùng gõ `/list` thấy `2. Minh` rồi có thêm người mới vào mạng, gõ `/chat 2` vẫn mở đúng Minh?**
   > *Trả lời:* Vì `list_online_peers()` (`state.py:L299`) chụp lại danh sách `self._last_listed_keys` theo đúng thứ tự vừa hiển thị, và `resolve_peer_target()` tra số thứ tự trên bản chụp đó (đồng thời kiểm tra xem người đó còn online không).

6. **Nếu đang mở `/group nhom1` mà muốn nhắn riêng cho Minh thì có bị rời khỏi nhóm không?**
   > *Trả lời:* Không. Gõ `/chat Minh` chỉ đổi khung hiển thị hiện tại sang Minh (`_current_group = None`) nhưng vẫn giữ `nhom1` trong `_my_groups`, nên tin nhắn mới trong nhóm vẫn được lưu lại và thông báo số tin chưa đọc. Chỉ khi đang trong nhóm và gõ `/leave` thì mới rời hẳn nhóm.

7. **Nếu người dùng gõ sai lệnh (ví dụ `/abc`), gõ `/status busy`, hoặc nhập tin nhắn khi chưa chọn ai thì sao?**
   > *Trả lời:* Tất cả đều được kiểm tra trong `handle_line()` và `_handle_command()` (`cli.py:L142-L205`), hiển thị thông báo lỗi bắt đầu bằng `[!]` kèm hướng dẫn cú pháp ngắn (đúng mục 5.3) và tuyệt đối không làm crash chương trình.

8. **Tại sao trên Windows lại bỏ dòng `#!/usr/bin/env python3` ở đầu `lanchat.py`?**
   > *Trả lời:* Trên Windows, `py.exe` launcher khi đọc shebang `#!/usr/bin/env python3` có thể tìm trúng alias giả của Microsoft Store (`WindowsApps\python3.exe`) gây lỗi không truy cập được tệp. Bỏ dòng này giúp `py lanchat.py` luôn gọi đúng bản Python 3 đã cài.

9. **Khi đang ngồi yên ở dấu nhắc `> ` mà không gõ gì, thanh trạng thái `bottom_toolbar` ở cuối màn hình có tự cập nhật số người trực tuyến và tin chưa đọc không?**
   > *Trả lời:* Có! Nhờ tham số `refresh_interval=1.0` truyền vào `session.prompt()` (`cli.py:L400`), `prompt_toolkit` tự gọi lại `_bottom_toolbar_text()` mỗi giây để cập nhật số người online, trạng thái và tổng số tin chưa đọc.

10. **Nếu không chạy trên cửa sổ terminal tương tác (ví dụ chạy kiểm thử tự động bằng `subprocess`), `prompt_toolkit` có làm lỗi chương trình không?**
    > *Trả lời:* Không. Hàm `run_interactive()` (`cli.py:L367`) kiểm tra `sys.stdin.isatty() and sys.stdout.isatty()` và bắt ngoại lệ khi khởi tạo `prompt_toolkit`; nếu không phải TTY thật sẽ tự chuyển sang `_run_plain_stdin_loop()` dùng `input("> ")`.

---

## 6. Bài tập thực hành & Checklist điều phối Demo (15 phút trước giờ thi)

1. **Thực hành trình diễn tính năng ăn 15 điểm Console:**
   - Mở 2 cửa sổ: Quân (`5000`) và Minh (`5001`), kết nối `/chat` với nhau.
   - Ở cửa sổ Quân, gõ dở câu `Xin chào Minh, mình đang gõ dở câu này...` (**KHÔNG bấm Enter**).
   - Ở cửa sổ Minh, gửi 2 tin nhắn liên tiếp có dấu tiếng Việt.
   - Xác nhận 2 tin của Minh hiện gọn phía trên, dòng đang gõ dở của Quân ở dưới **nguyên vẹn**, rồi gõ tiếp và nhấn Enter!
2. **Kiểm tra bài test chạy 2 tiến trình CLI thật:**
   ```powershell
   py -m unittest tests.test_integration.TestIntegration.test_cli_subprocesses_end_to_end -v
   ```
3. **Nắm vững mốc thời gian trong `docs/KICH_BAN_DEMO_10_PHUT.md`** để điều phối nhịp độ cho cả Thành viên 1 (UDP) và Thành viên 2 (TCP), đảm bảo kịp trình diễn đủ cả 8 tiêu chí trong đúng 10 phút!
