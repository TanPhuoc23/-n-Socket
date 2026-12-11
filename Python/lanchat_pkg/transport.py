"""Tầng truyền tải TCP cho trò chuyện thời gian thực và truyền tệp song song.

Áp dụng mô hình luồng mục 5.1 (cập nhật 09/11/2026):
- TCP acceptor: lắng nghe kết nối đến và tạo một luồng TCP receiver cho mỗi kết nối.
- TCP receiver (một luồng cho mỗi kết nối):
    + Kết nối trò chuyện: đọc khung MSG/BYE và hiển thị tin nhắn hoặc lưu tin chưa đọc.
    + Kết nối truyền tệp: đọc khung FILE theo luồng và lưu vào thư mục downloads/,
      tự động xóa tệp nhận dở nếu xảy ra gián đoạn.
- File sender (một luồng cho mỗi lần truyền): mở kết nối TCP riêng để gửi tệp
  nhằm không làm chặn chức năng trò chuyện trong quá trình truyền tệp.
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
    """Quản lý lắng nghe TCP, các phiên chat ngang hàng và truyền tệp đa luồng."""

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
        self._locally_closed: set[int] = set()
        self._file_save_lock = threading.Lock()
        self._worker_threads: set[threading.Thread] = set()

    # ------------------------------------------------------------------
    # Vòng đời máy chủ TCP
    # ------------------------------------------------------------------

    def start(self) -> int:
        """Gắn cổng TCP, lắng nghe và khởi chạy luồng TCP acceptor.

        Trả về cổng TCP thực tế đã gắn thành công.
        """
        os.makedirs(self.downloads_dir, exist_ok=True)

        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        bound_port = self._bind_server_socket(server_sock)
        self.tcp_port = bound_port
        self.state.my_tcp_port = bound_port

        server_sock.listen(32)
        server_sock.settimeout(SOCKET_POLL_TIMEOUT)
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
        """Đóng toàn bộ kết nối TCP đang mở và dừng luồng acceptor."""
        if self._stop_event.is_set():
            return
        self._stop_event.set()

        # Gửi BYE| và đóng mọi kết nối trò chuyện đang hoạt động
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
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def _spawn_worker(self, target: Callable[..., None], name: str, args: tuple = ()) -> threading.Thread:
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
    # Luồng TCP acceptor & TCP receiver
    # ------------------------------------------------------------------

    def _acceptor_loop(self) -> None:
        while not self._stop_event.is_set():
            server = self._server_sock
            if server is None:
                break
            try:
                client_sock, client_addr = server.accept()
            except socket.timeout:
                continue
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
        remote_ip, remote_port = remote_addr
        peer_key = initial_peer_key
        peer_name = initial_peer_name or remote_ip
        chat_mode = is_chat_conn
        graceful_bye = False

        reader = BufferedSocketReader(
            sock,
            stop_event=self._stop_event,
            stall_timeout=FILE_TRANSFER_TIMEOUT,
        )

        def ensure_peer_identity() -> tuple[str, str]:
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
                frame_type = reader.read_frame_type()
                if frame_type is None:
                    break

                if frame_type == "IDENT":
                    raw_name = reader.read_until(b"|").decode("utf-8", errors="replace").strip()
                    raw_port = reader.read_until(b"|").decode("utf-8", errors="replace").strip()
                    try:
                        announced_port = int(raw_port)
                        if not (1 <= announced_port <= 65535):
                            raise ValueError
                    except ValueError as exc:
                        raise ProtocolError("Cổng TCP trong khung IDENT không hợp lệ.") from exc
                    peer_key = self.state.make_peer_key(remote_ip, announced_port)
                    peer_name = raw_name or f"{remote_ip}:{announced_port}"
                    self.state.remember_peer_name(peer_key, peer_name)

                elif frame_type == "MSG":
                    p_key, p_name = ensure_peer_identity()
                    if not chat_mode:
                        chat_mode = True
                        if self.state.get_chat_socket(p_key) is None:
                            self.state.register_chat_socket(p_key, sock)

                    raw_len = reader.read_until(b"|").decode("utf-8", errors="replace").strip()
                    try:
                        msg_len = int(raw_len)
                    except ValueError as exc:
                        raise ProtocolError("Độ dài tin nhắn MSG không hợp lệ.") from exc
                    if msg_len < 0 or msg_len > MAX_MESSAGE_BYTES:
                        raise ProtocolError("Kích thước tin nhắn vượt quá giới hạn cho phép.")

                    payload = reader.read_exact(msg_len)
                    text = payload.decode("utf-8", errors="replace")

                    is_active, unread_cnt = self.state.record_incoming_message(p_key, p_name, text)
                    if is_active:
                        self.output(f"[{p_name}] {text}")
                    else:
                        self.output(f"[*] Tin nhắn mới từ {p_name} ({unread_cnt} tin chưa đọc)")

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
                    # Nếu đây là kết nối truyền tệp chuyên dụng, đóng gọn sau khi nhận xong tệp
                    if not chat_mode:
                        graceful_bye = True
                        break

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
                    # Bỏ qua giá trị ACK nếu xuất hiện trên luồng
                    reader.read_until(b"|")

                else:
                    raise ProtocolError(f"Loại khung TCP không được hỗ trợ: {frame_type!r}")

        except (IncompleteReadError, ProtocolError, TimeoutError) as exc:
            if not self._stop_event.is_set() and not self._is_locally_closed(sock):
                self.output(f"[!] Lỗi kết nối từ {peer_name}: {exc}")
        except OSError:
            pass
        finally:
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
    # Nhận tệp theo luồng (xóa tệp nhận dở khi có lỗi)
    # ------------------------------------------------------------------

    def _allocate_destination_path(self, safe_filename: str) -> str:
        """Chọn đường dẫn lưu trong thư mục downloads/ tránh ghi đè tệp trùng tên."""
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
        safe_name = sanitize_filename(raw_filename)
        os.makedirs(self.downloads_dir, exist_ok=True)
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
                    nonlocal received, last_reported_pct, last_report_time
                    fp.write(chunk)
                    received += len(chunk)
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

                reader.stream_exact(file_size, on_chunk)

            with self._file_save_lock:
                final_path = self._allocate_destination_path(safe_name)
                os.replace(part_path, final_path)

            try:
                sock.sendall(encode_file_ack("OK"))
            except OSError:
                pass

            self.output(
                f"[*] Đã nhận tệp '{safe_name}' từ {sender_name} ({format_size(file_size)}) "
                f"{render_progress_bar(file_size, file_size)} Hoàn tất -> {final_path}"
            )
        except Exception as exc:
            # Xóa ngay tệp nhận dở theo yêu cầu mục 5.3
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
    # Thao tác phía người gửi (Chat & File Sender)
    # ------------------------------------------------------------------

    def _ensure_peer_chat_socket(self, peer: PeerInfo) -> tuple[socket.socket | None, bool, str | None]:
        """Lấy socket TCP trò chuyện đang mở tới `peer` hoặc tạo mới nếu chưa có.

        Trả về `(socket_or_none, reused, error_message_or_none)`.
        """
        existing = self.state.get_chat_socket(peer.peer_key)
        if existing is not None:
            return existing, True, None

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(TCP_CONNECT_TIMEOUT)
        try:
            sock.connect((peer.ip, peer.tcp_port))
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

        self._spawn_worker(
            target=self._receiver_loop,
            name=f"tcp-recv-out-{peer.name}",
            args=(sock, (peer.ip, peer.tcp_port), peer.peer_key, peer.name, True),
        )
        return sock, False, None

    def open_chat(self, peer: PeerInfo) -> tuple[bool, str, list[ChatMessage]]:
        """Mở (hoặc chuyển sang) cuộc trò chuyện TCP 1-1 với một peer trực tuyến."""
        sock, reused, err = self._ensure_peer_chat_socket(peer)
        if sock is None:
            return False, err or "Không thể kết nối TCP.", []

        unread = self.state.set_current_partner(peer.peer_key)
        verb = "Đã chuyển sang" if reused else "Đã kết nối với"
        return True, f"{verb} {peer.name} ({peer.ip}:{peer.tcp_port})", unread

    def send_group_message(self, group_name: str, text: str) -> tuple[bool, int, list[str], str | None]:
        """Gửi tin nhắn nhóm qua TCP tới toàn bộ thành viên trực tuyến trong nhóm.

        Trả về `(ok, sent_count, failed_descriptions, fatal_error)`.
        """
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
            # Thử gửi tối đa 2 lần (nếu socket cũ vừa đóng thì mở lại kết nối mới)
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
        """Gửi một tin nhắn văn bản tới đối tác trò chuyện hiện tại."""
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
        """Đóng cuộc trò chuyện hiện tại và gửi khung BYE| cho đối tác."""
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

    def start_file_send(
        self,
        filepath: str,
        on_done: Callable[[bool, str], None] | None = None,
    ) -> tuple[bool, str]:
        """Kiểm tra tệp và khởi chạy luồng File sender cho đối tác 1-1 hoặc cả nhóm hiện tại."""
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

        expanded = os.path.expanduser(filepath.strip().strip('"').strip("'"))
        if not expanded or not os.path.exists(expanded):
            return False, f"Không tìm thấy tệp: {expanded}"
        if not os.path.isfile(expanded):
            return False, f"Đường dẫn không phải là tệp hợp lệ: {expanded}"

        try:
            file_size = os.path.getsize(expanded)
            # Kiểm tra quyền đọc trước khi tạo luồng
            with open(expanded, "rb"):
                pass
        except OSError as exc:
            return False, f"Không thể đọc tệp '{expanded}': {exc}"

        filename = os.path.basename(expanded)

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
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(TCP_CONNECT_TIMEOUT)
        try:
            sock.connect((peer.ip, peer.tcp_port))
            sock.settimeout(FILE_TRANSFER_TIMEOUT)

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
                    chunk = fp.read(FILE_CHUNK_SIZE)
                    if not chunk:
                        break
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

            # Đợi xác nhận FILE_ACK từ bên nhận (chấp nhận cả trường hợp bên nhận đóng sạch)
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
