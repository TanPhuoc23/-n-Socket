# TÀI LIỆU HỌC & ÔN VẤN ĐÁP — THÀNH VIÊN 2: MẢNG TCP
*(Đóng khung Framing, Trò chuyện đa đối tác, Chat nhóm & Truyền tệp song song)*

---

## 1. Phạm vi đảm nhiệm trong đồ án & Thang điểm liên quan

Bạn phụ trách toàn bộ tệp **`tcp.py`** (bản chính `code/tcp.py` 540 dòng, bản có chú thích 591 dòng — 100% thư viện chuẩn `socket` + `threading`):
- **Trò chuyện TCP** (gửi/nhận bất cứ lúc nào, đa đối tác, tin chưa đọc + chat nhóm): **20%**.
- **Truyền tệp có thanh tiến độ, lưu đúng `downloads/`, xác nhận lưu tệp & không chặn chat**: **15%**.
- **Thiết kế giao thức và đóng khung thông điệp (`StreamReader`, `wait_file_ack`)**: **10%**.
- **Xử lý lỗi kết nối, xóa tệp `.part` cả khi đứt mạng lẫn `/quit`, chống chiếm trùng cổng trên Windows**: **~10%**.
- **Ảnh chụp Wireshark #2: TCP Three-Way Handshake (`SYN`, `SYN-ACK`, `ACK`)** + `Follow TCP Stream`.

---

