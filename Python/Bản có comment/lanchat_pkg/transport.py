"""[BƯỚC ĐỌC 5/7] Tầng truyền tải TCP: Trò chuyện đa đối tác, Chat nhóm & Truyền tệp song song.

================================================================================
TỔNG QUAN FILE NÀY (Chiếm tới 45% tổng điểm: TCP Chat 20% + File 15% + Lỗi 10%):
Triển khai đúng 3 nhóm luồng TCP theo bảng Mô hình luồng mục 5.1 (cập nhật 09/11/2026):
  1. `TCP acceptor` (`_acceptor_loop`): Lắng nghe kết nối TCP đến tại cổng 5000+;
     mỗi khi có kết nối mới (`accept()`), sinh ra 1 luồng `TCP receiver` độc lập.
  2. `TCP receiver` (`_receiver_loop` - 1 luồng/kết nối):
     - Dùng `BufferedSocketReader` đọc từng khung `IDENT`, `MSG`, `GMSG`, `FILE`, `BYE`.
     - Nếu là kết nối chat -> in tin ngay (nếu đúng đối tác/nhóm hiện tại) hoặc lưu chưa đọc.
     - Nếu là kết nối truyền tệp -> ghi luồng 64 KB xuống tệp tạm `.part`, xong mới đổi tên.
  3. `File sender` (`_file_sender_worker` - 1 luồng/lần truyền):
     - Mở MỘT KẾT NỐI TCP RIÊNG để gửi tệp nhằm KHÔNG BAO GIỜ chặn luồng trò chuyện!

[CÂU HỎI VẤN ĐÁP HAY GẶP TRONG FILE NÀY]:
1. "Tại sao đang gửi tệp 50 MB mà vẫn nhắn tin chat bình thường được?"
   -> Mở ngay hàm `start_file_send()` và `_file_sender_worker()`:
      Thứ nhất, truyền tệp chạy trên luồng riêng (`File sender`).
      Thứ hai, quan trọng hơn, nó mở một **kết nối TCP riêng biệt** thay vì dùng
      chung socket chat -> tránh hoàn toàn nghẽn đầu hàng (head-of-line blocking)!
2. "Tại sao dùng `sock.sendall()` thay vì `sock.send()`?"
   -> `sock.send(data)` có thể chỉ gửi MỘT PHẦN dữ liệu rồi trả về số byte đã gửi
      nếu bộ đệm gửi của HĐH tạm đầy. `sock.sendall(data)` tự động lặp gửi cho tới
      khi HẾT toàn bộ dữ liệu mới trả về.
3. "Truyền tệp bị rút dây mạng / crash giữa chừng thì xử lý ra sao?"
   -> Mở ngay hàm `_receive_file()`: dữ liệu luôn ghi vào tệp tạm `.<tên>.<id>.part`.
      Nếu `reader.stream_exact()` ném `IncompleteReadError` / `TimeoutError` / `OSError`,
      khối `except` lập tức XÓA TỆP `.part` (`os.remove`) và in thông báo lỗi (mục 5.3).
      Chỉ khi nhận đủ 100% `file_size` byte thì mới `os.replace(part_path, final_path)`!
4. "Nếu hai bên cùng mở chat hoặc B chuyển sang A khi A vừa nhắn cho B, có mở 2 kết nối thừa không?"
   -> Mở hàm `_ensure_peer_chat_socket()`: luôn kiểm tra `state.get_chat_socket(peer_key)`
      trước; nếu đã có socket TCP 2 chiều đang mở sẵn thì tái sử dụng ngay!
5. "Chat nhóm P2P không có server trung gian thì gửi tin kiểu gì?"
   -> Mở hàm `send_group_message()`: mô hình **Mesh Fan-out** — lấy danh sách tất cả
      thành viên trực tuyến trong nhóm từ `AppState` (đồng bộ qua UDP) rồi gửi khung
      `GMSG|<nhóm>|<len>|<utf-8>` qua TCP tới từng thành viên.
================================================================================
"""

from __future__ import annotations

import os
import socket
import threading
import time
import uuid
from typing import Callable

from .config import (
    FILE_CHUNK_SIZE,
    FILE_TRANSFER_TIMEOUT,
    MAX_FILE_BYTES,
    MAX_MESSAGE_BYTES,
    SOCKET_POLL_TIMEOUT,
    TCP_CONNECT_TIMEOUT,
)
from .protocol import (
    BufferedSocketReader,
    IncompleteReadError,
    ProtocolError,
    encode_bye,
    encode_file_ack,
    encode_file_header,
    encode_group_msg,
    encode_ident,
    encode_msg,
    format_size,
    render_progress_bar,
    sanitize_filename,
    sanitize_group_name,
)
from .state import AppState, ChatMessage, PeerInfo


