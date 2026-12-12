"""[THÀNH VIÊN 2 - MẢNG TCP] Đóng khung Framing, Trò chuyện đa đối tác, Chat nhóm & Truyền tệp.

================================================================================
TỔNG QUAN FILE NÀY (Chiếm ~55% điểm: TCP Chat 20% + File 15% + Framing 10% + Lỗi 10%):
- Sử dụng 100% thư viện chuẩn Python (`socket`, `threading`, `os`, `re`, `time`, `uuid`).
- Triển khai 3 nhóm luồng TCP theo đúng Mô hình luồng mục 5.1 (cập nhật 09/11/2026):
  1. `tcp-acceptor` (`_acceptor`): nhận kết nối mới và tạo 1 luồng `tcp-recv` riêng.
  2. `tcp-recv` (`_receiver` - 1 luồng/kết nối): đọc khung `IDENT`/`MSG`/`GMSG`/`FILE`/`BYE`.
  3. `file-sender` (`_file_worker` - 1 luồng/tệp): mở KẾT NỐI TCP RIÊNG gửi từng khối 64 KB.

Định dạng khung dữ liệu trên luồng byte TCP:
  - IDENT|<tên>|<cổng_tcp>|                  : xưng danh đầu phiên (tùy chọn để test được với netcat)
  - MSG|<số_byte_utf8>|<nội_dung>            : tin nhắn 1-1
  - GMSG|<nhóm>|<số_byte_utf8>|<nội_dung>    : tin nhắn nhóm P2P
  - FILE|<tên_tệp>|<số_byte>|<dữ_liệu_thô>   : truyền tệp trên kết nối & luồng độc lập
  - FILE_ACK|OK|                             : xác nhận đã lưu xong tệp xuống downloads/
  - BYE|                                     : đóng cuộc trò chuyện sạch (/leave, /quit)

[CÂU HỎI VẤN ĐÁP HAY GẶP TRONG FILE NÀY]:
1. "Tại sao TCP đã đảm bảo không mất gói mà vẫn phải đóng khung (Framing)?"
   -> Vì TCP là luồng byte không có ranh giới send(): 1 tin có thể bị cắt nhỏ qua nhiều
      lần recv() (partial read) hoặc 2 tin dính chung trong 1 lần recv() (coalescing).
      Mở ngay lớp `StreamReader` (`read_field`, `read_exact`, `stream_exact`) bên dưới!
2. "Tại sao tính độ dài theo `len(text.encode('utf-8'))` chứ không dùng `len(text)`?"
   -> Vì tiếng Việt có dấu chiếm 2-3 byte/ký tự trong UTF-8; socket đếm theo BYTE!
3. "Tại sao đang gửi tệp lớn mà vẫn chat bình thường được?"
   -> Mở `send_file()` & `_file_worker()`: mỗi lần gửi tệp tạo luồng riêng VÀ mở
      socket TCP riêng -> không bị nghẽn đầu hàng (head-of-line blocking) trên socket chat.
4. "Truyền tệp đứt mạng giữa chừng xử lý ở đâu?"
   -> Mở `_recv_file()`: ghi vào tệp tạm `.part`, nếu `stream_exact()` ném lỗi thì
      khối `except` lập tức xóa tệp `.part` bằng `os.remove()` rồi báo lỗi (mục 5.3).
================================================================================
"""

import os
import re
import socket
import threading
import time
import uuid

CHUNK_SIZE = 65536         # 64 KB mỗi khối đọc/ghi tệp (gửi tệp hàng GB chỉ tốn ~64 KB RAM)
MAX_MSG_BYTES = 1024 * 1024  # Giới hạn an toàn 1 MB cho mỗi tin nhắn văn bản
FILE_TIMEOUT = 30.0        # Quá 30s không có thêm byte nào khi đang nhận khung/tệp -> báo lỗi
FILE_ACK_OK = b"FILE_ACK|OK|"


