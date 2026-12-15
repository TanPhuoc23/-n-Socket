"""[THÀNH VIÊN 2 - MẢNG TCP] Đóng khung Framing, Trò chuyện đa đối tác, Chat nhóm & Truyền tệp.

Giao thức đóng khung trên luồng byte TCP:
- IDENT|<tên>|<cổng_tcp>|                  : định danh người kết nối
- MSG|<số_byte_utf8>|<nội_dung>            : tin nhắn 1-1
- GMSG|<nhóm>|<số_byte_utf8>|<nội_dung>    : tin nhắn nhóm P2P
- FILE|<tên_tệp>|<số_byte>|<dữ_liệu_thô>   : truyền tệp trên kết nối & luồng riêng (không chặn chat)
- FILE_ACK|OK|                             : xác nhận đã lưu tệp xong
- BYE|                                     : đóng cuộc trò chuyện sạch
"""

import os
import re
import socket
import threading
import time
import uuid

CHUNK_SIZE = 65536         # 64 KB mỗi khối gửi/nhận tệp
MAX_MSG_BYTES = 1024 * 1024
FILE_TIMEOUT = 30.0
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
    """Lọc tên tệp, chặn Path Traversal (../../) và ký tự cấm trên Windows."""
    parts = [p for p in re.split(r"[\\/]+", raw) if p]
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", parts[-1] if parts else "").strip(" .")
    return "received_file" if base in ("", ".", "..") else base[:180]


def fmt_size(n):
    if n < 1024:
        return f"{n} B"
    val = float(n)
    for unit in ("KB", "MB", "GB"):
        val /= 1024.0
        if val < 1024.0 or unit == "GB":
            return f"{val:.1f} {unit}"
    return f"{n} B"


def progress_bar(done, total, width=20):
    pct = 100 if total <= 0 else min(int(done * 100 / total), 100)
    filled = width if total <= 0 else int(round(pct * width / 100))
    return f"[{'#' * filled}{'-' * (width - filled)}] {pct:3d}%"


