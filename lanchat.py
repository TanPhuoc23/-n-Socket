"""Chat và gửi tệp ngang hàng qua LAN. Chạy với --help để xem tham số."""
import argparse
import os
import socket
import sys
import threading
import time
from collections import defaultdict
from contextlib import contextmanager, suppress
from itertools import count
from pathlib import Path, PureWindowsPath


def background(target, *args):
    threading.Thread(target=target, args=args, daemon=True).start()


def fields(*parts):
    return ("|".join(map(str, parts)) + "|").encode()


def read_field(reader):
    data = bytearray()
    while len(data) <= 1024:
        char = reader.read(1)
        if char == b"|":
            return data.decode()
        if not char:
            raise EOFError("Socket đã đóng.")
        data.extend(char)
    raise ValueError("Header quá dài.")


def read_size(reader):
    size = int(read_field(reader))
    if size < 0:
        raise ValueError("Kích thước âm.")
    return size


def transfer(reader, write, size, progress=None):
    done, previous = 0, 0
    while done < size:
        block = reader.read(min(65536, size - done))
        if not block:
            raise EOFError("Dữ liệu bị ngắt giữa chừng.")
        write(block)
        done += len(block)
        step = done * 4 // size
        if progress and previous < step < 4:
            progress(step * 25)
        previous = step


def receive_file(reader, name, filename, size, log):
    reserved = getattr(os.path, "isreserved", lambda n: PureWindowsPath(n).is_reserved())
    if filename in (".", "..") or (os.name == "nt" and
            (":" in filename or filename.rstrip(" .") != filename or reserved(filename))):
        raise ValueError("Tên tệp không hợp lệ.")
    dest = Path("downloads") / filename
    dest.parent.mkdir(exist_ok=True)
    for i in count():
        path = dest if not i else dest.with_name(f"{dest.stem}_{i}{dest.suffix}")
        try:
            output = path.open("xb")
            break
        except FileExistsError:
            continue
    try:
        with output:
            log(f"[*] Đang nhận {path.name} ({size} B) từ {name}...")
            transfer(reader, output.write, size)
    except (OSError, EOFError):
        path.unlink()
        raise
    log(f"[*] Đã nhận xong: {path}")


@contextmanager
def keyboard():
    if os.name == "nt":
        import msvcrt
        os.system("")  # Enable ANSI erase-line in the Windows console.
        def key():
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):
                msvcrt.getwch()
                return None
            return ch
        yield key
    else:
        import termios
        import tty
        old = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin.fileno())
        try:
            def key():
                ch = sys.stdin.read(1)
                if ch == "\x1b":
                    sys.stdin.read(2)
                    return None
                return ch
            yield key
        finally:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)


class Terminal:
    def __init__(self):
        self.lock = threading.Lock()
        self.draft = ""
        self.typing = False

    def redraw(self):
        print("\r\033[K> " + self.draft, end="", flush=True)

    def log(self, text):
        with self.lock:
            print(("\r\033[K" if self.typing else "") + text, flush=True)
            if self.typing:
                self.redraw()

    def lines(self):
        if not sys.stdin.isatty():
            yield from (line.rstrip("\r\n") for line in sys.stdin)
            return
        with keyboard() as key:
            while True:
                with self.lock:
                    self.draft, self.typing = "", True
                    self.redraw()
                while True:
                    ch = key()
                    with self.lock:
                        if ch in ("", "\x03", "\r", "\n"):
                            self.typing = False
                            print("\r\033[K", end="", flush=True)
                            break
                        if ch in ("\b", "\x7f"):
                            self.draft = self.draft[:-1]
                        elif ch and ch.isprintable():
                            self.draft += ch
                        else:
                            continue
                        self.redraw()
                if ch in ("", "\x03"):
                    return
                yield self.draft


HELP = """Lệnh LAN Chat
  /list                   Xem người đang trực tuyến
  /chat <tên|số>          Chọn người trò chuyện
  <nội dung>              Gửi tin nhắn
  /send "<đường dẫn>"      Đề nghị gửi tệp
  y / n / Enter           Đồng ý hoặc từ chối khi có lời mời tải tệp
  /leave                  Rời cuộc trò chuyện
  /status <online|away>    Đổi trạng thái
  /help                   Xem lại các lệnh
  /quit                   Thoát chương trình"""


