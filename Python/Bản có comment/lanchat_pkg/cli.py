"""[BƯỚC ĐỌC 6/7] Giao diện dòng lệnh không gián đoạn (Main Thread + prompt_toolkit).

================================================================================
TỔNG QUAN FILE NÀY (Chấm 15% tiêu chí "Giao diện console không bị gián đoạn"):
Đóng vai trò [LUỒNG 1/6 - Main] trong mô hình luồng mục 5.1:
  - Đọc lệnh và tin nhắn từ bàn phím người dùng.
  - Điều phối 3 thành phần: `AppState` (trạng thái), `UdpDiscoveryService` (UDP),
    và `TcpTransportService` (TCP chat & truyền tệp).
  - Cài đặt phương án 4.3a của đề bài: `prompt_toolkit.PromptSession` + `patch_stdout()`.

[CÂU HỎI VẤN ĐÁP HAY GẶP TRONG FILE NÀY]:
1. "Tại sao đang gõ dở tin nhắn mà có tin mới đến lại KHÔNG bị vỡ dòng đang gõ?"
   -> Mở hàm `_run_prompt_toolkit_loop()`: trình quản lý `with patch_stdout():`
      chặn mọi lệnh `print()` từ các luồng nền (UDP/TCP/File), tự động xóa tạm dòng
      nhập ở dưới (`\r\033[K`), in tin nhắn mới lên phía trên, rồi vẽ lại dấu nhắc `> `
      kèm nguyên vẹn chữ và vị trí con trỏ ta đang gõ!
2. "Đã có `patch_stdout()` rồi tại sao vẫn dùng `self._print_lock` trong `output()`?"
   -> Vì đề bài (mục 4.3) yêu cầu dùng Lock bảo vệ thao tác xuất màn hình để 2 luồng
      nền (vd luồng UDP và luồng TCP) không gọi `print()` đồng thời làm trộn chữ.
3. "Tại sao phải viết thêm `_run_plain_stdin_loop()` dự phòng?"
   -> Để chương trình không bị crash khi chạy trong môi trường không có TTY thật
      (ví dụ chạy kiểm thử tự động bằng `subprocess` hoặc trên Git Bash không bật winpty).
================================================================================
"""

from __future__ import annotations

import sys
import threading

from .config import DEFAULT_DOWNLOADS_DIR, DEFAULT_TCP_PORT, DEFAULT_UDP_PORT, VALID_STATUSES
from .discovery import UdpDiscoveryService
from .protocol import sanitize_header_field
from .state import AppState, get_primary_lan_ip
from .transport import TcpTransportService

HELP_TEXT = """\
Các lệnh hỗ trợ:
  /list                  Hiển thị người dùng trực tuyến (số thứ tự, tên, IP:cổng, trạng thái)
  /chat <tên|số>         Mở/chuyển cuộc trò chuyện TCP 1-1 với người dùng được chọn
  /group [tên|số]        Xem danh sách nhóm (không tham số) hoặc tạo/vào trò chuyện nhóm
  <văn bản bất kỳ>       Gửi tin nhắn đến đối tác hoặc nhóm trò chuyện hiện tại
  /send <đường_dẫn_tệp>  Gửi tệp đến đối tác (hoặc cả nhóm) không chặn trò chuyện
  /leave                 Đóng cuộc trò chuyện 1-1 hoặc rời nhóm trò chuyện hiện tại
  /status <online|away>  Thay đổi trạng thái trực tuyến của bạn (quảng bá qua UDP)
  /help                  Hiển thị danh sách tất cả các lệnh
  /quit                  Thoát chương trình"""


def configure_console_utf8() -> None:
    """Bật mã hóa UTF-8 cho stdin/stdout trên Windows để in tiếng Việt có dấu không bị lỗi font."""
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except OSError:
                pass