class StreamReader:
    """Bộ đọc luồng byte TCP có đệm: xử lý triệt để phân mảnh (partial recv) và gộp gói."""

    def __init__(self, sock, stop_event):
        self.sock = sock
        self.stop_event = stop_event
        self.buf = bytearray()

    def _fill(self, n=4096, wait_idle=False):
        t0 = time.monotonic()
        while not self.stop_event.is_set():
            try:
                return self.sock.recv(n)
            except socket.timeout:
                if not wait_idle and time.monotonic() - t0 >= FILE_TIMEOUT:
                    raise TimeoutError("Hết thời gian chờ dữ liệu TCP.")
        return b""

    def read_type(self):
        """Đọc loại khung tiếp theo (bỏ qua \\r\\n lẻ để tương thích kiểm thử bằng netcat)."""
        while True:
            while self.buf and self.buf[0] in (10, 13):
                del self.buf[0]
            if self.buf:
                break
            chunk = self._fill(wait_idle=True)
            if not chunk:
                return None
            self.buf.extend(chunk)
        return self.read_field().decode("utf-8", errors="replace").strip().upper()

    def read_field(self):
        """Đọc 1 trường header kết thúc bởi ký tự '|'."""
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
        """Lặp recv() cho tới khi gom đủ chính xác n byte."""
        chunks = []
        self.stream_exact(n, chunks.append)
        return b"".join(chunks)

    def stream_exact(self, n, on_chunk):
        """Đọc chính xác n byte theo từng khối 64 KB (không nạp cả tệp vào RAM)."""
        rem = n
        if self.buf and rem > 0:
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
        self._file_lock = threading.Lock()
        self._local_closed = set()  # Ghi nhớ socket do chính mình đóng để không báo nhầm "Mất kết nối"

    @staticmethod
    def _close(sock):
        for fn in (lambda: sock.shutdown(socket.SHUT_RDWR), sock.close):
            try:
                fn()
            except OSError:
                pass

    def start(self):
        """Mở socket TCP lắng nghe và khởi chạy luồng TCP acceptor."""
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
        srv.settimeout(1.0)
        self._server = srv
        threading.Thread(target=self._acceptor, name="tcp-acceptor", daemon=True).start()
        return self.tcp_port

    def stop(self):
        """Gửi BYE| đóng toàn bộ kết nối chat đang mở và dừng máy chủ TCP."""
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
        """Luồng nhận riêng cho MỘT kết nối TCP (xử lý cả chat lẫn nhận tệp)."""
        rip, rport = addr
        pname = pname or rip
        reader = StreamReader(sock, self.state.stop_event)
        graceful = False

        def ensure_id():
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
                    break

                if ftype == "IDENT":
                    pname = reader.read_field().decode("utf-8", errors="replace").strip() or rip
                    port = int(reader.read_field())
                    pkey = self.state.peer_key(rip, port)
                    with self.state.lock:
                        self.state.peer_names[pkey] = pname

                elif ftype == "MSG":
                    pk, pn = ensure_id()
                    is_chat = True
                    with self.state.lock:
                        self.state.chat_socks.setdefault(pk, sock)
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
                    if not is_chat:
                        graceful = True
                        break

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
        """Nhận tệp vào tệp tạm `.part`; đủ 100% mới đổi tên vào `downloads/`, lỗi thì XÓA `.part`."""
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
                os.remove(part)  # Mục 5.3: xóa tệp nhận dở khi truyền bị gián đoạn
            self.state.output(f"[!] Nhận tệp '{name}' bị gián đoạn ({exc}). Đã xóa tệp nhận dở.")
            raise

    def _ensure_socket(self, peer):
        """Lấy socket TCP đang có sẵn hoặc mở kết nối mới (bắt tay 3 bước) và gửi IDENT."""
        with self.state.lock:
            existing = self.state.chat_socks.get(peer["key"])
        if existing:
            return existing, True, None
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(5.0)
        try:
            sock.connect((peer["ip"], peer["port"]))
            sock.sendall(f"IDENT|{self.state.my_name}|{self.state.my_tcp_port}|".encode("utf-8"))
        except OSError as exc:
            self._close(sock)
            return None, False, f"Không thể kết nối đến {peer['name']} ({peer['ip']}:{peer['port']}): {exc}"
        sock.settimeout(1.0)
        with self.state.lock:
            self.state.chat_socks[peer["key"]] = sock
        threading.Thread(
            target=self._receiver, args=(sock, (peer["ip"], peer["port"]), peer["key"], peer["name"], True), daemon=True
        ).start()
        return sock, False, None

    def open_chat(self, peer):
        sock, reused, err = self._ensure_socket(peer)
        if not sock:
            return False, err, []
        with self.state.lock:
            self.state.partner = peer["key"]
            self.state.group = None
            unread = self.state.unread.pop(peer["key"], [])
        verb = "Đã chuyển sang" if reused else "Đã kết nối với"
        return True, f"{verb} {peer['name']} ({peer['ip']}:{peer['port']})", unread

    def send_msg(self, text):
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
        payload = text.encode("utf-8")
        frame = f"MSG|{len(payload)}|".encode("utf-8") + payload
        with self.state.send_lock(pk):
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
        """Gửi tin nhắn nhóm qua TCP tới tất cả thành viên trực tuyến trong nhóm."""
        payload = text.encode("utf-8")
        frame = f"GMSG|{group}|{len(payload)}|".encode("utf-8") + payload
        members = self.state.group_members(group)
        sent, failed = 0, []
        for peer in members:
            ok, err = False, ""
            for _ in range(2):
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
        """Kiểm tra tệp và tạo luồng File sender riêng (mở socket TCP độc lập không chặn chat)."""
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
        """Luồng File sender: mở kết nối TCP riêng gửi từng khối 64 KB + hiển thị tiến độ."""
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
                while chunk := fp.read(CHUNK_SIZE):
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