class Chat:
    def __init__(self, name, log):
        self.name, self.log, self.status = name, log, "online"
        self.lock = threading.RLock()
        self.peers, self.chats = {}, {}
        self.unread = defaultdict(list)
        self.listed, self.partner = [], None
        self.offer = None
        self.changed, self.stopped = threading.Event(), threading.Event()

    def broadcast(self, udp, address, port):
        while not self.stopped.is_set():
            self.changed.clear()
            with suppress(OSError):
                udp.sendto(f"HELLO|{self.name}|{port}|{self.status}".encode(), address)
            self.changed.wait(3)

    def discover(self, udp):
        while not self.stopped.is_set():
            try:
                data, (ip, _) = udp.recvfrom(2048)
                tag, name, port, status = data.decode().strip().split("|")
                port = int(port)
                if tag == "HELLO" and name != self.name and name and 0 < port <= 65535 and status in ("online", "away"):
                    with self.lock:
                        fresh = name not in self.peers
                        self.peers[name] = ((ip, port), status, time.monotonic())
                    if fresh:
                        self.log(f"[*] {name} ({ip}) đã trực tuyến [{status}].")
            except (ValueError, OSError):
                pass
            with self.lock:
                expired = [n for n, (_, _, seen) in self.peers.items() if time.monotonic() - seen > 10]
                for name in expired:
                    del self.peers[name]
                    self.drop(name)
                    self.log(f"[*] {name} đã ngoại tuyến.")

    def drop(self, name, expected=None):
        with self.lock:
            sock = self.chats.get(name)
            if sock is None or (expected is not None and expected is not sock):
                return
            del self.chats[name]
            if self.partner == name:
                self.partner = None
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
            sock.close()

    def accept(self, server):
        while not self.stopped.is_set():
            try:
                sock, _ = server.accept()
            except OSError:
                return
            background(self.receive, sock)

    def receive(self, sock, name=None):
        outgoing = name is not None
        try:
            with sock, sock.makefile("rb") as reader:
                if not outgoing:
                    if read_field(reader) != "INTRO":
                        return
                    name = read_field(reader)
                while True:
                    cmd = read_field(reader)
                    if outgoing and cmd == "INTRO":
                        if read_field(reader) != name:
                            return
                    elif cmd == "MSG":
                        size = read_size(reader)
                        data = reader.read(size)
                        if len(data) != size:
                            raise EOFError("Tin nhắn chưa đủ byte.")
                        text = data.decode(errors="replace")
                        with self.lock:
                            if name not in self.chats:
                                # The original client expects INTRO before the first reply.
                                if not outgoing:
                                    sock.sendall(fields("INTRO", self.name))
                                self.chats[name] = sock
                            if self.partner == name:
                                self.log(f"[{name}] {text}")
                            else:
                                self.unread[name].append(text)
                                self.log(f"[*] Tin mới từ {name} ({len(self.unread[name])} tin chưa đọc)")
                    elif cmd == "OFFER" and not outgoing:
                        self.receive_offer(sock, reader, name)
                        return
                    else:  # BYE or unknown frame
                        return
        except (EOFError, OSError, ValueError) as exc:
            if not self.stopped.is_set():
                self.log(f"[!] Kết nối với {name or 'peer'} đã dừng: {exc}")
        finally:
            with self.lock:
                if name == self.partner and self.chats.get(name) is sock:
                    self.log(f"[*] {name} đã đóng cuộc trò chuyện.")
                self.drop(name, sock)

    def select(self, arg):
        with self.lock:
            names = self.listed or list(self.peers)
            if arg.isdecimal() and 1 <= int(arg) <= len(names):
                arg = names[int(arg) - 1]
            if arg not in self.peers:
                raise ValueError("Hãy gõ /list rồi chọn /chat <tên|số>.")
            address = self.peers[arg][0]
            exists = arg in self.chats
        if not exists:
            sock = socket.create_connection(address, timeout=5)
            try:
                sock.sendall(fields("INTRO", self.name))
                sock.settimeout(None)
            except OSError:
                sock.close()
                raise
            with self.lock:
                if arg not in self.chats:
                    self.chats[arg] = sock
                    background(self.receive, sock, arg)
                else:
                    sock.close()
        with self.lock:
            if arg not in self.chats:
                raise ConnectionError("Đối tác đã ngắt kết nối.")
            self.partner = arg
            pending = self.unread.pop(arg, [])
            self.log(f"[*] Đã kết nối với {arg} ({address[0]}:{address[1]}) · {len(pending)} tin chưa đọc.")
            for text in pending:
                self.log(f"[{arg}] {text}")

    def receive_offer(self, sock, reader, sender):
        filename = Path(read_field(reader)).name or "received_file"
        size = read_size(reader)
        decision = threading.Event()
        decision.accepted = False
        with self.lock:
            if self.offer is not None or self.stopped.is_set():
                sock.sendall(b"NO|")
                return
            self.offer = decision
            self.log(f"{sender} muốn gửi {filename!r} ({size} B). Tải về? [y/N]")
        decision.wait(45)
        with self.lock:
            if self.offer is decision:
                self.offer = None
            accepted = decision.accepted
        sock.sendall(b"YES|" if accepted else b"NO|")
        if accepted:
            sock.settimeout(15)
            receive_file(reader, sender, filename, size, self.log)
            sock.sendall(b"DONE|")
        else:
            self.log(f"Đã bỏ qua tệp {filename!r}.")

    def send_file(self, path, address):
        try:
            with path.open("rb") as source, socket.create_connection(address, timeout=10) as sock:
                size = os.fstat(source.fileno()).st_size
                sock.sendall(fields("INTRO", self.name, "OFFER", path.name.replace("|", "_"), size))
                self.log(f"Đang chờ người nhận đồng ý tải {path.name!r}.")
                with sock.makefile("rb") as reader:
                    sock.settimeout(50)
                    if read_field(reader) != "YES":
                        self.log(f"Người nhận không tải {path.name!r}.")
                        return
                    sock.settimeout(15)
                    transfer(source, sock.sendall, size, lambda n: self.log(f"[*] Đang gửi {path.name} ... {n}%"))
                    if read_field(reader) != "DONE":
                        raise ValueError("Thiếu xác nhận đã lưu tệp.")
                self.log(f"[*] Đã gửi {path.name} ({size} B) ... 100%.")
        except (OSError, EOFError, ValueError) as exc:
            self.log(f"[!] Gửi tệp thất bại: {exc}")

    def command(self, line):
        with self.lock:
            if self.offer is not None and line.strip().lower() in ("y", "n", ""):
                decision, self.offer = self.offer, None
                decision.accepted = line.strip().lower() == "y"
                decision.set()
                return
        parts = line.strip().split(maxsplit=1)
        if not parts:
            return
        cmd, arg = parts[0].lower(), parts[1] if len(parts) == 2 else ""
        if cmd == "/chat":
            self.select(arg)
            return
        with self.lock:
            name = self.partner
            if cmd == "/list":
                self.listed = list(self.peers)
                rows = [f"  {i}. {n} ({addr[0]}) {status}"
                        for i, (n, (addr, status, _)) in enumerate(self.peers.items(), 1)]
                self.log("\n".join(rows) or "[*] Chưa thấy người dùng nào.")
            elif cmd == "/status" and arg in ("online", "away"):
                self.status = arg
                self.changed.set()
                self.log(f"[*] Trạng thái: {arg}")
            elif cmd == "/quit":
                self.stopped.set()
            elif cmd == "/leave":
                if name:
                    with suppress(OSError):
                        self.chats[name].sendall(b"BYE|")
                    self.drop(name)
                self.log("[*] Bạn hiện không ở trong cuộc trò chuyện nào.")
            elif cmd == "/help" or (cmd.startswith("/") and cmd != "/send"):
                self.log(HELP)
            elif not name:
                self.log("[!] Hãy chọn người nhận bằng /chat <tên|số>.")
            elif cmd == "/send":
                if not arg:
                    raise ValueError("Dùng /send <đường dẫn>.")
                background(self.send_file, Path(arg.strip('"')), self.peers[name][0])
            else:
                data = line.encode()
                try:
                    self.chats[name].sendall(fields("MSG", len(data)) + data)
                except OSError:
                    self.drop(name)
                    raise
                self.log(f"[{self.name}] {line}")

    def run(self, args, terminal):
        with socket.socket() as server, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            for sock in (server, udp):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                with suppress(OSError):
                    udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            udp.bind(("", args.udp_port))
            udp.settimeout(1)
            server.bind(("", args.port))
            server.listen(20)
            port = server.getsockname()[1]
            self.log(f"[*] Đang lắng nghe TCP {port}, quảng bá UDP {args.udp_port}.")
            self.log(HELP)
            background(self.accept, server)
            background(self.broadcast, udp, (args.bcast, args.udp_port), port)
            background(self.discover, udp)
            try:
                for line in terminal.lines():
                    try:
                        self.command(line)
                    except (ValueError, OSError) as exc:
                        self.log(f"[!] {exc}")
                    if self.stopped.is_set():
                        break
            finally:
                self.stopped.set()
                self.changed.set()
                with self.lock:
                    for name, sock in list(self.chats.items()):
                        with suppress(OSError):
                            sock.sendall(b"BYE|")
                        self.drop(name)
                self.log("[*] Tạm biệt!")


def main():
    parser = argparse.ArgumentParser(description="LAN Chat & File Sharing (P2P)")
    parser.add_argument("--name", required=True)
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--udp-port", type=int, default=9999)
    parser.add_argument("--bcast", default="255.255.255.255")
    args = parser.parse_args()
    name = args.name.strip()
    if not name or "|" in name or not name.isprintable():
        parser.error("Tên phải có nội dung và không chứa dấu | hoặc ký tự điều khiển.")
    term = Terminal()
    Chat(name, term.log).run(args, term)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