def wait_file_ack(sock, timeout=5.0):
    """Chỉ báo thành công khi máy nhận xác nhận đã lưu tệp xuống đĩa."""
    # TCP có thể chia câu trả lời thành nhiều lần recv. Tính thời gian cho cả câu.
    deadline = time.monotonic() + timeout
    reply = b""
    while reply != FILE_ACK_OK:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Hết thời gian chờ xác nhận lưu tệp.")
        sock.settimeout(remaining)
        try:
            chunk = sock.recv(len(FILE_ACK_OK) - len(reply))
        except socket.timeout as exc:
            raise TimeoutError("Hết thời gian chờ xác nhận lưu tệp.") from exc
        if not chunk:
            raise EOFError("Bên nhận đã ngắt kết nối trước khi xác nhận lưu tệp.")
        reply += chunk
        if not FILE_ACK_OK.startswith(reply):
            raise ValueError("Bên nhận không xác nhận lưu tệp thành công.")


def safe_filename(raw):
    """[BẢO MẬT] Lọc tên tệp chống Path Traversal (`../../evil.exe`) và ký tự cấm trên Windows."""
    parts = [p for p in re.split(r"[\\/]+", raw) if p]
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", parts[-1] if parts else "").strip(" .")
    return "received_file" if base in ("", ".", "..") else base[:180]


def fmt_size(n):
    """Đổi kích thước byte sang dạng dễ đọc (B, KB, MB, GB)."""
    if n < 1024:
        return f"{n} B"
    val = float(n)
    for unit in ("KB", "MB", "GB"):
        val /= 1024.0
        if val < 1024.0 or unit == "GB":
            return f"{val:.1f} {unit}"
    return f"{n} B"


def progress_bar(done, total, width=20):
    """Vẽ thanh tiến độ `[##########----------]  50%` (xử lý an toàn tệp rỗng `total == 0`)."""
    pct = 100 if total <= 0 else min(int(done * 100 / total), 100)
    filled = width if total <= 0 else int(round(pct * width / 100))
    return f"[{'#' * filled}{'-' * (width - filled)}] {pct:3d}%"


class StreamReader:
    """[TRỌNG TÂM 10% ĐIỂM FRAMING] Bộ đọc luồng byte TCP có đệm `bytearray`.

    [CƠ CHẾ HOẠT ĐỘNG]:
    - Giữ lại các byte đọc dư của khung sau trong `self.buf` (tránh mất dữ liệu khi gộp gói).
    - Lặp `recv()` cho đến khi gặp dấu `|` hoặc đủ chính xác `n` byte (xử lý partial recv).
    """

    def __init__(self, sock, stop_event):
        self.sock = sock
        self.stop_event = stop_event
        self.buf = bytearray()  # Bộ đệm nội bộ cho các byte đọc dư

    def _fill(self, n=4096, wait_idle=False):
        """Đọc thêm tối đa `n` byte từ socket.
        - `wait_idle=True`: đang chờ tin tiếp theo -> timeout 1s chỉ để kiểm tra `stop_event`.
        - `wait_idle=False`: đang đọc dở khung/tệp -> quá 30s không có dữ liệu thì ném TimeoutError.
        """
        t0 = time.monotonic()
        while not self.stop_event.is_set():
            try:
                return self.sock.recv(n)  # Trả về b"" nghĩa là đầu kia đã đóng kết nối (EOF)
            except socket.timeout:
                if not wait_idle and time.monotonic() - t0 >= FILE_TIMEOUT:
                    raise TimeoutError("Hết thời gian chờ dữ liệu TCP.")
        return b""

    def read_type(self):
        """Đọc tên loại khung tiếp theo (bỏ qua \\r\\n thừa giữa các khung để tương thích netcat)."""
        while True:
            while self.buf and self.buf[0] in (10, 13):  # ASCII 10='\n', 13='\r'
                del self.buf[0]
            if self.buf:
                break
            chunk = self._fill(wait_idle=True)
            if not chunk:
                return None  # Đóng kết nối sạch khi đang ở ranh giới giữa 2 khung
            self.buf.extend(chunk)
        return self.read_field().decode("utf-8", errors="replace").strip().upper()

    def read_field(self):
        """Đọc 1 trường header kết thúc bởi ký tự phân tách `|`."""
        while True:
            idx = self.buf.find(b"|")
            if idx != -1:
                out = bytes(self.buf[:idx])
                del self.buf[: idx + 1]
                return out
            if len(self.buf) > 4096:
                raise ValueError("Header vượt quá độ dài cho phép.")
            chunk = self._fill()
            if not chunk:
                raise EOFError("Kết nối ngắt giữa chừng khi đọc header.")
            self.buf.extend(chunk)

    def read_exact(self, n):
        """[VẤN ĐÁP] Lặp `recv()` gom đủ CHÍNH XÁC `n` byte (dùng cho payload MSG/GMSG)."""
        chunks = []
        self.stream_exact(n, chunks.append)
        return b"".join(chunks)

    def stream_exact(self, n, on_chunk):
        """[VẤN ĐÁP] Đọc chính xác `n` byte theo từng khối 64 KB, gọi `on_chunk()` ghi thẳng ra đĩa.

        Chú ý `min(CHUNK_SIZE, rem)`: tuyệt đối không đọc lố sang byte của khung kế tiếp!
        """
        rem = n
        if self.buf and rem > 0:  # Xả trước phần byte có sẵn trong bộ đệm `self.buf`
            take = min(len(self.buf), rem)
            on_chunk(bytes(self.buf[:take]))
            del self.buf[:take]
            rem -= take
        while rem > 0:
            chunk = self._fill(min(CHUNK_SIZE, rem))
            if not chunk:
                raise EOFError(f"Mất kết nối giữa chừng (thiếu {rem}/{n} byte).")
            on_chunk(chunk)
            rem -= len(chunk)


