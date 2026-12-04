# lanchat.py
import argparse
import os
import socket
import sys
import threading
import time

# ---------------------------------------------------------------------------
# Đọc từng phím không cần nhấn Enter (Hỗ trợ Windows & Linux/macOS)
# ---------------------------------------------------------------------------
if os.name == "nt":
    import msvcrt

    os.system("")  # Bật hỗ trợ mã thoát ANSI (\033[K) trên Windows Console

    def get_key():
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            msvcrt.getwch()
            return None
        return ch

    def setup_terminal():
        return None

    def restore_terminal(_):
        pass
else:
    import termios
    import tty

    def get_key():
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            sys.stdin.read(2)
            return None
        return ch

    def setup_terminal():
        old = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin.fileno())
        return old

    def restore_terminal(old):
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)


# ---------------------------------------------------------------------------
# Hàm hỗ trợ đóng khung (TCP Framing) và định dạng dung lượng
# ---------------------------------------------------------------------------
def recv_field(sock: socket.socket, max_len: int = 1024) -> str:
    """Đọc từng byte cho tới ký tự '|' để tách một trường header."""
    buf = bytearray()
    while True:
        ch = sock.recv(1)
        if not ch:
            raise ConnectionError("Socket đã đóng.")
        if ch == b"|":
            return buf.decode("utf-8")
        buf.extend(ch)
        if len(buf) > max_len:
            raise ValueError("Header vượt quá độ dài cho phép.")


def recv_exact(sock: socket.socket, size: int) -> bytes:
    """Lặp recv() cho đến khi nhận đủ chính xác `size` byte."""
    buf = bytearray()
    while len(buf) < size:
        chunk = sock.recv(min(4096, size - len(buf)))
        if not chunk:
            raise ConnectionError("Mất kết nối trước khi nhận đủ dữ liệu.")
        buf.extend(chunk)
    return bytes(buf)


def format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


# ---------------------------------------------------------------------------
# Trạng thái toàn cục được bảo vệ bởi Lock
# ---------------------------------------------------------------------------
PROMPT = "> "
CLEAR_LINE = "\r\033[K"

screen_lock = threading.Lock()
state_lock = threading.Lock()

input_buffer = ""
running = True
my_name = ""
my_tcp_port = 5000
my_status = "online"
status_trigger = threading.Event()

# {name: {"ip": str, "port": int, "status": str, "last_seen": float}}
online_users = {}
last_listed_names = []

# Kết nối TCP trò chuyện đang mở: {peer_name: {"sock": socket, "lock": Lock}}
chat_conns = {}
current_partner = None
unread_messages = {}  # {peer_name: [str, ...]}


def show_line(text: str) -> None:
    """Xóa dòng nhập hiện tại, in thông báo phía trên và vẽ lại văn bản đang gõ."""
    with screen_lock:
        sys.stdout.write(CLEAR_LINE)
        sys.stdout.write(text + "\n")
        sys.stdout.write(PROMPT + input_buffer)
        sys.stdout.flush()


def send_tcp_packet(peer_name: str, data: bytes) -> bool:
    """Gửi dữ liệu qua kết nối TCP trò chuyện hiện có với peer_name."""
    with state_lock:
        entry = chat_conns.get(peer_name)
    if not entry:
        return False
    try:
        with entry["lock"]:
            entry["sock"].sendall(data)
        return True
    except OSError:
        with state_lock:
            chat_conns.pop(peer_name, None)
        return False