## 2. Bản đồ tệp & số dòng code cần nắm chắc
*(Đọc trực tiếp trong `D:\Python\Bản có comment\code có comment\`)*

| Tệp nguồn | Vị trí cần đọc kỹ | Nội dung chính |
|---|---|---|
| `code có comment/tcp.py` | **Toàn bộ tệp (`L1–L591`)** | **`wait_file_ack` (`L48`)**, `safe_filename` (`L69`), `fmt_size` (`L76`), `progress_bar` (`L88`), **lớp `StreamReader` (`L95–L173`: `_fill`, `read_type`, `read_field`, `read_exact`, `stream_exact`)**, và **lớp `TcpService` (`L175–L591`: `start` có `SO_EXCLUSIVEADDRUSE`, `stop` dọn `_file_receivers`, `_acceptor`, `_receiver`, `_recv_file`, `_ensure_socket`, `open_chat`, `send_msg`, `send_group_msg`, `leave_chat`, `send_file`, `_file_worker`)**. |
| `code có comment/console.py` | `L82–L92, L118–L120` | Các cấu trúc `chat_socks`, `unread`, `group_unread`, `partner`, `group` và `send_lock()` trong `SharedState`. |
| `docs/HUONG_DAN_WIRESHARK.md` & `docs/HUONG_DAN_CHAY_THU_VA_CHUP_ANH.md` | Mục 3–4 (Wireshark) & Ảnh 2–5 (Chạy thử) | Cách thực hành bắt gói TCP 3-Way Handshake, `Follow TCP Stream` và chạy thử chat đa đối tác, chat nhóm, truyền tệp song song. |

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
    M-->>Q: FILE_ACK|OK| (wait_file_ack() xác nhận đủ rồi mới báo Hoàn tất!)
```

### 3 luồng TCP theo đúng mô hình mục 5.1 (cập nhật 09/11/2026):
1. **`tcp-acceptor` (`_acceptor`, `L252`):** Gọi `accept()` liên tục, mỗi kết nối mới tạo 1 luồng `_receiver` riêng.
2. **`tcp-recv` (`_receiver`, `L264`, 1 luồng/kết nối):** Dùng `StreamReader` đọc tuần tự `IDENT`, `MSG`, `GMSG`, `FILE`, `BYE`, `FILE_ACK`.
3. **`file-sender` (`_file_worker`, `L566`, 1 luồng/lần `/send`):** Mở **kết nối TCP riêng**, gửi `IDENT` + `FILE` theo từng khối `64 KB`, gọi `wait_file_ack()` kiểm tra đủ `FILE_ACK|OK|` rồi mới báo hoàn tất.

---

## 4. 10 kỹ thuật cốt lõi bạn BẮT BUỘC phải hiểu rõ

1. **Đóng khung TCP & lớp `StreamReader` (`tcp.py:L95-L173`):**
   - TCP là **luồng byte**, không giữ ranh giới `sendall()`: 2 tin có thể gộp chung (`b"MSG|5|HelloMSG|3|Bye"`) hoặc 1 tin bị cắt nhỏ qua nhiều lần `recv()`.
   - `self.buf = bytearray()` giữ phần byte dư cho khung sau.
   - `read_type()` (`L122`) bỏ qua `\r\n` lẻ (hỗ trợ test `netcat`).
   - `read_field()` (`L135`) lặp `recv()` đến khi gặp `|`.
   - `read_exact(n)` (`L150`) và `stream_exact(n, on_chunk)` (`L156`) lặp `while rem > 0: recv(min(65536, rem))` đọc **chính xác `n` byte** (không nạp cả tệp lớn vào RAM).
2. **Tính độ dài theo BYTE UTF-8 (`tcp.py:L483, L499`):**
   - `payload = text.encode("utf-8")` rồi mới lấy `len(payload)` -> tiếng Việt có dấu (2–3 byte/ký tự) và tin nhắn có chứa ký tự `|` truyền chính xác 100%.
3. **2 chế độ chờ trong `_fill()` (`tcp.py:L108`):**
   - `wait_idle=True`: đang rảnh giữa 2 tin -> timeout 1s chỉ để kiểm tra `stop_event`, không bao giờ ngắt kết nối khi hai bên im lặng lâu.
   - `wait_idle=False`: đang nhận dở khung/tệp -> quá `30s` (`FILE_TIMEOUT`) không có thêm byte thì ném `TimeoutError`.
4. **Chống chiếm trùng cổng trên Windows bằng `SO_EXCLUSIVEADDRUSE` (`tcp.py:L206-L212`):**
   - Trên Windows (`os.name == "nt"`), nếu dùng `SO_REUSEADDR` ở socket TCP server thì 2 tiến trình có thể bind trùng cổng `5000` mà không báo lỗi. Dùng `SO_EXCLUSIVEADDRUSE` buộc mỗi tiến trình chiếm độc quyền 1 cổng TCP riêng (khi `auto_port=True` sẽ tự nhảy sang `5001`, `5002`...).
5. **Tách riêng socket truyền tệp không chặn chat (`tcp.py:L547-L591`):**
   - Mỗi lần `/send` tạo luồng `_file_worker` mở socket TCP riêng -> tránh nghẽn đầu hàng (*Head-of-Line Blocking*) trên socket chat.
6. **Xác nhận lưu tệp chặt chẽ bằng `wait_file_ack()` (`tcp.py:L48-L66, L586`):**
   - Bên gửi chỉ báo *"Hoàn tất"* sau khi nhận đủ từng byte của `b"FILE_ACK|OK|"` trong vòng 5 giây. Nếu bên nhận không lưu được đĩa (`PermissionError`) hoặc ngắt kết nối sớm, bên gửi sẽ báo thất bại rõ ràng thay vì báo thành công giả!
7. **Ghi tệp tạm `.part`, xóa khi đứt mạng lẫn khi `/quit` & chống Path Traversal (`tcp.py:L69, L224-L250, L345-L355, L398-L434`):**
   - `safe_filename()` loại bỏ `../../`, ổ đĩa Windows và ký tự cấm `<>:"/\|?*`.
   - Ghi vào `downloads/.<tên>.<uuid>.part`; đủ 100% mới `os.replace()` sang tên thật (tự thêm `(1)`, `(2)` nếu trùng dưới `_file_lock` `L419`).
   - Lỗi giữa chừng -> khối `except` (`L432`) lập tức `os.remove(part)` xóa tệp dở!
   - Khi người dùng gõ `/quit` đúng lúc đang nhận tệp: `stop()` (`L224`) đóng ngay socket của các luồng trong `_file_receivers` rồi nhả `state.lock` và `join()` để chắc chắn `.part` bị xóa sạch trước khi tiến trình tắt!
8. **Khung `IDENT` và tái sử dụng socket 2 chiều (`tcp.py:L288, L436`):**
   - `IDENT|<tên>|<cổng_tcp>|` giúp định danh đúng khi nhiều cửa sổ cùng IP `127.0.0.1`.
   - Chưa đăng ký `chat_socks` ở `IDENT` (chỉ đăng ký ở `MSG`/`GMSG`) để kết nối `FILE` không ghi đè socket chat!
   - `_ensure_socket()` (`L436`) tái sử dụng socket có sẵn khi bên kia nhắn trước rồi mình mới `/chat`.
9. **Khóa `send_lock` và tập `_local_closed` (`tcp.py:L186, L485`):**
   - `state.send_lock(pk)` chống 2 luồng cùng gọi `sendall()` xen byte lên 1 socket.
   - `_local_closed` đánh dấu socket do ta tự đóng (`/leave`, `/quit`) để `_receiver` không in nhầm `"Mất kết nối"`.
10. **Chat nhóm P2P Mesh Fan-out (`tcp.py:L497-L526` & `L555-L563`):**
    - Nhắn nhóm: gửi khung `GMSG|<nhóm>|<len>|<utf-8>` tới từng thành viên trực tuyến (tự retry 1 lần nếu socket cũ vừa đóng).
    - Gửi tệp nhóm: tạo 1 luồng `_file_worker` song song cho mỗi thành viên trong nhóm.

---

## 5. Bộ 14 câu hỏi vấn đáp chuyên sâu (Mảng TCP) & Đáp án mẫu

1. **TCP đã truyền tin cậy rồi sao vẫn cần đóng khung (Framing)?**
   > *Trả lời:* TCP là luồng byte không ranh giới: 1 tin có thể bị cắt qua nhiều lần `recv()` (*partial read*) hoặc 2 tin dính chung trong 1 lần `recv()` (*coalescing*). Nhờ gửi độ dài byte trước (`MSG|<len>|`) và lặp `recv()` đủ `len` byte, ta tách chuẩn xác từng khung.

2. **Chỉ chỗ xử lý `partial recv` trong code?**
   > *Trả lời:* Lớp `StreamReader` (`tcp.py:L95`), đặc biệt vòng `while rem > 0:` trong `stream_exact()` (`L156`) và `read_exact()` (`L150`), và vòng lặp đọc từng byte trong `wait_file_ack()` (`L48`).

3. **Tin nhắn chứa ký tự `|` (vd `"A | B"`) có làm hỏng giao thức không?**
   > *Trả lời:* Không, vì chỉ 2 trường header dùng `read_field()` tìm `|`, còn nội dung tin nhắn đọc theo đúng số byte `read_exact(size)`.

4. **Khác nhau giữa `sock.send()` và `sock.sendall()`?**
   > *Trả lời:* `send()` có thể chỉ gửi 1 phần mảng byte khi buffer HĐH đầy; `sendall()` tự lặp gửi hết toàn bộ dữ liệu hoặc báo lỗi.

5. **Tại sao trên Windows lại dùng `SO_EXCLUSIVEADDRUSE` ở TCP server thay vì `SO_REUSEADDR`?**
   > *Trả lời:* Trong `start()` (`tcp.py:L207`), trên Windows `SO_REUSEADDR` ở TCP cho phép hai tiến trình cùng bind chung cổng `5000`, phá hỏng tính năng tự đổi cổng `5000 → 5001` khi chạy nhiều bản cùng máy. `SO_EXCLUSIVEADDRUSE` đảm bảo cổng đang bận sẽ ném `OSError` để vòng lặp dò đúng cổng rảnh tiếp theo.

6. **Tại sao đang gửi tệp 50 MB mà vẫn chat bình thường?**
   > *Trả lời:* `send_file()` (`tcp.py:L547`) tạo luồng `_file_worker` (`L566`) mở 1 kết nối TCP hoàn toàn riêng biệt với socket chat.

7. **Làm sao bên gửi biết chắc bên nhận đã lưu tệp xong chứ không bị lỗi ổ cứng ở giây cuối?**
   > *Trả lời:* Sau khi đẩy xong byte tệp, `_file_worker()` gọi `wait_file_ack(sock)` (`tcp.py:L48, L586`) chờ nhận đủ `FILE_ACK|OK|` trong 5 giây — bên nhận chỉ gửi gói này sau khi `os.replace(part, dest)` thành công (`L424`).

8. **Đang nhận tệp đến 40% thì rớt mạng hoặc người nhận gõ `/quit`, tệp trên máy nhận ra sao?**
   > *Trả lời:* `_recv_file()` (`tcp.py:L398`) ghi vào tệp `.part`; nếu rớt mạng, `stream_exact()` ném `EOFError`/`TimeoutError` và khối `except` (`L432`) gọi `os.remove(part)`. Nếu người nhận gõ `/quit`, `stop()` (`L224`) đóng socket nhận tệp và `join()` các luồng `_file_receivers` để đợi chúng xóa sạch `.part` rồi mới thoát tiến trình.

9. **Nhận 2 tệp cùng tên `slides.pdf` hoặc tệp rỗng `0 byte` thì sao?**
   > *Trả lời:* Tự đổi tên thành `slides (1).pdf` dưới `_file_lock` (`L419`); với `0 byte`, `stream_exact(0)` kết thúc ngay và `progress_bar(0, 0)` trả `100%` không chia cho 0.

10. **Chống tên tệp độc hại `../../evil.bat` ở đâu?**
    > *Trả lời:* Hàm `safe_filename()` (`tcp.py:L69`) tách basename theo cả `/` và `\`, lọc ký tự cấm Windows, ép tệp nằm gọn trong `downloads/`.

11. **Tại sao không lưu socket vào `chat_socks` ngay ở khung `IDENT`?**
    > *Trả lời:* Vì kết nối `FILE` cũng gửi `IDENT` đầu tiên; nếu lưu ngay ở `IDENT` sẽ ghi đè mất socket chat đang mở!

12. **Có 10 người chat đồng thời thì có bao nhiêu luồng TCP?**
    > *Trả lời:* `1` luồng `tcp-acceptor` + `10` luồng `_receiver` (mô hình 1 luồng/kết nối theo cập nhật 09/11/2026) + `1` luồng `_file_worker` cho mỗi lần truyền tệp đang chạy.

13. **Kiểm thử bằng `netcat` gửi `MSG|5|hello\nBYE|\n` không có `IDENT` có chạy không?**
    > *Trả lời:* Có — `read_type()` (`L122`) bỏ qua `\r\n` lẻ và `ensure_id()` (`L271`) tự nhận diện dự phòng theo IP nguồn.

14. **Mô tả TCP Three-Way Handshake trên Wireshark khi `/chat`?**
    > *Trả lời:* Trên Ảnh 2 (`docs/images/wireshark_2_tcp_handshake.png`, lọc `tcp.port == 5000`): (1) gói `12421` `[SYN] Seq=0` từ Phong (`172.16.2.221:56034`) tới Phước (`172.16.3.28:5000`); (2) gói `12422` `[SYN, ACK] Seq=0 Ack=1` từ Phước chấp nhận; (3) gói `12423` `[ACK] Seq=1 Ack=1` hoàn tất bắt tay; ngay sau đó gói `12424` `[PSH, ACK] Len=17` đẩy khung `IDENT|Phong|5000|` và gói `12431` xác nhận `Ack=18`. Trên Ảnh 3 (`docs/images/wireshark_3_tcp_stream.png`), `Follow TCP Stream` hiện rõ luồng 2 chiều `IDENT|Phong|5000|MSG|29|...` (cam, `53 bytes`) và `MSG|26|...` (xanh dương, `33 bytes`, tổng `86 bytes`).

---

## 6. Bài tập tự kiểm tra (15 phút trước khi demo)
1. Tạo tệp 30 MB (`fsutil file createnew test_30mb.bin 31457280`), gửi thử giữa 2 máy (hoặc 2 cửa sổ `py code/lanchat.py ...`) và nhắn tin liên tục trong lúc thanh tiến độ đang chạy, sau đó đối chiếu dung lượng trong `downloads/`.
2. Thử gửi tệp lần thứ 2 cùng tên để kiểm tra tự đổi tên `test_30mb (1).bin`, và thử tắt ngang cửa sổ bên gửi lúc đang truyền 30% để kiểm tra máy nhận báo lỗi và xóa sạch tệp `.part`.
3. Kiểm tra lại Ảnh 2 & 3 Wireshark (`tcp.port == 5000` và **Follow → TCP Stream**) trong `docs/HUONG_DAN_WIRESHARK.md` cùng kịch bản Ảnh 2–5 trong `docs/HUONG_DAN_CHAY_THU_VA_CHUP_ANH.md`.