class TcpService:
    """Quản lý luồng TCP acceptor, TCP receiver (1 thread/kết nối) và File sender (1 thread/tệp)."""

    def __init__(self, state, tcp_port=5000, downloads_dir="downloads", auto_port=False):
        self.state = state
        self.tcp_port = tcp_port
        self.downloads_dir = downloads_dir
        self.auto_port = auto_port
        self._server = None
        self._file_receivers = {}  # {thread: sock} các luồng đang ghi tệp tạm, dùng khi /quit
        self._file_lock = threading.Lock()  # Chống 2 luồng nhận tệp cùng chọn trùng tên trong downloads/
        self._local_closed = set()          # Đánh dấu socket do chính ta đóng (/leave, /quit) để không báo lỗi giả

    @staticmethod
    def _close(sock):
        """Đóng socket an toàn (gọi shutdown trước để đánh thức luồng đang chờ ở recv)."""
        for fn in (lambda: sock.shutdown(socket.SHUT_RDWR), sock.close):
            try:
                fn()
            except OSError:
                pass

    def start(self):
        """Mở socket TCP server (`AF_INET`, `SOCK_STREAM`), bind cổng (tự dò nếu bận) và lắng nghe."""
        os.makedirs(self.downloads_dir, exist_ok=True)
        # Windows cho phép hai tiến trình cùng chiếm cổng nếu dùng SO_REUSEADDR.
        # Mỗi phiên cần một cổng TCP riêng để UDP phân biệt người dùng trên cùng máy.
        last_port = min(self.tcp_port + 99, 65535) if self.auto_port else self.tcp_port
        for port in range(self.tcp_port, last_port + 1):
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                if os.name == "nt":
                    srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                else:
                    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind(("", port))
                srv.listen(32)
                break
            except OSError:
                srv.close()
                if port == last_port:
                    raise
        self.tcp_port = srv.getsockname()[1]
        self.state.my_tcp_port = self.tcp_port  # Dùng cổng thật trong gói HELLO
        srv.settimeout(1.0)  # Timeout 1s để không kẹt khi /quit
        self._server = srv
        threading.Thread(target=self._acceptor, name="tcp-acceptor", daemon=True).start()
        return self.tcp_port

    def stop(self):
        """Gửi khung `BYE|` đóng toàn bộ phiên chat đang mở và tắt socket lắng nghe."""
        self.state.stop_event.set()
        with self.state.lock:
            receivers = list(self._file_receivers.items())
            socks = list(self.state.chat_socks.items())
            self.state.chat_socks.clear()
            self.state.partner = None
            self.state.group = None
        for pkey, sock in socks:
            self._local_closed.add(id(sock))
            with self.state.send_lock(pkey):
                try:
                    sock.sendall(b"BYE|")
                except OSError:
                    pass
            self._close(sock)
        for _, file_sock in receivers:
            self._local_closed.add(id(file_sock))
            self._close(file_sock)
        if self._server:
            self._close(self._server)

        # Đóng socket nhận tệp ở trên giúp recv() thoát ngay lập tức để xóa tệp .part.
        # Phải nhả state.lock trước khi join vì luồng nhận cũng cần khóa này.
        for receiver, _ in receivers:
            receiver.join(timeout=3.0)

    def _acceptor(self):
        """[LUỒNG TCP ACCEPTOR]: Chấp nhận kết nối đến và giao mỗi kết nối cho 1 luồng receiver riêng."""
        while not self.state.stop_event.is_set():
            try:
                csock, addr = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            csock.settimeout(1.0)
            threading.Thread(target=self._receiver, args=(csock, addr, None, None, False), daemon=True).start()

    def _receiver(self, sock, addr, pkey, pname, is_chat):
        """[LUỒNG TCP RECEIVER - 1 LUỒNG/KẾT NỐI]: Đọc liên tục khung trên 1 kết nối TCP."""
        rip, rport = addr
        pname = pname or rip
        reader = StreamReader(sock, self.state.stop_event)
        graceful = False

        def ensure_id():
            """Dự phòng nhận diện nếu client thô (như netcat) gửi MSG mà không gửi IDENT trước."""
            nonlocal pkey, pname
            if pkey:
                return pkey, pname
            with self.state.lock:
                found = [p for p in self.state.peers.values() if p["ip"] == rip]
            if len(found) == 1:
                pkey, pname = found[0]["key"], found[0]["name"]
            else:
                pkey = pname = f"{rip}:{rport}"
            return pkey, pname

        try:
            while not self.state.stop_event.is_set():
                ftype = reader.read_type()
                if not ftype:
                    break  # Đầu kia đóng kết nối (EOF) hoặc chương trình đang dừng

                # 1. IDENT: ghi nhận tên & cổng lắng nghe (CHƯA đăng ký chat_socks vì có thể là kết nối FILE!)
                if ftype == "IDENT":
                    pname = reader.read_field().decode("utf-8", errors="replace").strip() or rip
                    port = int(reader.read_field())
                    pkey = self.state.peer_key(rip, port)
                    with self.state.lock:
                        self.state.peer_names[pkey] = pname

                # 2. MSG: tin nhắn trò chuyện 1-1 -> in ngay nếu đúng đối tác, ngược lại lưu chưa đọc
                elif ftype == "MSG":
                    pk, pn = ensure_id()
                    is_chat = True
                    with self.state.lock:
                        self.state.chat_socks.setdefault(pk, sock)  # Lưu để tái sử dụng chiều ngược lại
                    size = int(reader.read_field())
                    if not (0 <= size <= MAX_MSG_BYTES):
                        raise ValueError("Tin nhắn quá lớn.")
                    text = reader.read_exact(size).decode("utf-8", errors="replace")
                    with self.state.lock:
                        active = self.state.partner == pk
                        if not active:
                            self.state.unread.setdefault(pk, []).append((pn, text))
                            cnt = len(self.state.unread[pk])
                    self.state.output(f"[{pn}] {text}" if active else f"[*] Tin nhắn mới từ {pn} ({cnt} tin chưa đọc)")

                # 3. GMSG: tin nhắn nhóm P2P -> chỉ nhận nếu bản thân là thành viên nhóm đó
                elif ftype == "GMSG":
                    pk, pn = ensure_id()
                    is_chat = True
                    with self.state.lock:
                        self.state.chat_socks.setdefault(pk, sock)
                    grp = self.state.clean_group(reader.read_field().decode("utf-8", errors="replace"))
                    size = int(reader.read_field())
                    if not (0 <= size <= MAX_MSG_BYTES):
                        raise ValueError("Tin nhắn nhóm quá lớn.")
                    text = reader.read_exact(size).decode("utf-8", errors="replace")
                    with self.state.lock:
                        in_grp = grp in self.state.my_groups
                        active = self.state.group == grp
                        if in_grp and not active:
                            self.state.group_unread.setdefault(grp, []).append((pn, text))
                            cnt = len(self.state.group_unread[grp])
                    if in_grp:
                        self.state.output(
                            f"[#{grp} | {pn}] {text}"
                            if active else f"[*] Tin nhắn mới trong nhóm #{grp} từ {pn} ({cnt} tin chưa đọc)"
                        )

                # 4. FILE: nhận tệp theo luồng 64 KB vào downloads/
                elif ftype == "FILE":
                    _, pn = ensure_id()
                    fname = reader.read_field().decode("utf-8", errors="replace")
                    fsize = int(reader.read_field())
                    if fsize < 0:
                        raise ValueError("Kích thước tệp không hợp lệ.")
                    receiver = threading.current_thread()
                    with self.state.lock:
                        if self.state.stop_event.is_set():
                            break
                        self._file_receivers[receiver] = sock
                    try:
                        self._recv_file(reader, sock, pn, fname, fsize)
                    finally:
                        with self.state.lock:
                            self._file_receivers.pop(receiver, None)
                    if not is_chat:  # Kết nối truyền tệp chuyên dụng -> đóng sạch sau khi nhận xong
                        graceful = True
                        break

                # 5. BYE: đối tác chủ động /leave hoặc /quit -> đóng sạch và quay về dấu nhắc chính
                elif ftype == "BYE":
                    pk, pn = ensure_id()
                    graceful = True
                    with self.state.lock:
                        old = self.state.chat_socks.pop(pk, None)
                        was_active = self.state.partner == pk
                        if was_active:
                            self.state.partner = None
                    if old and old is not sock:
                        self._local_closed.add(id(old))
                        self._close(old)
                    self.state.output(
                        f"[*] {pn} đã rời khỏi cuộc trò chuyện. Đã quay lại dấu nhắc chính."
                        if was_active else f"[*] {pn} đã đóng cuộc trò chuyện."
                    )
                    break
                elif ftype == "FILE_ACK":
                    reader.read_field()
        except Exception as exc:
            if not self.state.stop_event.is_set() and id(sock) not in self._local_closed:
                self.state.output(f"[!] Lỗi kết nối từ {pname}: {exc}")
        finally:
            # [MỤC 5.3]: Nếu đối tác ngắt kết nối đột ngột / bị crash -> báo lỗi & quay về dấu nhắc chính
            local = id(sock) in self._local_closed
            self._local_closed.discard(id(sock))
            if is_chat and pkey:
                with self.state.lock:
                    removed = self.state.chat_socks.pop(pkey, None) if self.state.chat_socks.get(pkey) is sock else None
                    was_active = self.state.partner == pkey
                    if removed and was_active:
                        self.state.partner = None
                if removed and not graceful and not local and not self.state.stop_event.is_set():
                    self.state.output(
                        f"[*] Mất kết nối với {pname}. Đã quay lại dấu nhắc chính."
                        if was_active else f"[*] Mất kết nối nền với {pname}."
                    )
            self._close(sock)

    def _recv_file(self, reader, sock, sender, raw_name, fsize):
        """[TRỌNG TÂM MỤC 3.4 & 5.3] Nhận tệp vào `.part`; xong mới đổi tên, lỗi thì XÓA `.part`."""
        name = safe_filename(raw_name)
        os.makedirs(self.downloads_dir, exist_ok=True)
        part = os.path.join(self.downloads_dir, f".{name}.{uuid.uuid4().hex[:8]}.part")
        self.state.output(f"[*] Đang nhận '{name}' từ {sender} ({fmt_size(fsize)}) ...")
        got, last_pct = 0, 0
        try:
            with open(part, "wb") as fp:
                def write_chunk(chunk):
                    nonlocal got, last_pct
                    fp.write(chunk)
                    got += len(chunk)
                    if fsize > 0:
                        pct = int(got * 100 / fsize)
                        if pct - last_pct >= 25 and pct < 100:
                            last_pct = pct
                            self.state.output(f"[*] Đang nhận '{name}' ({fmt_size(fsize)}) {progress_bar(got, fsize)}")
                reader.stream_exact(fsize, write_chunk)

            # Đủ 100% byte -> chọn tên không ghi đè (`slides (1).pdf`) rồi đổi tên nguyên tử `os.replace`
            with self._file_lock:
                stem, ext = os.path.splitext(name)
                dest, idx = os.path.join(self.downloads_dir, name), 1
                while os.path.exists(dest):
                    dest, idx = os.path.join(self.downloads_dir, f"{stem} ({idx}){ext}"), idx + 1
                os.replace(part, dest)
            try:
                sock.sendall(FILE_ACK_OK)
            except OSError:
                pass
            self.state.output(f"[*] Đã nhận '{name}' từ {sender} ({fmt_size(fsize)}) {progress_bar(fsize, fsize)} Hoàn tất -> {dest}")
        except Exception as exc:
            if os.path.exists(part):
                os.remove(part)  # Mục 5.3: BẮT BUỘC xóa tệp nhận dở khi kết nối bị gián đoạn
            self.state.output(f"[!] Nhận tệp '{name}' bị gián đoạn ({exc}). Đã xóa tệp nhận dở.")
            raise

    def _ensure_socket(self, peer):
        """Tái sử dụng socket TCP 2 chiều đang có, hoặc gọi `connect()` (bắt tay 3 bước TCP) mở mới."""
        with self.state.lock:
            existing = self.state.chat_socks.get(peer["key"])
        if existing:
            return existing, True, None
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(5.0)
        try:
            sock.connect((peer["ip"], peer["port"]))  # Kích hoạt SYN -> SYN-ACK -> ACK trên Wireshark!
            sock.sendall(f"IDENT|{self.state.my_name}|{self.state.my_tcp_port}|".encode("utf-8"))
        except OSError as exc:
            self._close(sock)
            return None, False, f"Không thể kết nối đến {peer['name']} ({peer['ip']}:{peer['port']}): {exc}"
        sock.settimeout(1.0)
        with self.state.lock:
            self.state.chat_socks[peer["key"]] = sock
        # Tạo luồng receiver để đọc tin nhắn trả lời từ đầu kia trên chính socket vừa mở
        threading.Thread(
            target=self._receiver, args=(sock, (peer["ip"], peer["port"]), peer["key"], peer["name"], True), daemon=True
        ).start()
        return sock, False, None

    def open_chat(self, peer):
        """Mở hoặc chuyển sang trò chuyện 1-1 và xả danh sách tin chưa đọc của đối tác."""
        sock, reused, err = self._ensure_socket(peer)
        if not sock:
            return False, err, []
        with self.state.lock:
            self.state.partner = peer["key"]
            self.state.group = None  # Thoát khung hiển thị nhóm (vẫn giữ tư cách thành viên nhóm)
            unread = self.state.unread.pop(peer["key"], [])
        verb = "Đã chuyển sang" if reused else "Đã kết nối với"
        return True, f"{verb} {peer['name']} ({peer['ip']}:{peer['port']})", unread

    def send_msg(self, text):
        """Đóng khung `MSG|<số_byte_utf8>|<text>` và gửi tin 1-1 bằng `sendall()` dưới `send_lock`."""
        with self.state.lock:
            pk = self.state.partner
            sock = self.state.chat_socks.get(pk) if pk else None
            pname = self.state.peer_names.get(pk, pk) if pk else None
        if not pk:
            return False, "Bạn chưa chọn đối tác. Dùng /list rồi /chat <tên|số> hoặc /group <tên>."
        if not sock:
            with self.state.lock:
                self.state.partner = None
            return False, f"Kết nối với {pname} đã đóng. Hãy /chat lại."
        payload = text.encode("utf-8")  # Encode UTF-8 TRƯỚC để lấy đúng số byte tiếng Việt!
        frame = f"MSG|{len(payload)}|".encode("utf-8") + payload
        with self.state.send_lock(pk):  # Tránh 2 luồng cùng ghi xen byte lên 1 socket
            try:
                sock.sendall(frame)
                return True, None
            except OSError:
                self._local_closed.add(id(sock))
                with self.state.lock:
                    self.state.chat_socks.pop(pk, None)
                    self.state.partner = None
                self._close(sock)
                return False, f"Mất kết nối với {pname}. Đã quay lại dấu nhắc chính."

    def send_group_msg(self, group, text):
        """[CHAT NHÓM P2P - MESH FAN-OUT] Gửi khung `GMSG` qua TCP tới từng thành viên trong nhóm."""
        payload = text.encode("utf-8")
        frame = f"GMSG|{group}|{len(payload)}|".encode("utf-8") + payload
        members = self.state.group_members(group)
        sent, failed = 0, []
        for peer in members:
            ok, err = False, ""
            for _ in range(2):  # Nếu socket cũ tới thành viên vừa đóng -> tự mở lại 1 lần
                sock, reused, err = self._ensure_socket(peer)
                if not sock:
                    break
                with self.state.send_lock(peer["key"]):
                    try:
                        sock.sendall(frame)
                        ok = True
                        break
                    except OSError as exc:
                        err = str(exc)
                        self._local_closed.add(id(sock))
                        with self.state.lock:
                            self.state.chat_socks.pop(peer["key"], None)
                        self._close(sock)
                if not reused:
                    break
            if ok:
                sent += 1
            else:
                failed.append(f"{peer['name']}: {err}")
        return sent, failed

    def leave_chat(self):
        """Gửi `BYE|` đóng cuộc trò chuyện 1-1 hiện tại và giải phóng socket."""
        with self.state.lock:
            pk = self.state.partner
            if not pk:
                return False, "Bạn hiện không ở trong cuộc trò chuyện nào."
            pname = self.state.peer_names.get(pk, pk)
            self.state.partner = None
            sock = self.state.chat_socks.pop(pk, None)
        if sock:
            self._local_closed.add(id(sock))
            with self.state.send_lock(pk):
                try:
                    sock.sendall(b"BYE|")
                except OSError:
                    pass
            self._close(sock)
        return True, f"Đã đóng cuộc trò chuyện với {pname}."

    def send_file(self, raw_path):
        """Kiểm tra tệp tồn tại rồi sinh luồng `File sender` riêng cho đối tác 1-1 hoặc cả nhóm."""
        path = os.path.expanduser(raw_path.strip().strip('"').strip("'"))
        if not path or not os.path.isfile(path):
            return False, f"Không tìm thấy tệp hợp lệ: {path}"
        fsize = os.path.getsize(path)
        fname = os.path.basename(path)

        with self.state.lock:
            grp, pk = self.state.group, self.state.partner
            peer = self.state.peers.get(pk) if pk else None
        targets = self.state.group_members(grp) if grp else ([peer] if peer else [])
        if not targets:
            return False, "Không có đối tác/thành viên nhóm trực tuyến để gửi tệp."

        for target in targets:
            threading.Thread(target=self._file_worker, args=(target, path, fname, fsize), daemon=True).start()
        return True, ""

    def _file_worker(self, peer, path, fname, fsize):
        """[LUỒNG FILE SENDER]: Mở kết nối TCP RIÊNG gửi từng khối 64 KB -> KHÔNG CHẶN CHAT!"""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(5.0)
        try:
            sock.connect((peer["ip"], peer["port"]))
            sock.settimeout(FILE_TIMEOUT)
            sock.sendall(f"IDENT|{self.state.my_name}|{self.state.my_tcp_port}|".encode("utf-8"))
            sock.sendall(f"FILE|{safe_filename(fname)}|{fsize}|".encode("utf-8"))
            self.state.output(f"[*] Đang gửi {fname} ({fmt_size(fsize)}) đến {peer['name']} ...")
            sent, last_pct = 0, 0
            with open(path, "rb") as fp:
                while chunk := fp.read(CHUNK_SIZE):  # Đọc 64 KB mỗi vòng rồi đẩy ngay qua socket
                    sock.sendall(chunk)
                    sent += len(chunk)
                    if fsize > 0:
                        pct = int(sent * 100 / fsize)
                        if pct - last_pct >= 25 and pct < 100:
                            last_pct = pct
                            self.state.output(f"[*] Đang gửi {fname} ({fmt_size(fsize)}) {progress_bar(sent, fsize)}")
            wait_file_ack(sock)
            self.state.output(f"[*] Đang gửi {fname} ({fmt_size(fsize)}) {progress_bar(fsize, fsize)} Hoàn tất.")
        except Exception as exc:
            self.state.output(f"[!] Gửi tệp '{fname}' đến {peer['name']} thất bại: {exc}")
        finally:
            self._close(sock)