class LanChatApp:
    """Lớp điều phối trung tâm kết nối Giao diện (CLI) với tầng Mạng (UDP + TCP)."""

    def __init__(
        self,
        name: str,
        tcp_port: int = DEFAULT_TCP_PORT,
        udp_port: int = DEFAULT_UDP_PORT,
        downloads_dir: str = DEFAULT_DOWNLOADS_DIR,
        bind_host: str = "",
        broadcast_addr: str | None = None,
        auto_port_fallback: bool = False,
    ) -> None:
        clean_name = sanitize_header_field(name)
        # Khóa bảo vệ màn hình console theo yêu cầu mục 4.3 của đề bài
        self._print_lock = threading.RLock()
        self._started = False

        # Khởi tạo 3 thành phần cốt lõi dùng chung `self.state` và hàm in `self.output`
        self.state = AppState(my_name=clean_name, my_tcp_port=tcp_port)
        self.transport = TcpTransportService(
            state=self.state,
            bind_host=bind_host,
            tcp_port=tcp_port,
            downloads_dir=downloads_dir,
            output=self.output,
            auto_port_fallback=auto_port_fallback,
        )
        self.discovery = UdpDiscoveryService(
            state=self.state,
            udp_port=udp_port,
            output=self.output,
            broadcast_addr=broadcast_addr,
        )
        self.requested_tcp_port = tcp_port

    def output(self, message: str) -> None:
        """In thông báo ra console một cách an toàn từ BẤT KỲ luồng nào."""
        with self._print_lock:
            print(message, flush=True)

    def start(self) -> None:
        """Khởi động tầng TCP TRƯỚC rồi mới khởi động tầng UDP.

        [TẠI SAO PHẢI START TCP TRƯỚC UDP?]:
        1. Nếu cổng 5000 đang bận và tự đổi sang 5001, `transport.start()` sẽ cập nhật
           `state.my_tcp_port = 5001` trước khi UDP bắt đầu phát gói `HELLO|...|5001|online`.
        2. Đảm bảo ngay khi máy khác vừa thấy gói UDP `HELLO` và bấm `/chat` ngay lập tức,
           socket TCP của mình ĐÃ sẵn sàng `listen()` rồi, không bị lỗi Connection Refused!
        """
        actual_port = self.transport.start()
        try:
            self.discovery.start()
        except Exception:
            self.transport.stop()  # Nếu bind UDP lỗi thì dọn luôn TCP đã mở trước đó
            raise
        self._started = True

        lan_ip = get_primary_lan_ip()
        if actual_port != self.requested_tcp_port:
            self.output(
                f"[*] Cổng TCP {self.requested_tcp_port} đang bận, tự động chuyển sang cổng {actual_port}."
            )
        self.output(f"[*] Người dùng: {self.state.my_name} ({lan_ip})")
        self.output(f"[*] Đang lắng nghe trên cổng TCP {actual_port}")
        self.output(f"[*] Đang quảng bá trạng thái hiện diện trên cổng UDP {self.discovery.udp_port}")
        self.output(f"[*] Thư mục lưu tệp nhận: {self.transport.downloads_dir}")
        self.output("[*] Gõ /help để xem danh sách lệnh, /list để xem người dùng trực tuyến.")

    def stop(self) -> None:
        """Dừng UDP trước (gửi GOODBYE báo rời mạng) rồi mới đóng các kết nối TCP."""
        if not self._started:
            return
        self._started = False
        self.discovery.stop()
        self.transport.stop()

    # ------------------------------------------------------------------
    # PHÂN TÍCH VÀ THỰC THI LỆNH TỪ NGƯỜI DÙNG (MỤC 4.1)
    # ------------------------------------------------------------------

    def handle_line(self, raw_line: str) -> bool:
        """Xử lý 1 dòng người dùng vừa gõ xong. Trả về `False` khi người dùng chọn `/quit`."""
        text = raw_line.rstrip("\r\n")
        stripped = text.strip()
        if not stripped:
            return True  # Bấm Enter trống thì bỏ qua

        # Quy ước mục 4.1: bắt đầu bằng '/' là lệnh; ngược lại là tin nhắn trò chuyện
        if stripped.startswith("/"):
            return self._handle_command(stripped)

        # Nếu đang ở trong khung chat nhóm -> gửi khung GMSG tới tất cả thành viên nhóm
        current_group = self.state.get_current_group()
        if current_group is not None:
            ok, sent_cnt, failed, err = self.transport.send_group_message(current_group, text)
            if ok:
                self.output(f"[#{current_group} | {self.state.my_name}] {text}")
                if sent_cnt == 0 and not failed:
                    self.output(
                        f"[*] Hiện chưa có thành viên nào khác trực tuyến trong nhóm #{current_group}."
                    )
                for item in failed:
                    self.output(f"[!] Không gửi được tin nhóm tới {item}")
            elif err:
                self.output(f"[!] {err}")
            return True

        # Ngược lại -> gửi khung MSG cho đối tác trò chuyện 1-1 hiện tại
        ok, err = self.transport.send_chat_message(text)
        if ok:
            self.output(f"[{self.state.my_name}] {text}")
        elif err:
            self.output(f"[!] {err}")
        return True

    def _handle_command(self, line: str) -> bool:
        """Tách tên lệnh và tham số (split tối đa 1 lần để giữ nguyên đường dẫn tệp có dấu cách)."""
        parts = line.split(None, 1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd == "/list":
            self._cmd_list()
        elif cmd == "/chat":
            self._cmd_chat(arg)
        elif cmd == "/group":
            self._cmd_group(arg)
        elif cmd == "/send":
            self._cmd_send(arg)
        elif cmd == "/leave":
            self._cmd_leave()
        elif cmd == "/status":
            self._cmd_status(arg)
        elif cmd == "/help":
            self.output(HELP_TEXT)
        elif cmd in ("/quit", "/exit"):
            self.output("[*] Đang thoát chương trình...")
            return False
        else:
            # Mục 5.3: Lệnh không hợp lệ -> hiển thị thông báo trợ giúp ngắn
            self.output(
                f"[!] Lệnh không hợp lệ: '{cmd}'. Gõ /help để xem danh sách các lệnh hỗ trợ."
            )
        return True

    def _cmd_list(self) -> None:
        """Lệnh `/list`: In danh sách người dùng trực tuyến kèm số thứ tự, IP:cổng và trạng thái."""
        peers = self.state.list_online_peers(record_snapshot=True)
        if not peers:
            self.output("[*] Hiện chưa phát hiện người dùng nào khác trực tuyến.")
            return

        active_key, _, _ = self.state.get_current_partner()
        lines: list[str] = []
        for idx, (peer, unread_count) in enumerate(peers, start=1):
            tags: list[str] = []
            if peer.peer_key == active_key:
                tags.append("đang trò chuyện")
            if unread_count > 0:
                tags.append(f"{unread_count} tin chưa đọc")
            suffix = f" ({', '.join(tags)})" if tags else ""
            lines.append(
                f"  {idx}. {peer.name} ({peer.ip}:{peer.tcp_port}) {peer.status}{suffix}"
            )
        self.output("\n".join(lines))

    def _cmd_chat(self, target: str) -> None:
        """Lệnh `/chat <tên|số>`: Mở hoặc chuyển cuộc trò chuyện 1-1 và xả hết tin chưa đọc."""
        if not target:
            self.output("[!] Cú pháp: /chat <tên|số thứ tự>. Ví dụ: /chat Minh hoặc /chat 1")
            return

        peer, err = self.state.resolve_peer_target(target)
        if err is not None or peer is None:
            self.output(f"[!] {err}")
            return

        ok, msg, unread = self.transport.open_chat(peer)
        if not ok:
            self.output(f"[!] {msg}")
            return

        if unread:
            # Hiển thị theo đúng mẫu mục 4.2 của đề bài
            lines = [f"[*] Đã chuyển sang {peer.name} – {len(unread)} tin chưa đọc:"]
            for item in unread:
                lines.append(f"[{item.sender}] {item.text}")
            self.output("\n".join(lines))
        else:
            self.output(f"[*] {msg}")

    def _cmd_group(self, target: str) -> None:
        """Lệnh `/group` (xem danh sách nhóm) hoặc `/group <tên|số>` (tạo/vào nhóm)."""
        if not target:
            self._cmd_group_list()
            return

        group_name, err = self.state.resolve_group_target(target)
        if err is not None or group_name is None:
            self.output(f"[!] {err}")
            return

        group, newly_joined, unread = self.state.join_group(group_name, switch_active=True)
        if group is None:
            self.output("[!] Tên nhóm không hợp lệ.")
            return

        # Nếu vừa mới tham gia nhóm -> phát ngay gói UDP HELLO kèm tên nhóm mới
        if newly_joined:
            self.discovery.trigger_broadcast()

        members = self.state.get_group_members(group)
        member_names = [f"{self.state.my_name} (bạn)"] + [m.name for m in members]
        if unread:
            lines = [
                f"[*] Đã chuyển sang nhóm #{group} ({len(member_names)} thành viên: {', '.join(member_names)}) "
                f"– {len(unread)} tin chưa đọc:"
            ]
            for item in unread:
                lines.append(f"[#{group} | {item.sender}] {item.text}")
            self.output("\n".join(lines))
        else:
            action = "Đã vào" if newly_joined else "Đã chuyển sang"
            self.output(
                f"[*] {action} nhóm #{group} ({len(member_names)} thành viên: {', '.join(member_names)})"
            )

    def _cmd_group_list(self) -> None:
        """In danh sách các nhóm chat đang có trong mạng LAN kèm tên các thành viên."""
        groups = self.state.list_all_groups(record_snapshot=True)
        if not groups:
            self.output(
                "[*] Chưa có nhóm chat nào trong mạng LAN. Gõ /group <tên_nhóm> để tạo và vào nhóm."
            )
            return

        active_group = self.state.get_current_group()
        lines: list[str] = ["[*] Danh sách nhóm chat:"]
        for idx, (name, joined, member_names, unread) in enumerate(groups, start=1):
            tags: list[str] = []
            if name == active_group:
                tags.append("đang mở")
            elif joined:
                tags.append("đã tham gia")
            if unread > 0:
                tags.append(f"{unread} tin chưa đọc")
            suffix = f" [{', '.join(tags)}]" if tags else ""
            lines.append(
                f"  {idx}. #{name} ({len(member_names)} thành viên: {', '.join(member_names)}){suffix}"
            )
        self.output("\n".join(lines))

    def _cmd_send(self, filepath: str) -> None:
        """Lệnh `/send <file>`: Gọi `transport.start_file_send()` để đẩy tệp trong luồng nền."""
        if not filepath:
            self.output("[!] Cú pháp: /send <đường_dẫn_tệp>. Ví dụ: /send slides.pdf")
            return
        ok, msg = self.transport.start_file_send(filepath)
        if not ok:
            self.output(f"[!] {msg}")

    def _cmd_leave(self) -> None:
        """Lệnh `/leave`: Nếu đang trong nhóm thì rời hẳn nhóm; nếu chat 1-1 thì gửi `BYE|` đóng chat."""
        current_group = self.state.get_current_group()
        if current_group is not None:
            group, left = self.state.leave_group_membership(current_group)
            if left and group is not None:
                self.discovery.trigger_broadcast()  # Báo cho các thành viên khác biết ta đã rời nhóm
                self.output(f"[*] Đã rời khỏi nhóm #{group}.")
            return
        ok, msg = self.transport.leave_chat()
        prefix = "[*]" if ok else "[!]"
        self.output(f"{prefix} {msg}")

    def _cmd_status(self, new_status: str) -> None:
        """Lệnh `/status <online|away>`: Đổi trạng thái và đánh thức luồng UDP quảng bá ngay."""
        normalized = new_status.lower()
        if normalized not in VALID_STATUSES:
            self.output("[!] Trạng thái không hợp lệ. Cú pháp: /status <online|away>")
            return
        self.state.set_my_status(normalized)
        self.discovery.trigger_broadcast()
        self.output(f"[*] Đã đổi trạng thái của bạn thành: {normalized}")

    # ------------------------------------------------------------------
    # VÒNG LẶP NHẬP LIỆU KHÔNG GIÁN ĐOẠN (PROMPT_TOOLKIT + PATCH_STDOUT)
    # ------------------------------------------------------------------

    def _bottom_toolbar_text(self) -> str:
        """Tạo nội dung thanh trạng thái ở dòng cuối màn hình (tự cập nhật mỗi 1 giây)."""
        current_group = self.state.get_current_group()
        if current_group is not None:
            member_count = len(self.state.get_group_members(current_group)) + 1
            target_part = f"Nhóm: #{current_group} ({member_count} TV)"
        else:
            _, _, partner_name = self.state.get_current_partner()
            target_part = f"Đối tác: {partner_name or 'Chưa chọn'}"
        online = self.state.online_count()
        unread = self.state.total_unread_count()
        unread_part = f" | Chưa đọc: {unread}" if unread > 0 else ""
        return (
            f" {self.state.my_name} [{self.state.my_status}] | TCP:{self.state.my_tcp_port}"
            f" | {target_part} | Trực tuyến: {online}{unread_part} | /help "
        )

    def run_interactive(self) -> None:
        """[LUỒNG 1/6 - Main]: Chạy vòng lặp tương tác chính, đảm bảo luôn gọi `stop()` khi thoát."""
        configure_console_utf8()
        self.start()
        try:
            # Chỉ bật prompt_toolkit khi stdin/stdout là màn hình terminal thật (TTY)
            if sys.stdin.isatty() and sys.stdout.isatty():
                if self._run_prompt_toolkit_loop():
                    return
            self._run_plain_stdin_loop()
        finally:
            self.stop()  # Dù thoát bằng /quit hay Ctrl+D/lỗi -> luôn đóng sạch socket & gửi GOODBYE

    def _run_prompt_toolkit_loop(self) -> bool:
        """[TRỌNG TÂM MỤC 4.3a - 15% ĐIỂM]: Nhập liệu không bị gián đoạn khi có tin đến."""
        try:
            from prompt_toolkit import PromptSession
            from prompt_toolkit.patch_stdout import patch_stdout
        except ImportError:
            self.output(
                "[!] Chưa cài đặt thư viện 'prompt_toolkit'. "
                "Hãy chạy 'pip install prompt_toolkit' để nhập liệu không bị gián đoạn."
            )
            return False

        try:
            session: PromptSession[str] = PromptSession()
            # `with patch_stdout():` tự động bọc `sys.stdout` để mọi lệnh `print()` từ
            # các luồng nền hiển thị gọn lên phía trên dấu nhắc `> ` mà không làm mất chữ đang gõ!
            with patch_stdout():
                while True:
                    try:
                        line = session.prompt(
                            "> ",
                            bottom_toolbar=self._bottom_toolbar_text,
                            refresh_interval=1.0,  # Tự làm mới thanh trạng thái mỗi giây
                        )
                    except KeyboardInterrupt:
                        self.output("[*] Nhấn /quit để thoát chương trình.")
                        continue
                    except EOFError:
                        self.output("[*] Đang thoát chương trình...")
                        break

                    if not self.handle_line(line):
                        break
            return True
        except Exception as exc:
            self.output(
                f"[!] Terminal hiện tại không hỗ trợ đầy đủ prompt_toolkit ({exc}). "
                "Chuyển sang chế độ dòng lệnh cơ bản."
            )
            return False

    def _run_plain_stdin_loop(self) -> None:
        """Chế độ dự phòng đọc từ `input()` chuẩn (dùng cho test tự động qua pipe stdin)."""
        while True:
            try:
                line = input("> ")
            except KeyboardInterrupt:
                self.output("[*] Nhấn /quit để thoát chương trình.")
                continue
            except EOFError:
                break

            if not self.handle_line(line):
                break