# ---------------------------------------------------------------------------
# Luồng 2 & 3: UDP Broadcaster (3s) & UDP Listener (Timeout 10s)
# ---------------------------------------------------------------------------
def make_udp_socket(udp_port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind(("", udp_port))
    return sock


def udp_broadcaster(udp_sock: socket.socket, bcast_ip: str, udp_port: int) -> None:
    while running:
        with state_lock:
            st = my_status
        msg = f"HELLO|{my_name}|{my_tcp_port}|{st}".encode("utf-8")
        try:
            udp_sock.sendto(msg, (bcast_ip, udp_port))
        except OSError:
            pass
        status_trigger.wait(timeout=3.0)
        status_trigger.clear()


def udp_listener(udp_sock: socket.socket) -> None:
    global current_partner
    udp_sock.settimeout(1.0)
    while running:
        try:
            data, addr = udp_sock.recvfrom(1024)
            msg = data.decode("utf-8", errors="replace").strip()
            parts = msg.split("|")
            if len(parts) == 4 and parts[0] == "HELLO":
                peer_name = parts[1]
                peer_port = int(parts[2])
                peer_status = parts[3]

                if peer_name == my_name:
                    continue

                is_new = False
                with state_lock:
                    if peer_name not in online_users:
                        is_new = True
                    online_users[peer_name] = {
                        "ip": addr[0],
                        "port": peer_port,
                        "status": peer_status,
                        "last_seen": time.time(),
                    }
                if is_new:
                    show_line(f"[*] {peer_name} ({addr[0]}) đã trực tuyến [{peer_status}].")
        except socket.timeout:
            pass
        except (OSError, ValueError):
            if not running:
                break

        # Kiểm tra timeout 10 giây
        now = time.time()
        timed_out = []
        active_dropped = False
        with state_lock:
            for uname, info in list(online_users.items()):
                if now - info["last_seen"] > 10.0:
                    timed_out.append(uname)
                    del online_users[uname]
                    entry = chat_conns.pop(uname, None)
                    if entry:
                        try:
                            entry["sock"].close()
                        except OSError:
                            pass
                    if current_partner == uname:
                        current_partner = None
                        active_dropped = True

        for uname in timed_out:
            show_line(f"[*] {uname} đã ngoại tuyến.")
        if active_dropped:
            show_line("[!] Đối tác trò chuyện hiện tại đã ngoại tuyến. Quay lại dấu nhắc chính.")


# ---------------------------------------------------------------------------
# Luồng 4 & 5: TCP Acceptor & TCP Receiver (một luồng nhận cho mỗi kết nối)
# ---------------------------------------------------------------------------
def tcp_receiver(conn: socket.socket, addr: tuple) -> None:
    global current_partner
    peer_name = None
    is_chat_socket = False

    try:
        # Nhận gói định danh mở đầu để biết kết nối thuộc về peer nào
        first_cmd = recv_field(conn)
        if first_cmd != "INTRO":
            return
        peer_name = recv_field(conn)

        while running:
            cmd = recv_field(conn)

            if cmd == "MSG":
                if not is_chat_socket:
                    is_chat_socket = True
                    with state_lock:
                        if peer_name not in chat_conns:
                            chat_conns[peer_name] = {"sock": conn, "lock": threading.Lock()}

                length = int(recv_field(conn))
                text = recv_exact(conn, length).decode("utf-8", errors="replace")

                with state_lock:
                    active = (current_partner == peer_name)
                    if not active:
                        unread_messages.setdefault(peer_name, []).append(text)
                        unread_cnt = len(unread_messages[peer_name])
                    else:
                        unread_cnt = 0

                if active:
                    show_line(f"[{peer_name}] {text}")
                else:
                    show_line(f"[*] Tin nhắn mới từ {peer_name} ({unread_cnt} tin chưa đọc)")

            elif cmd == "FILE":
                raw_filename = recv_field(conn)
                filename = os.path.basename(raw_filename) or "received_file"
                file_size = int(recv_field(conn))

                os.makedirs("downloads", exist_ok=True)
                save_path = os.path.join("downloads", filename)
                base, ext = os.path.splitext(save_path)
                idx = 1
                while os.path.exists(save_path):
                    save_path = f"{base}_{idx}{ext}"
                    idx += 1

                show_line(f"[*] Đang nhận tệp '{os.path.basename(save_path)}' ({format_size(file_size)}) từ {peer_name}...")
                remaining = file_size
                try:
                    with open(save_path, "wb") as f:
                        while remaining > 0:
                            chunk = recv_exact(conn, min(4096, remaining))
                            f.write(chunk)
                            remaining -= len(chunk)
                    show_line(f"[*] Đã nhận xong tệp '{os.path.basename(save_path)}' -> lưu tại {save_path}")
                except Exception:
                    if os.path.exists(save_path):
                        os.remove(save_path)
                    show_line(f"[!] Lỗi: Quá trình nhận tệp '{filename}' từ {peer_name} bị gián đoạn (đã xóa tệp lỗi).")
                break  # Kết nối truyền tệp kết thúc sau khi nhận xong tệp

            elif cmd == "BYE":
                break

    except (ConnectionError, OSError, ValueError):
        pass
    finally:
        if peer_name and is_chat_socket:
            dropped_current = False
            with state_lock:
                existing = chat_conns.get(peer_name)
                if existing and existing["sock"] is conn:
                    del chat_conns[peer_name]
                if current_partner == peer_name:
                    current_partner = None
                    dropped_current = True
            if dropped_current and running:
                show_line(f"[*] {peer_name} đã đóng cuộc trò chuyện. Quay lại dấu nhắc chính.")
        try:
            conn.close()
        except OSError:
            pass


def tcp_acceptor(server_sock: socket.socket) -> None:
    while running:
        try:
            conn, addr = server_sock.accept()
            threading.Thread(
                target=tcp_receiver, args=(conn, addr), daemon=True
            ).start()
        except OSError:
            if not running:
                break


# ---------------------------------------------------------------------------
# Luồng 6: File Sender (một luồng độc lập cho mỗi lần gửi tệp)
# ---------------------------------------------------------------------------
def file_sender_worker(peer_name: str, peer_ip: str, peer_port: int, filepath: str) -> None:
    if not os.path.isfile(filepath):
        show_line(f"[!] Không tìm thấy tệp: {filepath}")
        return

    filename = os.path.basename(filepath).replace("|", "_")
    file_size = os.path.getsize(filepath)
    size_label = format_size(file_size)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(10.0)
    try:
        sock.connect((peer_ip, peer_port))
        sock.settimeout(None)
        header = f"INTRO|{my_name}|FILE|{filename}|{file_size}|".encode("utf-8")
        sock.sendall(header)

        sent = 0
        last_pct = -1
        with open(filepath, "rb") as f:
            while True:
                chunk = f.read(4096)
                if not chunk:
                    break
                sock.sendall(chunk)
                sent += len(chunk)
                if file_size > 0:
                    pct = int((sent * 100) / file_size)
                    if pct >= last_pct + 25 and pct < 100:
                        last_pct = (pct // 25) * 25
                        show_line(f"[*] Đang gửi {filename} ({size_label}) ... {last_pct}%")

        show_line(f"[*] Đang gửi {filename} ({size_label}) ... 100% Hoàn tất.")
    except OSError as e:
        show_line(f"[!] Truyền tệp '{filename}' thất bại: {e}")
    finally:
        try:
            sock.close()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Xử lý kết nối trò chuyện & các lệnh CLI
# ---------------------------------------------------------------------------
def ensure_chat_connection(peer_name: str) -> tuple:
    """Đảm bảo có kết nối TCP tới peer_name. Trả về (ok, ip, port)."""
    with state_lock:
        info = online_users.get(peer_name)
        existing = chat_conns.get(peer_name)

    if not info:
        return False, None, None

    if existing:
        return True, info["ip"], info["port"]

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(5.0)
    try:
        sock.connect((info["ip"], info["port"]))
        sock.settimeout(None)
        sock.sendall(f"INTRO|{my_name}|".encode("utf-8"))
        with state_lock:
            chat_conns[peer_name] = {"sock": sock, "lock": threading.Lock()}
        threading.Thread(
            target=tcp_receiver, args=(sock, (info["ip"], info["port"])), daemon=True
        ).start()
        return True, info["ip"], info["port"]
    except OSError:
        try:
            sock.close()
        except OSError:
            pass
        return False, info["ip"], info["port"]


def print_help() -> None:
    show_line(
        "Danh sách lệnh:\n"
        "  /list                 - Hiển thị danh sách người dùng trực tuyến\n"
        "  /chat <name|number>   - Mở cuộc trò chuyện với người dùng được chọn\n"
        "  <any text>            - Gửi tin nhắn đến đối tác trò chuyện hiện tại\n"
        "  /send <file>          - Gửi một tệp đến đối tác trò chuyện hiện tại\n"
        "  /leave                - Đóng cuộc trò chuyện hiện tại\n"
        "  /status <online|away> - Thay đổi trạng thái của bạn\n"
        "  /help                 - Hiển thị tất cả các lệnh\n"
        "  /quit                 - Thoát chương trình"
    )


def handle_command(line: str) -> bool:
    global current_partner, my_status, last_listed_names
    parts = line.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd == "/quit":
        with state_lock:
            peers = list(chat_conns.keys())
        for p in peers:
            send_tcp_packet(p, b"BYE|")
        return False

    elif cmd == "/help":
        print_help()

    elif cmd == "/list":
        with state_lock:
            snapshot = list(online_users.items())
            last_listed_names = [u for u, _ in snapshot]
        if not snapshot:
            show_line("[*] Hiện chưa phát hiện người dùng nào khác trực tuyến.")
        else:
            lines = []
            for idx, (uname, info) in enumerate(snapshot, start=1):
                lines.append(f"  {idx}. {uname} ({info['ip']}) {info['status']}")
            show_line("\n".join(lines))

    elif cmd == "/status":
        if arg not in ("online", "away"):
            show_line("[!] Cú pháp: /status <online|away>")
        else:
            with state_lock:
                my_status = arg
            status_trigger.set()
            show_line(f"[*] Đã cập nhật trạng thái thành: {arg}")

    elif cmd == "/leave":
        with state_lock:
            partner = current_partner
            current_partner = None
            entry = chat_conns.pop(partner, None) if partner else None
        if partner:
            if entry:
                try:
                    with entry["lock"]:
                        entry["sock"].sendall(b"BYE|")
                    entry["sock"].close()
                except OSError:
                    pass
            show_line(f"[*] Đã rời khỏi cuộc trò chuyện với {partner}.")
        else:
            show_line("[*] Bạn hiện không ở trong cuộc trò chuyện nào.")

    elif cmd == "/chat":
        if not arg:
            show_line("[!] Cú pháp: /chat <name|number>")
            return True

        target_name = None
        with state_lock:
            if arg.isdigit():
                idx = int(arg) - 1
                if 0 <= idx < len(last_listed_names):
                    target_name = last_listed_names[idx]
                else:
                    names = list(online_users.keys())
                    if 0 <= idx < len(names):
                        target_name = names[idx]
            else:
                target_name = arg

        if not target_name or target_name == my_name:
            show_line("[!] Người dùng không hợp lệ. Hãy gõ /list để kiểm tra.")
            return True

        ok, ip, port = ensure_chat_connection(target_name)
        if not ok:
            show_line(f"[!] Không thể kết nối tới {target_name} (người dùng đã ngoại tuyến hoặc từ chối kết nối).")
            return True

        with state_lock:
            current_partner = target_name
            pending = unread_messages.pop(target_name, [])

        if pending:
            show_line(f"[*] Đã chuyển sang {target_name} – {len(pending)} tin chưa đọc:")
            for m in pending:
                show_line(f"[{target_name}] {m}")
        else:
            show_line(f"[*] Đã kết nối với {target_name} ({ip}:{port})")

    elif cmd == "/send":
        if not arg:
            show_line("[!] Cú pháp: /send <đường_dẫn_tệp>")
            return True
        with state_lock:
            partner = current_partner
            info = online_users.get(partner) if partner else None
        if not partner or not info:
            show_line("[!] Hãy chọn đối tác bằng lệnh /chat <name|number> trước khi gửi tệp.")
            return True
        threading.Thread(
            target=file_sender_worker,
            args=(partner, info["ip"], info["port"], arg),
            daemon=True,
        ).start()

    else:
        show_line("[!] Lệnh không hợp lệ. Gõ /help để xem danh sách lệnh.")

    return True


def main():
    global my_name, my_tcp_port, input_buffer, running

    parser = argparse.ArgumentParser(description="LAN Chat & File Sharing (P2P)")
    parser.add_argument("--name", required=True, help="Tên hiển thị của bạn")
    parser.add_argument("--port", type=int, default=5000, help="Cổng TCP lắng nghe (mặc định: 5000)")
    parser.add_argument("--udp-port", type=int, default=9999, help="Cổng UDP quảng bá (mặc định: 9999)")
    parser.add_argument("--bcast", default="255.255.255.255", help="Địa chỉ UDP Broadcast")
    args = parser.parse_args()

    my_name = args.name.strip()
    my_tcp_port = args.port

    # Khởi tạo TCP listening socket
    tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tcp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    tcp_sock.bind(("0.0.0.0", my_tcp_port))
    tcp_sock.listen(20)

    # Khởi tạo UDP socket
    udp_sock = make_udp_socket(args.udp_port)

    print(f"[*] Đang lắng nghe trên cổng TCP {my_tcp_port}")
    print(f"[*] Đang quảng bá trạng thái hiện diện trên cổng UDP {args.udp_port}")

    threading.Thread(target=tcp_acceptor, args=(tcp_sock,), daemon=True).start()
    threading.Thread(target=udp_broadcaster, args=(udp_sock, args.bcast, args.udp_port), daemon=True).start()
    threading.Thread(target=udp_listener, args=(udp_sock,), daemon=True).start()

    old_term = setup_terminal()
    sys.stdout.write(PROMPT)
    sys.stdout.flush()

    try:
        while running:
            ch = get_key()
            if ch is None:
                continue

            if ch in ("\r", "\n"):
                with screen_lock:
                    text = input_buffer
                    input_buffer = ""
                    sys.stdout.write(CLEAR_LINE)
                    sys.stdout.flush()

                stripped = text.strip()
                if not stripped:
                    with screen_lock:
                        sys.stdout.write(PROMPT)
                        sys.stdout.flush()
                    continue

                if stripped.startswith("/"):
                    if not handle_command(stripped):
                        break
                else:
                    with state_lock:
                        partner = current_partner
                    if not partner:
                        show_line("[!] Chưa chọn đối tác trò chuyện. Dùng /list và /chat <name|number>.")
                    else:
                        payload = text.encode("utf-8")
                        frame = f"MSG|{len(payload)}|".encode("utf-8") + payload
                        if send_tcp_packet(partner, frame):
                            show_line(f"[{my_name}] {text}")
                        else:
                            show_line(f"[!] Mất kết nối với {partner}. Dùng /chat {partner} để kết nối lại.")

                with screen_lock:
                    sys.stdout.write(PROMPT)
                    sys.stdout.flush()

            elif ch in ("\b", "\x7f"):
                with screen_lock:
                    if input_buffer:
                        input_buffer = input_buffer[:-1]
                        sys.stdout.write("\b \b")
                        sys.stdout.flush()

            elif ch == "\x03":
                with screen_lock:
                    sys.stdout.write("\n")
                    sys.stdout.flush()
                break

            elif ch.isprintable():
                with screen_lock:
                    input_buffer += ch
                    sys.stdout.write(ch)
                    sys.stdout.flush()
    finally:
        running = False
        status_trigger.set()
        restore_terminal(old_term)
        try:
            tcp_sock.close()
            udp_sock.close()
        except OSError:
            pass
        print("[*] Tạm biệt!")


if __name__ == "__main__":
    main()