class TcpTransportService:
    """Quản lý lắng nghe TCP, các phiên trò chuyện 1-1 / nhóm và truyền tệp đa luồng."""

    def __init__(
        self,
        state: AppState,
        bind_host: str,
        tcp_port: int,
        downloads_dir: str,
        output: Callable[[str], None],
        auto_port_fallback: bool = False,
    ) -> None:
        self.state = state
        self.bind_host = bind_host
        self.tcp_port = tcp_port
        self.downloads_dir = downloads_dir
        self.output = output
        self.auto_port_fallback = auto_port_fallback

        self._stop_event = threading.Event()
        self._server_sock: socket.socket | None = None
        self._acceptor_thread: threading.Thread | None = None

        self._meta_lock = threading.Lock()
        # Tập hợp ID các socket do CHÍNH MÌNH chủ động đóng (/leave hoặc /quit)
        # -> giúp luồng receiver biết đây là đóng chủ động, không báo nhầm "Mất kết nối"!
        self._locally_closed: set[int] = set()
        # Khóa chống 2 luồng nhận tệp cùng lúc chọn trùng một tên tệp đích trong downloads/
        self._file_save_lock = threading.Lock()
        # Theo dõi toàn bộ luồng con đang chạy để join() gọn gàng khi thoát
        self._worker_threads: set[threading.Thread] = set()

    # ------------------------------------------------------------------
    # VÒNG ĐỜI MÁY CHỦ TCP (START / STOP)
    # ------------------------------------------------------------------

    def start(self) -> int:
        """Tạo socket TCP server (`AF_INET`, `SOCK_STREAM`), bind cổng và chạy luồng acceptor."""
        os.makedirs(self.downloads_dir, exist_ok=True)

        # Tạo socket TCP gốc của Python
        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # SO_REUSEADDR giúp khởi động lại chương trình ngay lập tức mà không vướng trạng thái TIME_WAIT
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        bound_port = self._bind_server_socket(server_sock)
        self.tcp_port = bound_port
        self.state.my_tcp_port = bound_port  # Cập nhật cổng thực tế để UDP quảng bá đúng cổng

        # Chuyển socket sang trạng thái lắng nghe (hàng đợi backlog tối đa 32 kết nối chờ accept)
        server_sock.listen(32)
        server_sock.settimeout(SOCKET_POLL_TIMEOUT)  # Timeout 1s để không kẹt khi /quit
        self._server_sock = server_sock

        self._stop_event.clear()
        self._acceptor_thread = threading.Thread(
            target=self._acceptor_loop,
            name="tcp-acceptor",
            daemon=True,
        )
        self._acceptor_thread.start()
        return bound_port

    def _bind_server_socket(self, server_sock: socket.socket) -> int:
        """Bind cổng TCP; nếu người dùng không ép `--port` và cổng 5000 bận thì tự dò 5001..5099."""
        if not self.auto_port_fallback:
            server_sock.bind((self.bind_host, self.tcp_port))
            return server_sock.getsockname()[1]

        last_err: OSError | None = None
        for candidate in range(self.tcp_port, min(self.tcp_port + 100, 65536)):
            try:
                server_sock.bind((self.bind_host, candidate))
                return server_sock.getsockname()[1]
            except OSError as exc:
                last_err = exc
                continue
        if last_err is not None:
            raise last_err
        raise OSError("Không tìm được cổng TCP khả dụng.")

    def stop(self) -> None:
        """Gửi `BYE|` cho mọi đối tác đang mở kết nối, đóng socket lắng nghe và dừng luồng con."""
        if self._stop_event.is_set():
            return
        self._stop_event.set()

        for peer_key, sock in self.state.pop_all_chat_sockets():
            self._mark_locally_closed(sock)
            send_lock = self.state.get_send_lock(peer_key)
            with send_lock:
                try:
                    sock.sendall(encode_bye())
                except OSError:
                    pass
            self._safe_close(sock)

        if self._server_sock is not None:
            self._safe_close(self._server_sock)
            self._server_sock = None

        if self._acceptor_thread is not None and self._acceptor_thread.is_alive():
            self._acceptor_thread.join(timeout=2.0)

        with self._meta_lock:
            workers = list(self._worker_threads)
        for worker in workers:
            if worker.is_alive():
                worker.join(timeout=1.5)

    def _mark_locally_closed(self, sock: socket.socket) -> None:
        with self._meta_lock:
            self._locally_closed.add(id(sock))

    def _is_locally_closed(self, sock: socket.socket) -> bool:
        with self._meta_lock:
            return id(sock) in self._locally_closed

    def _clear_locally_closed(self, sock: socket.socket) -> None:
        with self._meta_lock:
            self._locally_closed.discard(id(sock))

    @staticmethod
    def _safe_close(sock: socket.socket) -> None:
        """Đóng socket an toàn (gọi shutdown trước để đánh thức luồng đang chặn ở recv)."""
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def _spawn_worker(self, target: Callable[..., None], name: str, args: tuple = ()) -> threading.Thread:
        """Khởi chạy một luồng nền và tự động gỡ khỏi tập `_worker_threads` khi chạy xong."""
        def _runner() -> None:
            try:
                target(*args)
            finally:
                with self._meta_lock:
                    self._worker_threads.discard(threading.current_thread())

        thread = threading.Thread(target=_runner, name=name, daemon=True)
        with self._meta_lock:
            self._worker_threads.add(thread)
        thread.start()
        return thread

    # ------------------------------------------------------------------
    # LUỒNG 4/6 (TCP ACCEPTOR) & LUỒNG 5/6 (TCP RECEIVER MỖI KẾT NỐI)
    # ------------------------------------------------------------------

    def _acceptor_loop(self) -> None:
        """[LUỒNG 4/6 - TCP acceptor]: Chờ kết nối đến và giao cho 1 luồng receiver riêng."""
        while not self._stop_event.is_set():
            server = self._server_sock
            if server is None:
                break
            try:
                # `accept()` hoàn tất bắt tay 3 bước TCP ở tầng HĐH và trả về socket riêng cho client đó
                client_sock, client_addr = server.accept()
            except socket.timeout:
                continue  # Hết 1s -> quay lên kiểm tra `_stop_event`
            except OSError:
                if self._stop_event.is_set():
                    break
                continue

            client_sock.settimeout(SOCKET_POLL_TIMEOUT)
            self._spawn_worker(
                target=self._receiver_loop,
                name=f"tcp-recv-{client_addr[0]}:{client_addr[1]}",
                args=(client_sock, client_addr, None, None, False),
            )

    def _receiver_loop(
        self,
        sock: socket.socket,
        remote_addr: tuple[str, int],
        initial_peer_key: str | None,
        initial_peer_name: str | None,
        is_chat_conn: bool,
    ) -> None:
        """[LUỒNG 5/6 - TCP receiver]: Đọc tuần tự các khung trên MỘT kết nối TCP.

        - Nếu kết nối do TA chủ động mở (`/chat Minh`): `initial_peer_key` và `is_chat_conn=True` đã biết sẵn.
        - Nếu kết nối do NGƯỜI KHÁC mở tới: ban đầu chưa biết đây là kết nối chat hay kết nối truyền tệp;
          luồng sẽ đọc khung `IDENT` để biết ai gửi, rồi tùy khung tiếp theo là `MSG`/`GMSG` (chat)
          hay `FILE` (nhận tệp) mà rẽ nhánh xử lý tương ứng!
        """
        remote_ip, remote_port = remote_addr
        peer_key = initial_peer_key
        peer_name = initial_peer_name or remote_ip
        chat_mode = is_chat_conn
        graceful_bye = False  # True nếu đầu kia gửi `BYE|` lịch sự (hoặc kết thúc truyền tệp gọn)

        reader = BufferedSocketReader(
            sock,
            stop_event=self._stop_event,
            stall_timeout=FILE_TRANSFER_TIMEOUT,
        )

        def ensure_peer_identity() -> tuple[str, str]:
            """Dự phòng nhận diện người gửi nếu kết nối không gửi khung `IDENT` (vd test bằng netcat)."""
            nonlocal peer_key, peer_name
            if peer_key is not None:
                return peer_key, peer_name
            matched = self.state.find_unique_peer_by_ip(remote_ip)
            if matched is not None:
                peer_key = matched.peer_key
                peer_name = matched.name
            else:
                peer_key = f"{remote_ip}:{remote_port}"
                peer_name = f"{remote_ip}:{remote_port}"
                self.state.remember_peer_name(peer_key, peer_name)
            return peer_key, peer_name

        try:
            while not self._stop_event.is_set():
                # Đọc tên loại khung tiếp theo từ luồng TCP
                frame_type = reader.read_frame_type()
                if frame_type is None:
                    break  # Đầu kia đã đóng kết nối (EOF) hoặc chương trình đang dừng

                # --- KHUNG 1: IDENT|<name>|<tcp_port>| (định danh người kết nối) ---
                if frame_type == "IDENT":
                    raw_name = reader.read_until(b"|").decode("utf-8", errors="replace").strip()
                    raw_port = reader.read_until(b"|").decode("utf-8", errors="replace").strip()
                    try:
                        announced_port = int(raw_port)
                        if not (1 <= announced_port <= 65535):
                            raise ValueError
                    except ValueError as exc:
                        raise ProtocolError("Cổng TCP trong khung IDENT không hợp lệ.") from exc
                    # Ánh xạ khớp 100% với `peer_key` trong bảng UDP
                    peer_key = self.state.make_peer_key(remote_ip, announced_port)
                    peer_name = raw_name or f"{remote_ip}:{announced_port}"
                    self.state.remember_peer_name(peer_key, peer_name)
                    # LƯU Ý QUAN TRỌNG: Chưa đăng ký vào `chat_sockets` ngay ở IDENT,
                    # vì kết nối này có thể là kết nối truyền tệp (FILE) chứ không phải chat!

                # --- KHUNG 2: MSG|<length>|<utf-8 text> (tin nhắn trò chuyện 1-1) ---
                elif frame_type == "MSG":
                    p_key, p_name = ensure_peer_identity()
                    if not chat_mode:
                        chat_mode = True
                        # Đăng ký socket này làm kết nối chat để lát nữa ta `/chat <p_name>` sẽ tái sử dụng luôn
                        if self.state.get_chat_socket(p_key) is None:
                            self.state.register_chat_socket(p_key, sock)

                    raw_len = reader.read_until(b"|").decode("utf-8", errors="replace").strip()
                    try:
                        msg_len = int(raw_len)
                    except ValueError as exc:
                        raise ProtocolError("Độ dài tin nhắn MSG không hợp lệ.") from exc
                    if msg_len < 0 or msg_len > MAX_MESSAGE_BYTES:
                        raise ProtocolError("Kích thước tin nhắn vượt quá giới hạn cho phép.")

                    # Lặp recv() đọc CHÍNH XÁC `msg_len` byte UTF-8
                    payload = reader.read_exact(msg_len)
                    text = payload.decode("utf-8", errors="replace")

                    is_active, unread_cnt = self.state.record_incoming_message(p_key, p_name, text)
                    if is_active:
                        self.output(f"[{p_name}] {text}")
                    else:
                        self.output(f"[*] Tin nhắn mới từ {p_name} ({unread_cnt} tin chưa đọc)")

                # --- KHUNG 3: GMSG|<group>|<length>|<utf-8 text> (tin nhắn nhóm P2P) ---
                elif frame_type == "GMSG":
                    p_key, p_name = ensure_peer_identity()
                    if not chat_mode:
                        chat_mode = True
                        if self.state.get_chat_socket(p_key) is None:
                            self.state.register_chat_socket(p_key, sock)

                    raw_group = reader.read_until(b"|").decode("utf-8", errors="replace").strip()
                    group_name = sanitize_group_name(raw_group)
                    raw_len = reader.read_until(b"|").decode("utf-8", errors="replace").strip()
                    try:
                        msg_len = int(raw_len)
                    except ValueError as exc:
                        raise ProtocolError("Độ dài tin nhắn nhóm GMSG không hợp lệ.") from exc
                    if msg_len < 0 or msg_len > MAX_MESSAGE_BYTES:
                        raise ProtocolError("Kích thước tin nhắn nhóm vượt quá giới hạn cho phép.")

                    payload = reader.read_exact(msg_len)
                    text = payload.decode("utf-8", errors="replace")

                    accepted, is_active, unread_cnt = self.state.record_incoming_group_message(
                        group_name, p_name, text
                    )
                    if accepted:
                        if is_active:
                            self.output(f"[#{group_name} | {p_name}] {text}")
                        else:
                            self.output(
                                f"[*] Tin nhắn mới trong nhóm #{group_name} từ {p_name} "
                                f"({unread_cnt} tin chưa đọc)"
                            )

                # --- KHUNG 4: FILE|<filename>|<size_in_bytes>|<raw bytes> (nhận tệp) ---
                elif frame_type == "FILE":
                    _, p_name = ensure_peer_identity()
                    raw_filename = reader.read_until(b"|").decode("utf-8", errors="replace")
                    raw_size = reader.read_until(b"|").decode("utf-8", errors="replace").strip()
                    try:
                        file_size = int(raw_size)
                    except ValueError as exc:
                        raise ProtocolError("Kích thước tệp trong khung FILE không hợp lệ.") from exc
                    if file_size < 0 or file_size > MAX_FILE_BYTES:
                        raise ProtocolError("Kích thước tệp vượt quá giới hạn cho phép.")

                    self._receive_file(reader, sock, p_name, raw_filename, file_size)
                    # Nếu đây là kết nối truyền tệp chuyên dụng -> đóng sạch sau khi nhận xong
                    if not chat_mode:
                        graceful_bye = True
                        break

                # --- KHUNG 5: BYE| (đối tác chủ động gõ /leave hoặc /quit) ---
                elif frame_type == "BYE":
                    p_key, p_name = ensure_peer_identity()
                    graceful_bye = True
                    old_sock = self.state.unregister_chat_socket(p_key)
                    if old_sock is not None and old_sock is not sock:
                        self._mark_locally_closed(old_sock)
                        self._safe_close(old_sock)
                    was_active = self.state.clear_current_partner_if(p_key)
                    if was_active:
                        self.output(
                            f"[*] {p_name} đã rời khỏi cuộc trò chuyện. Đã quay lại dấu nhắc chính."
                        )
                    else:
                        self.output(f"[*] {p_name} đã đóng cuộc trò chuyện.")
                    break

                elif frame_type == "FILE_ACK":
                    reader.read_until(b"|")

                else:
                    raise ProtocolError(f"Loại khung TCP không được hỗ trợ: {frame_type!r}")

        except (IncompleteReadError, ProtocolError, TimeoutError) as exc:
            if not self._stop_event.is_set() and not self._is_locally_closed(sock):
                self.output(f"[!] Lỗi kết nối từ {peer_name}: {exc}")
        except OSError:
            pass
        finally:
            # Dọn dẹp kết nối & thông báo nếu đối tác ngắt đột ngột / bị crash (mục 5.3)
            locally_closed = self._is_locally_closed(sock)
            self._clear_locally_closed(sock)

            if chat_mode and peer_key is not None:
                removed = self.state.unregister_chat_socket(peer_key, expected_sock=sock)
                if (
                    not graceful_bye
                    and not locally_closed
                    and not self._stop_event.is_set()
                    and removed is not None
                ):
                    was_active = self.state.clear_current_partner_if(peer_key)
                    if was_active:
                        self.output(
                            f"[*] Mất kết nối với {peer_name}. Đã quay lại dấu nhắc chính."
                        )
                    else:
                        self.output(f"[*] Mất kết nối nền với {peer_name}.")
            self._safe_close(sock)

    # ------------------------------------------------------------------
    # NHẬN TỆP AN TOÀN (MỤC 3.4 & 5.3: LƯU downloads/, XÓA TỆP DỞ KHI LỖI)
    # ------------------------------------------------------------------

    def _allocate_destination_path(self, safe_filename: str) -> str:
        """Tự động đổi tên `slides (1).pdf`, `slides (2).pdf` nếu trùng tên trong `downloads/`."""
        stem, ext = os.path.splitext(safe_filename)
        candidate = os.path.join(self.downloads_dir, safe_filename)
        counter = 1
        while os.path.exists(candidate):
            candidate = os.path.join(self.downloads_dir, f"{stem} ({counter}){ext}")
            counter += 1
        return candidate

    def _receive_file(
        self,
        reader: BufferedSocketReader,
        sock: socket.socket,
        sender_name: str,
        raw_filename: str,
        file_size: int,
    ) -> None:
        """[TRỌNG TÂM VẤN ĐÁP] Nhận tệp theo luồng 64 KB vào tệp `.part`, hoàn tất mới đổi tên."""
        safe_name = sanitize_filename(raw_filename)  # Chống path traversal `../../`
        os.makedirs(self.downloads_dir, exist_ok=True)
        # Ghi vào tệp tạm có đuôi `.part` trước -> nếu lỗi giữa chừng sẽ xóa tệp này!
        part_path = os.path.join(
            self.downloads_dir,
            f".{safe_name}.{uuid.uuid4().hex[:8]}.part",
        )

        self.output(
            f"[*] Đang nhận tệp '{safe_name}' từ {sender_name} ({format_size(file_size)}) ..."
        )

        received = 0
        last_reported_pct = 0
        last_report_time = time.monotonic()

        try:
            with open(part_path, "wb") as fp:
                def on_chunk(chunk: bytes) -> None:
                    """Callback được gọi mỗi khi nhận được 1 khối tối đa 64 KB."""
                    nonlocal received, last_reported_pct, last_report_time
                    fp.write(chunk)
                    received += len(chunk)
                    # Chỉ in cập nhật tiến độ mỗi khi tăng >= 25% hoặc qua 1.5s để không làm rác màn hình chat
                    if file_size > 0:
                        pct = int((received / file_size) * 100)
                        now = time.monotonic()
                        if (pct - last_reported_pct >= 25 or now - last_report_time >= 1.5) and pct < 100:
                            last_reported_pct = pct
                            last_report_time = now
                            self.output(
                                f"[*] Đang nhận '{safe_name}' từ {sender_name} "
                                f"({format_size(file_size)}) {render_progress_bar(received, file_size)}"
                            )

                # Lặp recv() đến khi đủ CHÍNH XÁC `file_size` byte
                reader.stream_exact(file_size, on_chunk)

            # Đã nhận đủ 100% byte -> đổi tên nguyên tử từ `.part` sang tên đích trong `downloads/`
            with self._file_save_lock:
                final_path = self._allocate_destination_path(safe_name)
                os.replace(part_path, final_path)

            # Gửi xác nhận `FILE_ACK|OK|` cho bên gửi biết tệp đã lưu an toàn xuống đĩa
            try:
                sock.sendall(encode_file_ack("OK"))
            except OSError:
                pass

            self.output(
                f"[*] Đã nhận tệp '{safe_name}' từ {sender_name} ({format_size(file_size)}) "
                f"{render_progress_bar(file_size, file_size)} Hoàn tất -> {final_path}"
            )
        except Exception as exc:
            # [MỤC 5.3]: Truyền tệp gián đoạn -> BẮT BUỘC xóa tệp nhận dở (`.part`)
            try:
                if os.path.exists(part_path):
                    os.remove(part_path)
            except OSError:
                pass
            self.output(
                f"[!] Nhận tệp '{safe_name}' từ {sender_name} bị gián đoạn ({exc}). "
                f"Đã xóa tệp nhận dở."
            )
            raise

    # ------------------------------------------------------------------
    # THAO TÁC PHÍA NGƯỜI GỬI: MỞ CHAT 1-1, GỬI TIN 1-1 / NHÓM, RỜI CHAT
    # ------------------------------------------------------------------

    def _ensure_peer_chat_socket(
        self, peer: PeerInfo
    ) -> tuple[socket.socket | None, bool, str | None]:
        """Lấy socket TCP trò chuyện đang có sẵn tới `peer`, hoặc mở kết nối TCP mới (bắt tay 3 bước)."""
        existing = self.state.get_chat_socket(peer.peer_key)
        if existing is not None:
            return existing, True, None

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(TCP_CONNECT_TIMEOUT)
        try:
            # `connect()` kích hoạt quá trình bắt tay 3 bước TCP (SYN -> SYN-ACK -> ACK) trên Wireshark!
            sock.connect((peer.ip, peer.tcp_port))
            # Xưng danh ngay đầu kết nối để bên kia biết chính xác tên & cổng lắng nghe của ta
            sock.sendall(encode_ident(self.state.my_name, self.state.my_tcp_port))
        except OSError as exc:
            self._safe_close(sock)
            return (
                None,
                False,
                f"Không thể kết nối đến {peer.name} ({peer.ip}:{peer.tcp_port}): {exc}",
            )

        sock.settimeout(SOCKET_POLL_TIMEOUT)
        old_sock = self.state.register_chat_socket(peer.peer_key, sock)
        if old_sock is not None:
            self._mark_locally_closed(old_sock)
            self._safe_close(old_sock)

        # Tạo luồng `TCP receiver` đọc dữ liệu chiều ngược lại từ chính socket vừa mở!
        self._spawn_worker(
            target=self._receiver_loop,
            name=f"tcp-recv-out-{peer.name}",
            args=(sock, (peer.ip, peer.tcp_port), peer.peer_key, peer.name, True),
        )
        return sock, False, None

    def open_chat(self, peer: PeerInfo) -> tuple[bool, str, list[ChatMessage]]:
        """Mở (hoặc chuyển sang) cuộc trò chuyện TCP 1-1 với một người dùng trực tuyến."""
        sock, reused, err = self._ensure_peer_chat_socket(peer)
        if sock is None:
            return False, err or "Không thể kết nối TCP.", []

        unread = self.state.set_current_partner(peer.peer_key)
        verb = "Đã chuyển sang" if reused else "Đã kết nối với"
        return True, f"{verb} {peer.name} ({peer.ip}:{peer.tcp_port})", unread

    def send_group_message(
        self, group_name: str, text: str
    ) -> tuple[bool, int, list[str], str | None]:
        """Gửi tin nhắn nhóm theo mô hình P2P Mesh Fan-out (gửi TCP `GMSG` tới từng thành viên)."""
        try:
            frame = encode_group_msg(group_name, text)
        except ProtocolError as exc:
            return False, 0, [], str(exc)

        members = self.state.get_group_members(group_name)
        self.state.record_outgoing_group_message(group_name, text)
        if not members:
            return True, 0, [], None

        sent_count = 0
        failed: list[str] = []

        for peer in members:
            delivered = False
            last_err = ""
            # Nếu socket cũ tới thành viên đó vừa bị đứt, tự thử kết nối lại 1 lần
            for _attempt in range(2):
                sock, reused, conn_err = self._ensure_peer_chat_socket(peer)
                if sock is None:
                    last_err = conn_err or "Không thể kết nối"
                    break
                send_lock = self.state.get_send_lock(peer.peer_key)
                with send_lock:
                    try:
                        sock.sendall(frame)
                        delivered = True
                        break
                    except OSError as exc:
                        last_err = str(exc)
                        self._mark_locally_closed(sock)
                        self.state.unregister_chat_socket(peer.peer_key, expected_sock=sock)
                        self._safe_close(sock)
                if not reused:
                    break

            if delivered:
                sent_count += 1
            else:
                failed.append(f"{peer.name}: {last_err}")

        return True, sent_count, failed, None

    def send_chat_message(self, text: str) -> tuple[bool, str | None]:
        """Gửi tin nhắn 1-1 tới đối tác trò chuyện hiện tại."""
        peer_key, _, partner_name = self.state.get_current_partner()
        if peer_key is None:
            return (
                False,
                "Bạn chưa chọn đối tác trò chuyện. Hãy dùng /list rồi /chat <tên|số>.",
            )

        sock = self.state.get_chat_socket(peer_key)
        if sock is None:
            self.state.clear_current_partner_if(peer_key)
            return (
                False,
                f"Kết nối với {partner_name} đã đóng. Hãy dùng /chat để kết nối lại.",
            )

        try:
            frame = encode_msg(text)
        except ProtocolError as exc:
            return False, str(exc)

        # Khóa gửi riêng của socket này đảm bảo không xen byte nếu có luồng khác cùng ghi
        send_lock = self.state.get_send_lock(peer_key)
        with send_lock:
            try:
                sock.sendall(frame)
            except OSError:
                self._mark_locally_closed(sock)
                self.state.unregister_chat_socket(peer_key, expected_sock=sock)
                self.state.clear_current_partner_if(peer_key)
                self._safe_close(sock)
                return (
                    False,
                    f"Mất kết nối với {partner_name} khi gửi tin nhắn. Đã quay lại dấu nhắc chính.",
                )

        self.state.record_outgoing_message(peer_key, text)
        return True, None

    def leave_chat(self) -> tuple[bool, str]:
        """Đóng cuộc trò chuyện 1-1 hiện tại và gửi khung `BYE|` báo cho đối tác."""
        peer_key, _, partner_name = self.state.get_current_partner()
        if peer_key is None:
            return False, "Bạn hiện không ở trong cuộc trò chuyện nào."

        self.state.set_current_partner(None)
        sock = self.state.unregister_chat_socket(peer_key)
        if sock is not None:
            self._mark_locally_closed(sock)
            send_lock = self.state.get_send_lock(peer_key)
            with send_lock:
                try:
                    sock.sendall(encode_bye())
                except OSError:
                    pass
            self._safe_close(sock)

        return True, f"Đã đóng cuộc trò chuyện với {partner_name}."

    # ------------------------------------------------------------------
    # LUỒNG 6/6 (FILE SENDER): GỬI TỆP SONG SONG KHÔNG CHẶN TRÒ CHUYỆN
    # ------------------------------------------------------------------

    def start_file_send(
        self,
        filepath: str,
        on_done: Callable[[bool, str], None] | None = None,
    ) -> tuple[bool, str]:
        """Kiểm tra tệp hợp lệ rồi tạo luồng `File sender` riêng cho đối tác 1-1 hoặc cả nhóm."""
        current_group = self.state.get_current_group()
        peer_key, peer_info, partner_name = self.state.get_current_partner()

        if current_group is None and peer_key is None:
            return (
                False,
                "Bạn chưa chọn đối tác hoặc nhóm trò chuyện. Dùng /chat <tên|số> hoặc /group <tên|số>.",
            )

        if current_group is None and peer_info is None:
            return (
                False,
                f"Đối tác '{partner_name}' hiện không còn trực tuyến nên không thể gửi tệp.",
            )

        # Hỗ trợ kéo-thả đường dẫn có dấu ngoặc kép "..." hoặc dấu ~
        expanded = os.path.expanduser(filepath.strip().strip('"').strip("'"))
        if not expanded or not os.path.exists(expanded):
            return False, f"Không tìm thấy tệp: {expanded}"
        if not os.path.isfile(expanded):
            return False, f"Đường dẫn không phải là tệp hợp lệ: {expanded}"

        try:
            file_size = os.path.getsize(expanded)
            with open(expanded, "rb"):
                pass  # Kiểm tra quyền đọc ngay trước khi mở luồng nền
        except OSError as exc:
            return False, f"Không thể đọc tệp '{expanded}': {exc}"

        filename = os.path.basename(expanded)

        # Nếu đang ở trong phòng chat nhóm -> tạo 1 luồng `File sender` riêng cho MỖI thành viên
        if current_group is not None:
            members = self.state.get_group_members(current_group)
            if not members:
                return (
                    False,
                    f"Nhóm #{current_group} hiện chưa có thành viên nào khác trực tuyến để gửi tệp.",
                )
            remaining_lock = threading.Lock()
            remaining = [len(members)]
            all_ok = [True]

            def _member_done(success: bool, _msg: str) -> None:
                if on_done is None:
                    return
                with remaining_lock:
                    if not success:
                        all_ok[0] = False
                    remaining[0] -= 1
                    if remaining[0] == 0:
                        on_done(
                            all_ok[0],
                            f"Hoàn tất gửi tệp '{filename}' tới {len(members)} thành viên nhóm #{current_group}.",
                        )

            for member in members:
                self._spawn_worker(
                    target=self._file_sender_worker,
                    name=f"file-sender-{member.name}-{filename}",
                    args=(member, expanded, filename, file_size, _member_done),
                )
            return (
                True,
                f"Bắt đầu gửi tệp '{filename}' ({format_size(file_size)}) tới {len(members)} thành viên nhóm #{current_group}.",
            )

        # Trường hợp chat 1-1: tạo 1 luồng `File sender` riêng gửi cho `peer_info`
        assert peer_info is not None
        self._spawn_worker(
            target=self._file_sender_worker,
            name=f"file-sender-{filename}",
            args=(peer_info, expanded, filename, file_size, on_done),
        )
        return True, f"Bắt đầu gửi tệp '{filename}' ({format_size(file_size)}) đến {peer_info.name}."

    def _file_sender_worker(
        self,
        peer: PeerInfo,
        filepath: str,
        filename: str,
        file_size: int,
        on_done: Callable[[bool, str], None] | None,
    ) -> None:
        """[LUỒNG 6/6 - File sender]: Mở kết nối TCP RIÊNG và đẩy tệp theo từng khối 64 KB."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(TCP_CONNECT_TIMEOUT)
        try:
            # Mở kết nối TCP hoàn toàn độc lập với socket chat -> KHÔNG CHẶN CHAT!
            sock.connect((peer.ip, peer.tcp_port))
            sock.settimeout(FILE_TRANSFER_TIMEOUT)

            # Gửi khung IDENT (cho biết ai gửi) + header FILE|<tên>|<kích_thước>|
            sock.sendall(encode_ident(self.state.my_name, self.state.my_tcp_port))
            sock.sendall(encode_file_header(filename, file_size))

            self.output(
                f"[*] Đang gửi {filename} ({format_size(file_size)}) đến {peer.name} ..."
            )

            sent = 0
            last_reported_pct = 0
            last_report_time = time.monotonic()

            with open(filepath, "rb") as fp:
                while True:
                    if self._stop_event.is_set():
                        raise InterruptedError("Chương trình đang thoát.")
                    chunk = fp.read(FILE_CHUNK_SIZE)  # Đọc 64 KB mỗi vòng
                    if not chunk:
                        break  # Đọc hết tệp (EOF)
                    sock.sendall(chunk)
                    sent += len(chunk)
                    if file_size > 0:
                        pct = int((sent / file_size) * 100)
                        now = time.monotonic()
                        if (pct - last_reported_pct >= 25 or now - last_report_time >= 1.5) and pct < 100:
                            last_reported_pct = pct
                            last_report_time = now
                            self.output(
                                f"[*] Đang gửi {filename} ({format_size(file_size)}) "
                                f"{render_progress_bar(sent, file_size)}"
                            )

            # Chờ bên nhận trả `FILE_ACK|OK|` xác nhận đã ghi hoàn tất xuống `downloads/`
            sock.settimeout(5.0)
            try:
                ack_reader = BufferedSocketReader(sock, stop_event=self._stop_event, stall_timeout=5.0)
                ack_type = ack_reader.read_frame_type()
                if ack_type == "FILE_ACK":
                    ack_reader.read_until(b"|")
            except (OSError, ProtocolError, TimeoutError):
                pass

            msg = (
                f"[*] Đang gửi {filename} ({format_size(file_size)}) "
                f"{render_progress_bar(file_size, file_size)} Hoàn tất."
            )
            self.output(msg)
            if on_done is not None:
                on_done(True, msg)
        except Exception as exc:
            err = f"[!] Gửi tệp '{filename}' đến {peer.name} thất bại: {exc}"
            self.output(err)
            if on_done is not None:
                on_done(False, err)
        finally:
            self._safe_close(sock)
