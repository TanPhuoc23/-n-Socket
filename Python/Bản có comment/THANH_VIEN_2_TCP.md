# TÀI LIỆU HỌC & ÔN VẤN ĐÁP — THÀNH VIÊN 2: MẢNG TCP
*(Đóng khung Framing, Trò chuyện đa đối tác, Chat nhóm & Truyền tệp song song)*

---

## 1. Phạm vi đảm nhiệm trong đồ án & Thang điểm liên quan

Bạn phụ trách mảng kỹ thuật có **trọng số điểm lớn nhất** của đồ án (~55% tổng điểm):
- **Trò chuyện TCP** (gửi/nhận bất cứ lúc nào, đa đối tác, tin chưa đọc + chat nhóm): **20%**.
- **Truyền tệp có thanh tiến độ, lưu đúng `downloads/`, không chặn chat**: **15%**.
- **Thiết kế giao thức và đóng khung thông điệp (`BufferedSocketReader`)**: **10%**.
- **Xử lý lỗi mạng & xóa tệp nhận dở (`.part`)**: **~10%**.
- **Ảnh chụp Wireshark #2: TCP Three-Way Handshake (`SYN`, `SYN-ACK`, `ACK`)** + `Follow TCP Stream`.

---

## 2. Bản đồ tệp & số dòng code cần nắm chắc
*(Đọc trực tiếp trong thư mục `D:\Python\bản có comment\`)*

| Tệp nguồn | Vị trí cần đọc kỹ | Nội dung chính |
|---|---|---|
| `lanchat_pkg/protocol.py` | `L59–L155` & `L255–L495` | `ProtocolError`, `IncompleteReadError`, `sanitize_filename` (`L104`), `encode_ident` (`L255`), `encode_msg` (`L267`), `encode_group_msg` (`L282`), `encode_file_header` (`L294`), `encode_file_ack` (`L307`), `encode_bye` (`L313`), và **toàn bộ lớp `BufferedSocketReader` (`L322–L495`)**. |
| `lanchat_pkg/transport.py` | **Toàn bộ tệp (`L75–L850`)** | `start` (`L111`), `_bind_server_socket` (`L138`), `stop` (`L156`), `_acceptor_loop` (`L228`), `_receiver_loop` (`L251`), `_allocate_destination_path` (`L449`), `_receive_file` (`L459`), `_ensure_peer_chat_socket` (`L538`), `open_chat` (`L575`), `send_group_message` (`L585`), `send_chat_message` (`L632`), `leave_chat` (`L672`), `start_file_send` (`L696`), `_file_sender_worker` (`L778`). |
| `lanchat_pkg/state.py` | `L400–L455` & `L574–L645` | `record_incoming_message`, `record_incoming_group_message`, `get_send_lock`, `register_chat_socket`, `unregister_chat_socket`, `pop_all_chat_sockets`. |
| `tests/test_protocol.py` & `tests/test_integration.py` | Toàn bộ (ở thư mục gốc) | Cách kiểm thử phân mảnh 1 byte/lần, gửi tệp 2 MB song song với chat, xóa tệp `.part` khi ngắt giữa chừng. |

---

## 2.5. Giải thích các thuật ngữ khó bằng ví dụ đời thường (Đọc 1 lần là hiểu ngay!)

| Thuật ngữ trong code / đề bài | Hiểu nôm na ngoài đời thực |
|---|---|
| **TCP 3-Way Handshake (`SYN`, `SYN-ACK`, `ACK`)** | Giống **gọi điện thoại 3 câu chào**: *"Alo nghe không?"* (`SYN`) → *"Nghe rõ, nói đi!"* (`SYN-ACK`) → *"Ok bắt đầu nói nhé!"* (`ACK`). Xong 3 bước mới gửi tin. |
| **Luồng byte (Byte Stream) & Framing (Đóng khung)** | TCP giống **ống nước chảy liên tục không có vạch ngăn**. Đổ 2 cốc `"Hello"` và `"Bye"` vào ống thì đầu kia nó chảy dính liền thành `"HelloBye"`, hoặc chảy nhỏ giọt từng tý (`"He"` rồi `"llo"`). **Đóng khung** là dán nhãn ghi rõ độ dài phía trước: `MSG\|5\|Hello` — đầu kia cứ hứng đúng đủ **5 giọt (byte)** là ngắt đúng 1 tin! |
| **`partial recv` (Nhận thiếu dữ liệu)** | Bạn đòi hứng 100 giọt nước nhưng vòi mới nhỏ ra 30 giọt. Không được dừng vội mà phải **đưa cốc hứng lặp đi lặp lại** cho đến khi đủ đúng 100 giọt mới thôi. |
| **Tại sao tính độ dài theo Byte UTF-8?** | Chữ tiếng Anh `"a"` tốn 1 ô nhớ (1 byte), nhưng chữ tiếng Việt `"ệ"` tốn tới **3 byte**. Ống TCP chỉ đếm theo byte nên phải đổi chữ sang byte trước rồi mới đếm! |
| **Head-of-Line Blocking (Tách socket gửi tệp)** | Trên đường 1 làn xe, nếu có **xe container 50 tấn (tệp 50 MB)** chạy phía trước thì **xe máy (tin nhắn chat)** đằng sau bị kẹt cứng. Ta mở riêng **làn đường thứ 2 (kết nối TCP riêng)** cho xe container chạy -> chat vẫn mượt mà song song! |
| **Ghi tệp tạm `.part` rồi xóa khi lỗi** | Giống **vẽ trên giấy nháp**: đang tải tệp dở 40% mà đứt mạng thì **xé bỏ tờ nháp** ngay, không để tệp hỏng nằm lẫn trong thư mục `downloads/`. Đủ 100% mới đổi sang tên thật! |
| **Path Traversal (`../../evil.exe`)** | Mánh lới kẻ xấu đặt tên tệp chứa `../` để nhảy ra ngoài thư mục `downloads/` ghi đè tệp hệ thống. Hàm `sanitize_filename()` cắt sạch đường dẫn, chỉ giữ đúng cái tên tệp cuối cùng. |
| **Khung `IDENT`** | Giống **câu xưng danh khi nhấc máy gọi điện**: *"Alo, Quân ở cổng 5000 đây!"* để đầu kia nhận ra đúng người (đặc biệt khi chạy 2 cửa sổ trên cùng 1 IP máy tính). |
| **Chat nhóm `Mesh Fan-out`** | Không cần tổng đài trung tâm: khi bạn nhắn vào nhóm 3 người, máy bạn tự **gửi bản sao tin nhắn đó tới từng người còn lại trong nhóm** qua TCP. |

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
    Note over M: tcp-acceptor nhận kết nối -> tạo luồng tcp-recv riêng<br/>Lưu socket vào chat_sockets[Quan] để tái sử dụng!
    M->>Q: MSG|12|Chào Quân! (gửi ngược lại trên CHÍNH socket đó)

    Note over Q,M: 2. TRUYỀN TỆP SONG SONG (Socket File riêng biệt)
    Q->>M: Luồng File sender mở KẾT NỐI TCP MỚI ([SYN] -> [SYN,ACK] -> [ACK])
    Q->>M: IDENT|Quan|5000| + FILE|slides.pdf|2516582|<từng khối 64 KB...>
    Q->>M: [Trên Socket Chat cũ] MSG|21|Mình đang gửi slide!
    M->>Q: [Trên Socket Chat cũ] MSG|16|Ok đang nhận nè!
    Note over M: Ghi vào .slides.pdf.xxxx.part -> đủ 100% mới os.replace()
    M-->>Q: FILE_ACK|OK| (rồi đóng Socket File, Socket Chat vẫn mở)
```

### 3 luồng TCP theo đúng mô hình mục 5.1 (cập nhật 09/11/2026):
1. **`tcp-acceptor` (`_acceptor_loop`, 1 luồng):** Gọi `server_sock.accept()` liên tục. Mỗi khi có kết nối mới tới (dù là chat hay nhận tệp), lập tức tạo 1 luồng `tcp-recv` riêng để phục vụ và quay lại `accept()` ngay cho người tiếp theo.
2. **`tcp-recv` (`_receiver_loop`, 1 luồng cho mỗi kết nối TCP):** Dùng `BufferedSocketReader` đọc từng khung nối tiếp nhau.
   - Đọc `IDENT` -> biết ai kết nối tới (`peer_key`).
   - Nếu thấy `MSG` hoặc `GMSG` -> kết nối này là **kết nối trò chuyện**, lưu vào `chat_sockets[peer_key]`, in ra màn hình (nếu đúng đối tác/nhóm đang mở) hoặc đưa vào hàng đợi tin chưa đọc.
   - Nếu thấy `FILE` -> gọi `_receive_file()` ghi luồng `64 KB` vào tệp `.part`, hoàn tất thì đổi tên vào `downloads/`, trả `FILE_ACK|OK|` và đóng kết nối truyền tệp đó.
   - Nếu thấy `BYE` -> đóng kết nối sạch và quay lại dấu nhắc chính.
3. **`file-sender` (`_file_sender_worker`, 1 luồng cho mỗi lần `/send`):** Mở **kết nối TCP riêng**, gửi `IDENT` + `FILE|<tên>|<size>|` + đọc file từng khối `64 KB` gọi `sendall()`, cập nhật thanh tiến độ, chờ `FILE_ACK|OK|`, rồi đóng socket.

---

## 4. 8 kỹ thuật cốt lõi bạn BẮT BUỘC phải hiểu rõ

1. **Tại sao TCP cần Framing và `BufferedSocketReader` hoạt động thế nào (`protocol.py:L322-L495`)?**
   - TCP là **luồng byte liên tục**, KHÔNG có ranh giới giữa các lần `sendall()`.
   - Ví dụ 2 tin gửi liên tiếp có thể tới trong 1 lần `recv()` là `b"MSG|5|HelloMSG|3|Bye"`, hoặc 1 tin dài có thể bị cắt làm 10 lần `recv()` nhỏ.
   - `BufferedSocketReader` giữ 1 `self._buf = bytearray()`:
     - `read_frame_type()`: bỏ qua `\r\n` lẻ (để tương thích kiểm thử bằng `netcat`), đọc tới dấu `|` đầu tiên lấy tên khung (`MSG`, `GMSG`, `FILE`, `IDENT`, `BYE`).
     - `read_until(b"|")`: tìm `|` trong `_buf`; nếu chưa có thì lặp `recv()` nối thêm vào `_buf`.
     - `read_exact(n)`: lấy trước từ `_buf`, sau đó lặp `while remaining > 0: recv(min(65536, remaining))` cho tới khi đủ chính xác `n` byte; mọi byte dư của khung sau vẫn còn nguyên trong `_buf`!
     - `stream_exact(n, on_chunk)`: giống `read_exact` nhưng mỗi khối `64 KB` gọi ngay `on_chunk(chunk)` ghi ra ổ đĩa -> gửi tệp 2 GB chỉ tốn ~64 KB RAM!

2. **Độ dài `MSG` tính theo BYTE UTF-8, KHÔNG tính theo ký tự (`protocol.py:L267`):**
   - `len("Xin chào")` = 8 ký tự, nhưng `len("Xin chào".encode("utf-8"))` = **9 byte** (vì `à` tốn 2 byte).
   - Luôn encode UTF-8 trước rồi mới đo `len(payload)` -> tuyệt đối không cắt lệch tiếng Việt có dấu, và nội dung tin nhắn có chứa ký tự `|` vẫn truyền đúng 100%!

3. **Tại sao tách 2 chế độ chờ `wait_indefinitely` trong `_fill()` (`protocol.py:L352`)?**
   - Khi đang rảnh giữa 2 tin nhắn (`wait_indefinitely=True`): socket có `settimeout(1.0)` chỉ để kiểm tra `_stop_event` khi `/quit`; hai người im lặng 1 tiếng vẫn giữ kết nối bình thường.
   - Khi đang đọc DỞ một khung `MSG`/`FILE` (`wait_indefinitely=False`): nếu quá `30 giây` (`FILE_TRANSFER_TIMEOUT`) không có thêm byte nào -> ném `TimeoutError` để không treo luồng mãi mãi!

4. **Tách riêng socket truyền tệp để KHÔNG CHẶN CHAT (`transport.py:L696-L850`):**
   - Nếu nhét 50 MB byte của tệp vào chung socket TCP chat, toàn bộ khung `MSG` sẽ phải xếp hàng đợi sau 50 MB đó (*Head-of-Line Blocking*) -> vi phạm mục 3.4!
   - Mở socket TCP riêng trong luồng `File sender` giúp gửi tệp và chat diễn ra hoàn toàn đồng thời.

5. **Ghi tệp tạm `.part` + Xóa khi gián đoạn + Chống Path Traversal (`transport.py:L459-L530`, `protocol.py:L104`):**
   - `sanitize_filename()` cắt bỏ `../../` hoặc ổ đĩa `C:\...` và lọc ký tự cấm `<>:"/\|?*`.
   - Ghi dữ liệu vào `downloads/.<tên>.<uuid>.part`.
   - Đủ 100% byte mới dùng `os.replace(part_path, final_path)` (đặt tên `slides (1).pdf` nếu trùng tên để không ghi đè).
   - Nếu đứt mạng giữa chừng (`IncompleteReadError` / `TimeoutError` / `OSError`) -> khối `except` lập tức `os.remove(part_path)` xóa sạch tệp rác nhận dở (mục 5.3).

6. **Khung `IDENT` và cơ chế tái sử dụng kết nối TCP 2 chiều (`transport.py:L294` & `L538`):**
   - Khi A kết nối tới B, cổng nguồn của A là cổng ngẫu nhiên (vd `54321`), không phải `5000`. Khung `IDENT|Quan|5000|` ở đầu phiên giúp B ánh xạ đúng sang `peer_key` trong bảng UDP (đặc biệt khi test 2 bản cùng máy).
   - Không đăng ký vào `chat_sockets` ngay ở `IDENT` (vì có thể là socket truyền tệp `FILE`!); chỉ đăng ký khi thấy `MSG`/`GMSG` -> tránh socket truyền tệp ghi đè làm mất socket chat!
   - Khi B gõ `/chat Quan`, `_ensure_peer_chat_socket()` thấy đã có sẵn socket trong `chat_sockets[Quan]` -> tái sử dụng luôn cho chiều gửi từ B về A!

7. **Bảo vệ ghi socket bằng `send_locks` và tránh báo lỗi giả bằng `_locally_closed`:**
   - `state.get_send_lock(peer_key)` khóa khi gọi `sock.sendall()`, đảm bảo khung `MSG` và `BYE` không bao giờ ghi xen byte lên cùng socket.
   - Khi chính ta chủ động gọi `/leave` hoặc `/quit`, đánh dấu `id(sock)` vào `self._locally_closed` để luồng `tcp-recv` đang đọc socket đó không in nhầm thông báo `"Mất kết nối"`.

8. **Chat nhóm P2P theo mô hình Mesh Fan-out (`transport.py:L585-L630` & `L730-L765`):**
   - Tin nhắn nhóm: lấy danh sách thành viên trực tuyến từ `state.get_group_members(group)`, lặp gửi `GMSG|<nhóm>|<len>|<utf-8>` qua TCP tới từng người (nếu 1 người lỗi vẫn gửi tiếp cho các người còn lại, tự retry 1 lần nếu socket cũ vừa đóng).
   - Gửi tệp cho nhóm: tạo 1 luồng `File sender` song song cho mỗi thành viên trực tuyến trong nhóm.

---

## 4.5. Đọc code thật kèm `# comment` siêu dễ hiểu từng dòng

### Đoạn A: Hứng đúng đủ số byte của 1 tin nhắn — xử lý `partial recv` (`protocol.py:L429-L460`)
```python
def read_exact(self, num_bytes: int) -> bytes:
    # Ta cần lấy CHÍNH XÁC `num_bytes` byte (ví dụ 14 byte của câu "Chào Minh nhé!")
    chunks = []            # Chiếc xô đựng từng mảnh dữ liệu nhận được
    remaining = num_bytes  # Số byte còn thiếu cần phải hứng thêm

    # Bước 1: Kiểm tra xem trong "kho dự trữ" (_buf) từ lần đọc trước còn byte dư nào không
    if self._buf:
        take = min(len(self._buf), remaining)  # Chỉ lấy tối đa đúng phần mình đang cần
        chunks.append(bytes(self._buf[:take])) # Đổ phần lấy được vào xô
        del self._buf[:take]                   # Xóa phần đã lấy khỏi kho (phần dư giữ lại cho tin sau!)
        remaining -= take                      # Trừ bớt số byte còn thiếu

    # Bước 2: Nếu vẫn còn thiếu -> cứ lặp gọi recv() cho đến khi remaining về 0
    while remaining > 0:
        # Chỉ xin nhận đúng tối đa `remaining` byte để không lấn sang tin nhắn sau
        chunk = self._fill(min(FILE_CHUNK_SIZE, remaining), wait_indefinitely=False)
        if not chunk:
            # Đầu kia ngắt kết nối giữa chừng khi nước chưa chảy đủ -> báo lỗi ngay!
            raise IncompleteReadError(f"Mất kết nối khi còn thiếu {remaining} byte.")
        chunks.append(chunk)
        remaining -= len(chunk)

    # Ghép tất cả các mảnh nhỏ lại thành đúng 1 tin nhắn hoàn chỉnh
    return b"".join(chunks)
```

### Đoạn B: Nhận tệp vào file nháp `.part` và xóa sạch nếu rớt mạng (`transport.py:L459-L528`)
```python
# 1. Làm sạch tên tệp (ví dụ "../../hack.exe" -> chỉ còn "hack.exe")
safe_name = sanitize_filename(raw_filename)

# 2. Tạo tên tệp nháp tạm thời (có đuôi .part) nằm trong thư mục downloads/
part_path = os.path.join(self.downloads_dir, f".{safe_name}.{uuid.uuid4().hex[:8]}.part")

try:
    # Mở tệp nháp để ghi từng khối 64 KB (không nạp cả tệp lớn vào RAM)
    with open(part_path, "wb") as fp:
        def on_chunk(chunk: bytes) -> None:
            fp.write(chunk)          # Nhận được khối 64 KB nào là ghi thẳng xuống ổ đĩa luôn
            # ... cộng dồn số byte đã nhận và in thanh tiến độ [#####-----] XX% ...

        # Lặp nhận cho tới khi đủ ĐÚNG 100% `file_size` byte
        reader.stream_exact(file_size, on_chunk)

    # 3. Đã nhận đủ 100% -> chọn tên không bị trùng (vd "slides (1).pdf") rồi đổi tên tệp nháp thành tệp thật!
    with self._file_save_lock:
        final_path = self._allocate_destination_path(safe_name)
        os.replace(part_path, final_path)

    # 4. Nhắn ngược lại cho bên gửi: "Tôi đã lưu tệp xong xuôi rồi nhé!"
    sock.sendall(encode_file_ack("OK"))
except Exception as exc:
    # 5. Nếu đang tải mà rớt mạng/lỗi -> XÓA NGAY tệp nháp .part để không để rác hỏng!
    if os.path.exists(part_path):
        os.remove(part_path)
    self.output(f"[!] Nhận tệp bị gián đoạn. Đã xóa tệp nhận dở.")
    raise
```

### Đoạn C: Gửi tệp trong luồng riêng + đường ống TCP riêng để không chặn chat (`transport.py:L778-L845`)
```python
# Tạo 1 đường ống TCP MỚI HOÀN TOÀN (không đụng gì vào đường ống chat đang mở!)
sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.connect((peer.ip, peer.tcp_port))

# Xưng danh + gửi nhãn thông báo tên tệp và kích thước tệp trước
sock.sendall(encode_ident(self.state.my_name, self.state.my_tcp_port))
sock.sendall(encode_file_header(filename, file_size))

# Mở tệp trên máy mình, đọc từng mẩu 64 KB gửi đi dần dần
with open(filepath, "rb") as fp:
    while True:
        chunk = fp.read(65536)  # Đọc 64 KB mỗi vòng
        if not chunk:
            break               # Hết tệp thì dừng vòng lặp
        sock.sendall(chunk)     # Gửi hết trọn 64 KB này sang máy bạn
        # ... cập nhật phần trăm [#####-----] XX% ...
```

---

## 5. Bộ 12 câu hỏi vấn đáp chuyên sâu (Mảng TCP) & Đáp án mẫu

1. **TCP đã đảm bảo gửi đủ, đúng thứ tự rồi — tại sao vẫn phải tự thiết kế cơ chế đóng khung (Framing)?**
   > *Trả lời:* TCP đảm bảo thứ tự ở mức **luồng byte (byte stream)**, không bảo toàn ranh giới từng lần `send()`. Một tin nhắn có thể bị cắt nhỏ qua nhiều lần `recv()` (*partial read*), hoặc 2 tin nhắn có thể dính chung trong 1 lần `recv()` (*coalescing*). Vì vậy phải gửi độ dài byte trước (`MSG|<len>|...`) và lặp `recv()` đúng bằng độ dài đó.

2. **Chỉ cho thầy chỗ nào trong code xử lý `partial recv`?**
   > *Trả lời:* Mở `lanchat_pkg/protocol.py` lớp `BufferedSocketReader` (`L322`), cụ thể là vòng `while remaining > 0:` trong `read_exact()` (`L429`) cho tin nhắn và `stream_exact()` (`L463`) cho tệp tin.

3. **Nếu tin nhắn người dùng gõ có chứa ký tự `|` (ví dụ `"A | B | C"`) thì giao thức có bị lỗi không?**
   > *Trả lời:* Hoàn toàn không lỗi! Vì bên nhận chỉ dùng `read_until(b"|")` để đọc 2 trường header (`MSG` và `<byte_length>`), còn phần nội dung phía sau được đọc bằng `read_exact(byte_length)` theo đúng số byte nên chứa bao nhiêu dấu `|` hay `\n` cũng nguyên vẹn.

4. **Khác nhau giữa `sock.send()` và `sock.sendall()` trong Python là gì?**
   > *Trả lời:* `sock.send(data)` có thể chỉ gửi một phần mảng byte rồi trả về số byte đã gửi nếu buffer hệ điều hành đầy. `sock.sendall(data)` tự lặp gửi cho đến khi hết toàn bộ dữ liệu hoặc báo lỗi `OSError`, nên an toàn hơn khi truyền khung TCP và các khối tệp 64 KB.

5. **Tại sao truyền tệp lớn vẫn nhắn tin chat bình thường được?**
   > *Trả lời:* Vì trong `start_file_send()` (`transport.py:L696`), mỗi lần truyền tệp chạy trong 1 luồng `File sender` riêng và mở **1 kết nối TCP hoàn toàn tách biệt** với kết nối TCP chat. Phía nhận cũng tạo 1 luồng `TCP receiver` riêng cho kết nối truyền tệp đó.

6. **Nếu đang truyền tệp 50 MB đến 40% thì máy gửi bị mất điện / rút dây mạng, máy nhận xử lý thế nào?**
   > *Trả lời:* Máy nhận luôn ghi dữ liệu vào tệp tạm `.part` (`transport.py:L472`). Khi kết nối đứt, `reader.stream_exact()` nhận `b""` sớm hoặc quá 30s timeout sẽ ném `IncompleteReadError`/`TimeoutError`. Khối `except` (`L515`) lập tức xóa tệp `.part` bằng `os.remove()` và in thông báo lỗi, đảm bảo không để tệp hỏng trong `downloads/`.

7. **Điều gì xảy ra nếu nhận 2 tệp cùng tên `slides.pdf` hoặc tệp rỗng `0 byte`?**
   > *Trả lời:* Với tệp trùng tên, `_allocate_destination_path()` (`transport.py:L449`) dưới khóa `_file_save_lock` tự động đặt tên `slides (1).pdf`, `slides (2).pdf` để không ghi đè mất tệp cũ. Với tệp `0 byte`, `stream_exact(0)` trả về ngay và `render_progress_bar(0, 0)` trả về `100%`, không bị lỗi chia cho 0.

8. **Nếu 1 người gửi tệp đặt tên giả mạo là `../../evil.bat` thì sao?**
   > *Trả lời:* Hàm `sanitize_filename()` (`protocol.py:L104`) tách tên theo cả `/` và `\` lấy đúng phần basename cuối cùng (`evil.bat`), lọc ký tự cấm Windows, nên tệp chỉ có thể lưu bên trong thư mục `downloads/`.

9. **Tại sao trong `_receiver_loop()` có dòng `if not chat_mode:` không gán socket vào `chat_sockets` ngay khi nhận khung `IDENT`?**
   > *Trả lời:* Vì cả kết nối chat lẫn kết nối truyền tệp đều gửi `IDENT` đầu tiên. Nếu đăng ký ngay ở `IDENT`, một lần gửi tệp sẽ ghi đè mất socket chat đang hoạt động! Chỉ đăng ký khi thấy `MSG` hoặc `GMSG`.

10. **Nếu có 10 người cùng kết nối chat đến máy mình thì chương trình có bao nhiêu luồng TCP?**
    > *Trả lời:* Theo mô hình 1 thread/kết nối (cập nhật 09/11/2026 của mục 5.1): có `1` luồng `tcp-acceptor` + `10` luồng `tcp-recv` (mỗi kết nối 1 luồng). Nếu có thêm 1 lần gửi tệp đang chạy thì cộng thêm `1` luồng `file-sender`.

11. **Nếu kiểm thử bằng công cụ thô `netcat (nc)` gửi `MSG|5|hello\nBYE|\n` mà không gửi `IDENT` thì server có nhận được không?**
    > *Trả lời:* Có! `read_frame_type()` (`protocol.py:L380`) tự bỏ qua `\r\n` lẻ giữa các khung, và `ensure_peer_identity()` (`transport.py:L278`) tự fallback nhận diện theo IP nguồn nếu client không gửi `IDENT`.

12. **Mô tả 3 gói của TCP Three-Way Handshake trên Wireshark khi chạy `/chat Minh`?**
    > *Trả lời:* (1) Client gửi `[SYN]` kèm `Seq=0` yêu cầu mở kết nối tới cổng `5000`; (2) Server trả `[SYN, ACK]` với `Seq=0, Ack=1` chấp nhận; (3) Client gửi `[ACK]` với `Seq=1, Ack=1` hoàn tất và bắt đầu truyền khung `[PSH, ACK]` chứa `IDENT|...` và `MSG|...`.

---

## 6. Bài tập thực hành tự kiểm tra (15 phút trước khi demo)

1. **Chạy riêng bộ test giao thức & tích hợp TCP:**
   ```powershell
   py -m unittest tests/test_protocol.py -v
   py -m unittest tests/test_integration.py -v
   ```
   Chú ý xem `test_tcp_framing_extreme_fragmentation_and_coalescing` (tách 1 byte/lần), `test_concurrent_file_transfer_and_chat_plus_collision_and_empty_file` (gửi tệp 2 MB + chat + SHA-256) và `test_interrupted_file_transfer_deletes_partial_file` (ngắt giữa chừng xóa `.part`).
2. **Thực hành tạo tệp 30 MB và gửi thử giữa 2 cửa sổ trong khi nhắn tin liên tục:**
   ```powershell
   fsutil file createnew test_30mb.bin 31457280
   ```
   Chứng kiến thanh tiến độ `[#####-----]` chạy song song với tin nhắn chat!
3. **Bắt thử Wireshark `tcp.port == 5000`** -> nhấn chuột phải chọn **Follow → TCP Stream** để thấy trực tiếp khung `IDENT|...|MSG|...|BYE|`.
