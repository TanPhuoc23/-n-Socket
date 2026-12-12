# TÀI LIỆU HỌC & ÔN VẤN ĐÁP — THÀNH VIÊN 2: MẢNG TCP
*(Đóng khung Framing, Trò chuyện đa đối tác, Chat nhóm & Truyền tệp song song)*

---

## 1. Phạm vi đảm nhiệm trong đồ án & Thang điểm liên quan

Bạn phụ trách toàn bộ tệp **`tcp.py`** (~496 dòng, 100% thư viện chuẩn `socket` + `threading`):
- **Trò chuyện TCP** (gửi/nhận bất cứ lúc nào, đa đối tác, tin chưa đọc + chat nhóm): **20%**.
- **Truyền tệp có thanh tiến độ, lưu đúng `downloads/`, không chặn chat**: **15%**.
- **Thiết kế giao thức và đóng khung thông điệp (`StreamReader`)**: **10%**.
- **Xử lý lỗi kết nối & xóa tệp nhận dở (`.part`)**: **~10%**.
- **Ảnh chụp Wireshark #2: TCP Three-Way Handshake (`SYN`, `SYN-ACK`, `ACK`)** + `Follow TCP Stream`.

---

## 2. Bản đồ tệp & số dòng code cần nắm chắc
*(Đọc trực tiếp trong `D:\Python\bản có comment\`)*

| Tệp nguồn | Vị trí cần đọc kỹ | Nội dung chính |
|---|---|---|
| `tcp.py` | **Toàn bộ tệp (`L1–L548`)** | `safe_filename` (`L47`), `fmt_size` (`L54`), `progress_bar` (`L66`), **lớp `StreamReader` (`L73–L150`: `_fill`, `read_type`, `read_field`, `read_exact`, `stream_exact`)**, và **lớp `TcpService` (`L153–L548`: `start`, `stop`, `_acceptor`, `_receiver`, `_recv_file`, `_ensure_socket`, `open_chat`, `send_msg`, `send_group_msg`, `leave_chat`, `send_file`, `_file_worker`)**. |
| `console.py` | `L82–L92, L118–L120` | Các cấu trúc `chat_socks`, `unread`, `group_unread`, `partner`, `group` và `send_lock()` trong `SharedState`. |
| `tests/test_protocol.py` & `tests/test_integration.py` | Toàn bộ (thư mục gốc) | Cách kiểm thử phân mảnh 1 byte/lần, gửi tệp 2 MB song song chat, xóa `.part` khi ngắt giữa chừng. |

---

## 3. Hiểu bản chất kiến trúc TCP trong 5 phút

```mermaid
sequenceDiagram
    participant Q as Máy Quân (TCP:5000)
    participant M as Máy Minh (TCP:5000)

    Note over Q,M: 1. KẾT NỐI TRÒ CHUYỆN (Socket Chat 2 chiều)
    Q->>M: TCP 3-Way Handshake: [SYN] -> [SYN, ACK] -> [ACK]
    Q->>M: IDENT|Quan|5000|
    Q->>M: MSG|14|Chào Minh nhé!
    Note over M: _acceptor() nhận kết nối -> tạo luồng _receiver() riêng<br/>Lưu socket vào state.chat_socks[Quan] để tái sử dụng!
    M->>Q: MSG|12|Chào Quân! (gửi ngược trên CHÍNH socket đó)

    Note over Q,M: 2. TRUYỀN TỆP SONG SONG (Socket File riêng biệt)
    Q->>M: Luồng _file_worker mở KẾT NỐI TCP MỚI ([SYN] -> [SYN,ACK] -> [ACK])
    Q->>M: IDENT|Quan|5000| + FILE|slides.pdf|2516582|<khối 64 KB...>
    Q->>M: [Trên Socket Chat cũ] MSG|21|Mình đang gửi slide!
    M->>Q: [Trên Socket Chat cũ] MSG|16|Ok đang nhận nè!
    Note over M: _recv_file() ghi .part -> đủ 100% mới os.replace() vào downloads/
    M-->>Q: FILE_ACK|OK| (đóng Socket File, Socket Chat vẫn mở)
```

### 3 luồng TCP theo đúng mô hình mục 5.1 (cập nhật 09/11/2026):
1. **`tcp-acceptor` (`_acceptor`, `L213`):** Gọi `accept()` liên tục, mỗi kết nối mới tạo 1 luồng `_receiver` riêng.
2. **`tcp-recv` (`_receiver`, `L225`, 1 luồng/kết nối):** Dùng `StreamReader` đọc tuần tự `IDENT`, `MSG`, `GMSG`, `FILE`, `BYE`, `FILE_ACK`.
3. **`file-sender` (`_file_worker`, `L518`, 1 luồng/lần `/send`):** Mở **kết nối TCP riêng**, gửi `IDENT` + `FILE` theo từng khối `64 KB` rồi đóng gọn.

---

## 4. 8 kỹ thuật cốt lõi bạn BẮT BUỘC phải hiểu rõ

1. **Đóng khung TCP & lớp `StreamReader` (`tcp.py:L73-L150`):**
   - TCP là **luồng byte**, không giữ ranh giới `sendall()`: 2 tin có thể gộp chung (`b"MSG|5|HelloMSG|3|Bye"`) hoặc 1 tin bị cắt nhỏ qua nhiều lần `recv()`.
   - `self.buf = bytearray()` giữ phần byte dư cho khung sau.
   - `read_type()` (`L100`) bỏ qua `\r\n` lẻ (hỗ trợ test `netcat`).
   - `read_field()` (`L113`) lặp `recv()` đến khi gặp `|`.
   - `read_exact(n)` (`L128`) và `stream_exact(n, on_chunk)` (`L134`) lặp `while rem > 0: recv(min(65536, rem))` đọc **chính xác `n` byte** (không nạp cả tệp lớn vào RAM).
2. **Tính độ dài theo BYTE UTF-8 (`tcp.py:L436, L451`):**
   - `payload = text.encode("utf-8")` rồi mới lấy `len(payload)` -> tiếng Việt có dấu (2–3 byte/ký tự) và tin nhắn có chứa ký tự `|` truyền chính xác 100%.
3. **2 chế độ chờ trong `_fill()` (`tcp.py:L86`):**
   - `wait_idle=True`: đang rảnh giữa 2 tin -> timeout 1s chỉ để kiểm tra `stop_event`, không bao giờ ngắt kết nối khi hai bên im lặng lâu.
   - `wait_idle=False`: đang nhận dở khung/tệp -> quá `30s` (`FILE_TIMEOUT`) không có thêm byte thì ném `TimeoutError`.
4. **Tách riêng socket truyền tệp không chặn chat (`tcp.py:L499-L548`):**
   - Mỗi lần `/send` tạo luồng `_file_worker` mở socket TCP riêng -> tránh nghẽn đầu hàng (*Head-of-Line Blocking*) trên socket chat.
5. **Ghi tệp tạm `.part`, xóa khi lỗi & chống Path Traversal (`tcp.py:L47, L350-L386`):**
   - `safe_filename()` loại bỏ `../../`, ổ đĩa Windows và ký tự cấm `<>:"/\|?*`.
   - Ghi vào `downloads/.<tên>.<uuid>.part`; đủ 100% mới `os.replace()` sang tên thật (tự thêm `(1)`, `(2)` nếu trùng).
   - Lỗi giữa chừng -> khối `except` (`L382`) lập tức `os.remove(part)` xóa tệp dở!
6. **Khung `IDENT` và tái sử dụng socket 2 chiều (`tcp.py:L252, L388`):**
   - `IDENT|<tên>|<cổng_tcp>|` giúp định danh đúng khi nhiều cửa sổ cùng IP `127.0.0.1`.
   - Chưa đăng ký `chat_socks` ở `IDENT` (chỉ đăng ký ở `MSG`/`GMSG`) để kết nối `FILE` không ghi đè socket chat!
   - `_ensure_socket()` (`L388`) tái sử dụng socket có sẵn khi bên kia nhắn trước rồi mình mới `/chat`.
7. **Khóa `send_lock` và tập `_local_closed` (`tcp.py:L164, L438`):**
   - `state.send_lock(pk)` chống 2 luồng cùng gọi `sendall()` xen byte lên 1 socket.
   - `_local_closed` đánh dấu socket do ta tự đóng (`/leave`, `/quit`) để `_receiver` không in nhầm `"Mất kết nối"`.
8. **Chat nhóm P2P Mesh Fan-out (`tcp.py:L449-L478` & `L508-L516`):**
   - Nhắn nhóm: gửi khung `GMSG|<nhóm>|<len>|<utf-8>` tới từng thành viên trực tuyến (tự retry 1 lần nếu socket cũ vừa đóng).
   - Gửi tệp nhóm: tạo 1 luồng `_file_worker` song song cho mỗi thành viên trong nhóm.

---

## 5. Bộ 12 câu hỏi vấn đáp chuyên sâu (Mảng TCP) & Đáp án mẫu

1. **TCP đã truyền tin cậy rồi sao vẫn cần đóng khung (Framing)?**
   > *Trả lời:* TCP là luồng byte không ranh giới: 1 tin có thể bị cắt qua nhiều lần `recv()` (*partial read*) hoặc 2 tin dính chung trong 1 lần `recv()` (*coalescing*). Nhờ gửi độ dài byte trước (`MSG|<len>|`) và lặp `recv()` đủ `len` byte, ta tách chuẩn xác từng khung.

2. **Chỉ chỗ xử lý `partial recv` trong code?**
   > *Trả lời:* Lớp `StreamReader` (`tcp.py:L73`), đặc biệt vòng `while rem > 0:` trong `stream_exact()` (`L134`) và `read_exact()` (`L128`).

3. **Tin nhắn chứa ký tự `|` (vd `"A | B"`) có làm hỏng giao thức không?**
   > *Trả lời:* Không, vì chỉ 2 trường header dùng `read_field()` tìm `|`, còn nội dung tin nhắn đọc theo đúng số byte `read_exact(size)`.

4. **Khác nhau giữa `sock.send()` và `sock.sendall()`?**
   > *Trả lời:* `send()` có thể chỉ gửi 1 phần mảng byte khi buffer HĐH đầy; `sendall()` tự lặp gửi hết toàn bộ dữ liệu hoặc báo lỗi.

5. **Tại sao đang gửi tệp 50 MB mà vẫn chat bình thường?**
   > *Trả lời:* `send_file()` (`tcp.py:L499`) tạo luồng `_file_worker` mở 1 kết nối TCP hoàn toàn riêng biệt với socket chat.

6. **Đang gửi tệp đến 40% thì rớt mạng, tệp trên máy nhận ra sao?**
   > *Trả lời:* `_recv_file()` (`tcp.py:L350`) ghi vào tệp `.part`; khi `stream_exact()` ném `EOFError`/`TimeoutError`, khối `except` (`L382`) gọi `os.remove(part)` xóa sạch tệp dở và báo lỗi.

7. **Nhận 2 tệp cùng tên `slides.pdf` hoặc tệp rỗng `0 byte` thì sao?**
   > *Trả lời:* Tự đổi tên thành `slides (1).pdf` dưới `_file_lock` (`L372`); với `0 byte`, `stream_exact(0)` kết thúc ngay và `progress_bar(0, 0)` trả `100%` không chia cho 0.

8. **Chống tên tệp độc hại `../../evil.bat` ở đâu?**
   > *Trả lời:* Hàm `safe_filename()` (`tcp.py:L47`) tách basename theo cả `/` và `\`, lọc ký tự cấm Windows, ép tệp nằm gọn trong `downloads/`.

9. **Tại sao không lưu socket vào `chat_socks` ngay ở khung `IDENT`?**
   > *Trả lời:* Vì kết nối `FILE` cũng gửi `IDENT` đầu tiên; nếu lưu ngay ở `IDENT` sẽ ghi đè mất socket chat đang mở!

10. **Có 10 người chat đồng thời thì có bao nhiêu luồng TCP?**
    > *Trả lời:* `1` luồng `tcp-acceptor` + `10` luồng `_receiver` (mô hình 1 luồng/kết nối theo cập nhật 09/11/2026) + `1` luồng `_file_worker` cho mỗi lần truyền tệp đang chạy.

11. **Kiểm thử bằng `netcat` gửi `MSG|5|hello\nBYE|\n` không có `IDENT` có chạy không?**
    > *Trả lời:* Có — `read_type()` (`L100`) bỏ qua `\r\n` lẻ và `ensure_id()` (`L232`) tự nhận diện dự phòng theo IP nguồn.

12. **Mô tả TCP Three-Way Handshake trên Wireshark khi `/chat Minh`?**
    > *Trả lời:* (1) `[SYN]` từ Client mở kết nối tới cổng `5000`; (2) `[SYN, ACK]` từ Server chấp nhận; (3) `[ACK]` hoàn tất bắt tay, sau đó là `[PSH, ACK]` mang khung `IDENT|...|MSG|...`.

---

## 6. Bài tập tự kiểm tra (15 phút trước khi demo)
1. Chạy bộ test giao thức & tích hợp: `py -m unittest tests/test_protocol.py tests/test_integration.py -v`
2. Tạo tệp 30 MB (`fsutil file createnew test_30mb.bin 31457280`) gửi thử giữa 2 cửa sổ và nhắn tin liên tục trong lúc thanh tiến độ đang chạy.
3. Mở Wireshark lọc `tcp.port == 5000` → chuột phải **Follow → TCP Stream** xem trực tiếp khung `IDENT`/`MSG`/`BYE`.
