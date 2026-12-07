"""Chat và gửi tệp ngang hàng qua LAN (hỗ trợ 1-1 và nhóm). Chạy với --help để xem tham số."""
# HƯỚNG DẪN ĐỌC CHO NGƯỜI MỚI
# Dòng bắt đầu bằng # là chú thích để đọc, Python bỏ qua khi chạy.
# import nạp thư viện; def khai báo hàm (một nhóm lệnh có tên); class gom dữ liệu và hàm.
# Phần thụt lề sau dấu : thuộc về khối lệnh đó. Không tùy ý xóa khoảng trắng đầu dòng.
# self là đối tượng đang được dùng. self.peers nghĩa là bảng peers của phiên Chat này.
# = gán giá trị; == so sánh bằng; is kiểm tra cùng đối tượng; None nghĩa là chưa có giá trị.
# True/False là đúng/sai; if/elif/else rẽ nhánh; for/while lặp; return rời hàm.
# try chạy thao tác có thể lỗi; except xử lý lỗi; finally luôn dọn dẹp; raise phát sinh lỗi.
# with tự dọn tài nguyên hoặc nhả khóa khi ra khỏi khối, kể cả khi có lỗi.
# Chuỗi (str) dùng để biểu diễn chữ. Socket gửi byte, nên cần encode()/decode() để chuyển đổi.
# Ví dụ khởi động: python lanchat.py --name An --port 5001
# Luồng chính nhận bàn phím; các luồng nền tìm peer, nhận chat và truyền tệp.
# Nạp argparse để đọc các tham số bạn gõ khi chạy, ví dụ --name An và --port 5001.
# ==============================================================================
# Các tiêu đề lớn bên dưới đánh dấu phần code mỗi thành viên phụ trách.
# ==============================================================================

# PHÂN CÔNG ĐỒ ÁN LAN CHAT CHO 3 THÀNH VIÊN
# THÀNH VIÊN 1: Terminal, các lệnh người dùng và khởi chạy chương trình.
# THÀNH VIÊN 2: UDP tìm peer, trạng thái online và quản lý kết nối.
# THÀNH VIÊN 3: TCP, chat 1-1/nhóm và gửi/nhận tệp.
import argparse
import json
import sqlite3
import secrets
# Nạp os để làm việc với hệ điều hành, loại máy Windows và thông tin tệp.

import os
# Nạp socket để tạo các đầu kết nối mạng TCP và UDP.

import socket
# Nạp sys để đọc bàn phím (stdin) và ghi ra terminal (stdout).

import sys
# Nạp threading để chạy nhiều công việc cùng lúc, ví dụ vừa nhận tin vừa chờ bạn gõ.

import threading
# Nạp time để đo khoảng thời gian đã trôi qua.

import time
# defaultdict(list) tạo danh sách rỗng tự động khi gặp một tên người dùng chưa có.

from collections import defaultdict

from contextlib import closing, contextmanager, suppress
# count() sinh các số 0, 1, 2... để tìm tên tệp chưa bị trùng.

from itertools import count
# Path thao tác đường dẫn và tệp; PureWindowsPath hỗ trợ kiểm tra tên dành riêng trên Windows.

from pathlib import Path, PureWindowsPath


# ======================================================================
# THÀNH VIÊN 1 — GIAO DIỆN, LỆNH VÀ LỊCH SỬ
# ======================================================================
@contextmanager
# Chọn cách đọc phím theo hệ điều hành và khôi phục thiết lập khi dùng xong. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
def keyboard():
    # nt là mã nhận diện Windows; nhánh else phía dưới dùng cho Linux/macOS.
    if os.name == "nt":
        # Thư viện có sẵn trên Windows, hỗ trợ đọc ngay một phím mà không đợi Enter.
        import msvcrt
        # Khởi tạo hỗ trợ mã ANSI để xóa dòng đang nhập trên Windows Console.

        os.system("")
        # Hàm cục bộ trả một phím; chỉ dùng bên trong phần cấu hình bàn phím. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

        def key():
            # Chờ rồi lấy một ký tự Unicode từ bàn phím, hỗ trợ chữ có dấu.
            ch = msvcrt.getwch()
            # Phím đặc biệt như phím mũi tên trả về mã mở đầu riêng, không phải nội dung tin nhắn.
            if ch in ("\x00", "\xe0"):
                # Đọc bỏ mã thứ hai của phím đặc biệt để nó không lọt vào tin nhắn.
                msvcrt.getwch()
                # None biểu thị không có giá trị để xử lý ở lần này.
                return None
            # Trả ký tự vừa đọc cho vòng lặp nhập liệu.
            return ch
        # Cấp hàm key cho khối with keyboard(); khi khối with kết thúc, phần dọn dẹp phía sau được chạy.

        yield key
    else:
        # Thư viện cấu hình terminal trên Linux/macOS.
        import termios
        # Thư viện giúp bật chế độ đọc từng ký tự trên Linux/macOS.

        import tty
        # Lưu thiết lập terminal hiện tại để khôi phục khi thoát.

        old = termios.tcgetattr(sys.stdin)
        # Bật chế độ nhận phím ngay, không đợi người dùng nhấn Enter.
        tty.setcbreak(sys.stdin.fileno())
        try:
            # Hàm cục bộ trả một phím; chỉ dùng bên trong phần cấu hình bàn phím. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
            def key():
                # Đọc một ký tự từ đầu vào tiêu chuẩn.
                ch = sys.stdin.read(1)
                # ESC thường mở đầu một chuỗi mã phím đặc biệt của terminal.
                if ch == "\x1b":
                    # Đọc bỏ hai ký tự tiếp theo của chuỗi phím đặc biệt.
                    sys.stdin.read(2)
                    # None biểu thị không có giá trị để xử lý ở lần này.
                    return None
                # Trả ký tự vừa đọc cho vòng lặp nhập liệu.
                return ch
            # Cấp hàm key cho khối with keyboard(); khi khối with kết thúc, phần dọn dẹp phía sau được chạy.

            yield key
        finally:
            # Khôi phục cấu hình terminal đã lưu, tránh để cửa sổ bị kẹt chế độ đọc từng phím.
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)
# Lớp quản lý màn hình và dòng đang nhập; mỗi đối tượng có bản nháp và khóa riêng.


class Terminal:
    # Hàm khởi tạo tự chạy khi tạo một đối tượng; chuẩn bị các biến thuộc đối tượng đó. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
    def __init__(self, prompt=lambda: "> "):
        # Khóa màn hình: chỉ một luồng được in hoặc sửa dòng đang nhập tại một thời điểm.
        self.lock = threading.Lock()
        # Lưu bản nháp đang gõ, ban đầu là chuỗi rỗng.
        self.draft = ""
        # Cờ False cho biết hiện không vẽ dòng nhập đang gõ.
        self.typing = False
        # Hàm trả về chuỗi dấu nhắc hiện tại (ví dụ "> ", "[An] > ", hoặc "[Nhóm:An,Bình] > ").
        self.prompt = prompt
    # Vẽ lại một dòng nhập sau khi nó bị xóa hoặc có ký tự mới. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def redraw(self, prompt):
        # \r đưa con trỏ về đầu dòng, \033[K xóa phần còn lại. In lại dấu nhắc và bản nháp, không xuống dòng; flush=True hiển thị ngay.
        print(f"\r\033[K{prompt}{self.draft}", end="", flush=True)
    # In thông báo mà vẫn giữ lại bản nháp người dùng đang gõ. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def log(self, text):
        # Lấy dấu nhắc trước khóa màn hình để tránh chờ ngược với luồng nhận tin.
        prompt = self.prompt()
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            # Nếu đang gõ thì xóa dòng nhập, sau đó in thông báo mới ở dòng đó.
            print(("\r\033[K" if self.typing else "") + text, flush=True)
            # Nếu người dùng vẫn đang gõ, cần vẽ lại phần đã nhập sau thông báo.
            if self.typing:
                # Vẽ lại dấu nhắc và nội dung bản nháp.
                self.redraw(prompt)
    # Sinh từng dòng người dùng nhập; yield trả một dòng rồi tạm dừng hàm tới lần lấy tiếp. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def lines(self):
        # Nếu đầu vào là pipe hoặc tệp, đọc từng dòng thay vì chờ phím; bộ kiểm thử dùng cách này.
        if not sys.stdin.isatty():
            # Lần lượt trả từng dòng đầu vào, bỏ ký tự xuống dòng ở cuối bằng rstrip.
            yield from (line.rstrip("\r\n") for line in sys.stdin)
            return
        # Lấy hàm đọc phím thích hợp với hệ điều hành; khôi phục terminal khi thoát khối.
        with keyboard() as key:
            while True:
                prompt = self.prompt()
                # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
                with self.lock:
                    # Bắt đầu một dòng nhập mới: xóa bản nháp và bật cờ đang gõ.
                    self.draft, self.typing = "", True
                    # Vẽ lại dấu nhắc và nội dung bản nháp.
                    self.redraw(prompt)
                while True:
                    # Chờ một phím mới; các luồng nhận tin vẫn chạy trong lúc chờ.
                    ch = key()
                    prompt = self.prompt()
                    # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
                    with self.lock:
                        # Kết thúc dòng khi gặp hết đầu vào, Ctrl+C (mã 03), hoặc Enter (CR/LF).
                        if ch in ("", "\x03", "\r", "\n"):
                            # Cờ False cho biết hiện không vẽ dòng nhập đang gõ.
                            self.typing = False
                            # Xóa dòng nhập vừa hoàn tất, chuẩn bị để hiển thị kết quả xử lý.
                            print("\r\033[K", end="", flush=True)
                            break
                        # Hai mã phím xóa thường gặp: Backspace và Delete.
                        if ch in ("\b", "\x7f"):
                            # [:-1] cắt chuỗi từ đầu tới trước ký tự cuối, tức xóa ký tự vừa gõ gần nhất.
                            self.draft = self.draft[:-1]
                        # Chỉ thêm ký tự có thể hiển thị; bỏ qua các ký tự điều khiển khác.
                        elif ch and ch.isprintable():
                            # Nối ký tự mới vào cuối bản nháp.
                            self.draft += ch
                        else:
                            continue
                        # Vẽ lại dấu nhắc và nội dung bản nháp.
                        self.redraw(prompt)
                # Hết đầu vào hoặc Ctrl+C thì kết thúc vòng nhập liệu.
                if ch in ("", "\x03"):
                    return
                # Trả nguyên dòng đã gõ cho chương trình xử lý lệnh hoặc gửi tin.
                yield self.draft
# Chuỗi ba dấu ngoặc kép cho phép viết nhiều dòng; các dòng bên trong là nội dung được in ra terminal.


HELP = """Lệnh LAN Chat
  /list                     Xem người đang trực tuyến
  /chat <tên|số>            Chọn 1 người để trò chuyện riêng
  /group <tên1,tên2|all>    Kết nối nhóm (theo tên, số thứ tự hoặc tất cả)
  <nội dung>                Gửi tin nhắn (1-1 hoặc cả nhóm)
  /send "<đường dẫn>"       Gửi tệp qua TCP (1-1 hoặc cả nhóm)
  /download <số>            Tải tệp đính kèm từ phiên bản cũ
  y / n / Enter             Đồng ý hoặc từ chối khi có lời mời tải tệp
  /leave                    Rời cuộc trò chuyện hoặc nhóm hiện tại
  /status <online|away>     Đổi trạng thái
  /help                     Xem lại các lệnh
  /quit                     Thoát chương trình"""
# Lớp Chat gom trạng thái người dùng và các chức năng mạng vào cùng một đối tượng.


# Đọc cấu hình từ dòng lệnh, kiểm tra tên và khởi chạy ứng dụng. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.


def main():
    # Tạo bộ đọc tham số dòng lệnh; argparse tự cung cấp --help cho cách chạy chương trình.
    parser = argparse.ArgumentParser(description="LAN Chat & File Sharing (P2P)")
    parser.add_argument("--name")
    parser.add_argument("--port", type=int)
    # Cổng tìm người mặc định 9999; các phiên phải dùng cùng cổng UDP để nhận presence của nhau.
    parser.add_argument("--udp-port", type=int, default=9999)
    # Địa chỉ broadcast mặc định dùng để gửi HELLO tới mạng LAN.
    parser.add_argument("--bcast", default="255.255.255.255")
    parser.add_argument("--ui", action="store_true", help="Mở cửa sổ LAN Chat trên desktop")
    # Đọc tham số từ dòng lệnh và lưu vào args; tham số thiếu/sai được argparse thông báo.
    args = parser.parse_args()
    desktop = args.ui or getattr(sys, "frozen", False)
    if args.port is None:
        args.port = 0 if desktop else 5000
    if desktop:
        from lanchat_desktop import launch
        launch(args, Chat)
        return
    if args.name is None:
        parser.error("Chế độ terminal cần --name <tên>")
    # Bỏ khoảng trắng thừa trước và sau tên.
    name = args.name.strip()
    # Tên phải có nội dung, không chứa dấu phân cách | hay ký tự điều khiển.
    if not name or "|" in name or not name.isprintable():
        # Hiển thị thông báo tên không hợp lệ và kết thúc bằng lỗi tham số.
        parser.error("Tên phải có nội dung và không chứa dấu | hoặc ký tự điều khiển.")
    # Tạo đối tượng quản lý việc nhập và in trên màn hình.
    term = Terminal()
    # Tạo đối tượng Chat và gắn dấu nhắc động của Chat vào Terminal.
    chat = Chat(name, term.log)
    folder = Path.home() / ".lanchat"
    folder.mkdir(exist_ok=True)
    chat.enable_history(folder / "history.sqlite3")
    term.prompt = chat.prompt
    # Bắt đầu lắng nghe và xử lý bàn phím.
    chat.run(args, term)


class Chat:
    # ======================================================================
    # Điều khiển phiên chat
    # ======================================================================
    # Hàm khởi tạo tự chạy khi tạo một đối tượng; chuẩn bị các biến thuộc đối tượng đó. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
    def __init__(self, name, log):
        # Lưu tên, hàm in thông báo và trạng thái khởi đầu online vào đối tượng.
        self.name, self.log, self.status = name, log, "online"
        # RLock cho phép cùng một luồng giữ lại khóa nhiều lần, cần vì các hàm có thể gọi nhau khi đã khóa.
        self.lock = threading.RLock()
        # Hai dictionary (bảng tra theo khóa): peers chứa người online, chats chứa socket đang dùng, đều tra bằng tên.
        self.peers, self.chats = {}, {}
        # Với mỗi tên người gửi, lưu một list (danh sách) các tin chưa đọc theo thứ tự.
        self.unread = defaultdict(list)
        # listed nhớ thứ tự /list gần nhất; partner là tên đối tác chat 1-1, group là tập thành viên nhóm đang kết nối.
        self.listed, self.partner, self.group = [], None, set()
        self.history_path = None
        # Đánh dấu không còn lời mời chờ trả lời.
        self.offer = None
        self.receiving = {}
        self.on_progress = None
        # Hai tín hiệu liên lạc giữa luồng: changed báo đổi trạng thái, stopped báo cần thoát.
        self.changed, self.stopped = threading.Event(), threading.Event()

    # Trả về dấu nhắc hiển thị trạng thái trò chuyện hiện tại (đơn, nhóm hoặc mặc định). Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def prompt(self):
        with self.lock:
            if self.partner:
                return f"[{self.partner}] > "
            if self.group:
                return f"[Nhóm:{','.join(sorted(self.group))}] > "
        return "> "

    def enable_history(self, path):
        # Mỗi dòng thuộc về một tên đăng nhập. SQLite tự khóa khi hai phiên cùng ghi.
        self.history_path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY, owner TEXT, room TEXT, sender TEXT,
                body TEXT, created INTEGER)""")
            db.execute("""CREATE TABLE IF NOT EXISTS attachments (
                message_id INTEGER PRIMARY KEY, token TEXT, size INTEGER, saved TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS shares (
                token TEXT PRIMARY KEY, owner TEXT, recipient TEXT, path TEXT, size INTEGER, modified INTEGER)""")
            db.execute("CREATE INDEX IF NOT EXISTS by_room ON messages(owner, room, id)")

    def remember(self, room, sender, body):
        if self.history_path is None:
            return
        try:
            with closing(sqlite3.connect(self.history_path)) as db, db:
                db.execute("INSERT INTO messages(owner,room,sender,body,created) VALUES (?,?,?,?,?)",
                           (self.name, json.dumps(room), sender, body, int(time.time())))
        except sqlite3.Error as exc:
            self.log(f"[!] Không lưu được lịch sử: {exc}")

    def history(self, room, after=0):
        with closing(sqlite3.connect(self.history_path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(
                "SELECT id,sender,body,created,token,size,saved FROM messages LEFT JOIN attachments ON message_id=id WHERE owner=? AND room=? AND id>? ORDER BY id LIMIT 200",
                (self.name, json.dumps(room), after))]

    # Đầu vào là một dòng chữ; ưu tiên trả lời y/N cho lời mời, rồi xử lý lệnh hoặc tin. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def command(self, line):
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            # Khi có lời mời: y đồng ý; n hoặc Enter trống từ chối. Các lệnh và tin khác vẫn xử lý bình thường.
            if self.offer is not None and line.strip().lower() in ("y", "n", ""):
                # Lấy lời mời cần trả lời rồi xóa trạng thái chờ để không trả lời trùng.
                decision, self.offer = self.offer, None
                # strip bỏ khoảng trắng, lower chuyển thành chữ thường, == trả về True chỉ khi câu trả lời là y.
                decision.accepted = line.strip().lower() == "y"
                # Bật tín hiệu để luồng đang wait() thức dậy và đọc lựa chọn.
                decision.set()
                return
        # Bỏ khoảng trắng đầu/cuối rồi tách thành tối đa 2 phần: lệnh và toàn bộ đối số còn lại.
        parts = line.strip().split(maxsplit=1)
        # Nếu chỉ nhấn Enter mà không có lời mời thì bỏ qua dòng rỗng.
        if not parts:
            return
        # Lấy tên lệnh viết thường và đối số; thiếu đối số thì dùng chuỗi rỗng.
        cmd, arg = parts[0].lower(), parts[1] if len(parts) == 2 else ""
        if arg and cmd in ("/list", "/quit", "/leave", "/help"):
            raise ValueError(f"{cmd} không nhận đối số. Gõ /help để xem cú pháp.")
        # Các lệnh thiết lập kết nối được xử lý trước khối giữ khóa chung vì việc mở socket có thể mất vài giây.
        if cmd == "/chat":
            # Gọi hàm chọn hoặc kết nối tới người được nhập bằng tên/số.
            self.select(arg)
            return
        if cmd == "/group":
            # Gọi hàm thiết lập kết nối nhóm tới nhiều người cùng lúc.
            self.select_group(arg)
            return
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            # Ghi nhận người đang chọn (1-1) hoặc danh sách thành viên nhóm hiện tại.
            name = self.partner
            members = sorted(self.group)
            # Xử lý yêu cầu hiển thị danh sách online.
            if cmd == "/list":
                # Ghi nhớ thứ tự tên hiện tại, để /chat <số> hoặc /group <số> khớp với danh sách vừa in.
                self.listed = list(self.peers)
                # Tạo một dòng cho mỗi người. enumerate(..., 1) đánh số từ 1, addr[0] lấy IP từ địa chỉ TCP.
                rows = [
                    f"  {i}. {n} ({addr[0]}) {status}"
                    for i, (n, (addr, status, _)) in enumerate(self.peers.items(), 1)
                ]
                # Ghép các dòng bằng ký tự xuống dòng; danh sách rỗng thì hiện thông báo chưa thấy ai.
                self.log("\n".join(rows) or "[*] Chưa thấy người dùng nào.")
                return [(n, addr[0], status) for n,(addr,status,_) in self.peers.items()]
            # Chỉ chấp nhận hai trạng thái được giao thức hỗ trợ.
            elif cmd == "/status" and arg in ("online", "away"):
                # Lưu trạng thái mới của mình.
                self.status = arg
                # Đánh thức luồng broadcaster để phát trạng thái ngay, hoặc để thoát khi đang dừng.
                self.changed.set()
                self.log(f"[*] Trạng thái: {arg}")
            # Xử lý lệnh thoát chương trình.
            elif cmd == "/quit":
                # Bật cờ dừng cho các vòng lặp mạng và vòng lặp chính.
                self.stopped.set()
            # Đóng kết nối với đối tác đang chọn hoặc rời khỏi nhóm hiện tại.
            elif cmd == "/leave":
                if name:
                    with suppress(OSError):
                        self.chats[name].sendall(b"BYE|")
                    self.drop(name)
                    self.log(f"[*] Đã rời cuộc trò chuyện với {name}.")
                elif members:
                    for m in members:
                        with suppress(OSError):
                            self.chats[m].sendall(b"BYE|")
                        self.drop(m)
                    self.log(f"[*] Đã rời khỏi nhóm ({', '.join(members)}).")
                else:
                    self.log("[*] Bạn hiện không ở trong cuộc trò chuyện nào.")
            elif cmd == "/download" and self.history_path:
                background(self.file_job,self.download,int(arg))
            elif cmd.startswith("/") and cmd not in ("/send", "/help"):
                raise ValueError("Lệnh hoặc đối số chưa đúng. Gõ /help để xem cú pháp.")
            elif cmd == "/help":
                # In toàn bộ danh sách chức năng đã định nghĩa trong biến HELP.
                self.log(HELP)
            # Nếu chưa chọn người nhận (1-1) và cũng chưa vào nhóm thì chưa thể chat hoặc gửi tệp.
            elif not name and not members:
                self.log(
                    "[!] Hãy chọn người nhận bằng /chat <tên|số> hoặc /group <tên1,tên2|all>."
                )
            # Xử lý yêu cầu đề nghị gửi tệp (cho 1 người hoặc song song cho cả nhóm).
            elif cmd == "/send":
                # Kiểm tra người dùng đã điền đường dẫn sau /send chưa.
                if not arg:
                    raise ValueError("Dùng /send <đường dẫn>.")
                # Bỏ dấu ngoặc kép bao quanh đường dẫn rồi kiểm tra tệp tồn tại trước khi gửi.
                filepath = Path(arg.strip('"'))
                if not filepath.is_file():
                    raise ValueError(f"Không tìm thấy tệp: {filepath}")
                targets = [name] if name else members
                for target in targets:
                    if target not in self.peers:
                        self.log(f"[!] {target} đã ngoại tuyến.")
                    else:
                        # Gửi tệp ở luồng riêng để chat không bị chặn.
                        background(
                            self.send_file, filepath, self.peers[target][0], target
                        )
            else:
                self.send_text(line, name, members)

    # Khởi tạo socket, chạy các luồng mạng và xử lý bàn phím tới khi người dùng thoát. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def run(self, args, terminal):
        # Tạo listener TCP và socket UDP IPv4. SOCK_DGRAM là UDP; socket mặc định ở đây dùng TCP.
        with socket.socket() as server, socket.socket(
            socket.AF_INET, socket.SOCK_DGRAM
        ) as udp:
            # Áp dụng cấu hình dùng chung cho cả hai socket.
            for sock in (server, udp):
                # Bật tùy chọn tái sử dụng địa chỉ, hỗ trợ khởi động lại và chia sẻ cổng UDP theo quy tắc hệ điều hành.
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            # Kiểm tra hệ điều hành có hỗ trợ tùy chọn dùng chung cổng hay không.
            if hasattr(socket, "SO_REUSEPORT"):
                # Nếu thao tác trong khối gặp OSError thì bỏ qua lỗi đó, ví dụ socket đã đóng.
                with suppress(OSError):
                    # Cho phép nhiều phiên lắng nghe cùng cổng UDP nếu hệ điều hành hỗ trợ.
                    udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            # Cho phép socket UDP gửi gói tới địa chỉ quảng bá của mạng.
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            # Gắn socket vào cổng UDP chung; IP rỗng nghĩa là nhận trên mọi giao diện IPv4 của máy.
            udp.bind(("", args.udp_port))
            # Nhận UDP chờ tối đa 1 giây để vòng lặp còn có cơ hội quét người hết hạn.
            udp.settimeout(1)
            # Gắn listener vào cổng TCP được chọn trên mọi giao diện IPv4 của máy.
            server.bind(("", args.port))
            # Bắt đầu lắng nghe, với hàng đợi tối đa gợi ý 20 kết nối chưa được accept.
            server.listen(20)
            # Lấy cổng TCP thực tế. Nếu cấu hình --port 0, hệ điều hành tự chọn một cổng còn trống.
            port = server.getsockname()[1]
            self.log(f"[*] Đang lắng nghe TCP {port}, quảng bá UDP {args.udp_port}.")
            if isinstance(terminal, Terminal):
                self.log(HELP)
            # Khởi chạy luồng chờ các kết nối TCP mới.
            background(self.accept, server)
            # Khởi chạy luồng quảng bá định kỳ, cho người khác biết cổng TCP của mình.
            background(self.broadcast, udp, (args.bcast, args.udp_port), port)
            # Khởi chạy luồng nhận presence và cập nhật danh sách online.
            background(self.discover, udp)
            try:
                # Nhận lần lượt từng dòng sau khi người dùng nhấn Enter.
                for line in terminal.lines():
                    try:
                        # Phân tích và thực thi lệnh hoặc gửi nội dung chat.
                        self.command(line)
                    except (ValueError, OSError) as exc:
                        self.log(f"[!] {exc}")
                    # Kiểm tra xem /quit đã bật cờ dừng chưa để thoát vòng nhập.
                    if self.stopped.is_set():
                        break
            finally:
                # Bật cờ dừng cho các vòng lặp mạng và vòng lặp chính.
                self.stopped.set()
                # Đánh thức luồng broadcaster để phát trạng thái ngay, hoặc để thoát khi đang dừng.
                self.changed.set()
                # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
                # Đánh thức luồng nhận và chờ nó dọn tệp dở trước khi thoát.
                with self.lock:
                    active = list(self.receiving.items())
                for sock, finished in active:
                    with suppress(OSError):
                        sock.shutdown(socket.SHUT_RDWR)
                    finished.wait()
                with self.lock:
                    # Duyệt bản sao của các kết nối vì drop() sẽ xóa phần tử trong bảng gốc.
                    for name, sock in list(self.chats.items()):
                        # Nếu thao tác trong khối gặp OSError thì bỏ qua lỗi đó, ví dụ socket đã đóng.
                        with suppress(OSError):
                            # Gửi khung kết thúc hội thoại trước khi đóng socket.
                            sock.sendall(b"BYE|")
                        # Đóng và bỏ kết nối chat của người này nếu đang có.
                        self.drop(name)
                self.log("[*] Tạm biệt!")


    # ======================================================================
    # THÀNH VIÊN 2 — UDP VÀ QUẢN LÝ KẾT NỐI
    # ======================================================================
    # Luồng UDP gửi sự hiện diện của mình mỗi 3 giây hoặc ngay khi đổi trạng thái. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def broadcast(self, udp, address, port):
        # Lặp công việc cho tới khi tín hiệu dừng được bật.
        while not self.stopped.is_set():
            # Đưa tín hiệu thay đổi về trạng thái chưa bật trước khi gửi presence mới.
            self.changed.clear()
            # Nếu thao tác trong khối gặp OSError thì bỏ qua lỗi đó, ví dụ socket đã đóng.
            with suppress(OSError):
                # f-string chèn biến vào chuỗi. Gửi một gói UDP chứa tên, cổng TCP và trạng thái tới địa chỉ broadcast.
                udp.sendto(f"HELLO|{self.name}|{port}|{self.status}".encode(), address)
            # Chờ tối đa 3 giây; nếu /status bật changed thì thức dậy sớm để phát trạng thái mới.
            self.changed.wait(3)

    # Luồng UDP cập nhật người online và loại người không phát presence quá 10 giây. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def discover(self, udp):
        # Lặp công việc cho tới khi tín hiệu dừng được bật.
        while not self.stopped.is_set():
            try:
                # Nhận tối đa 2.048 byte UDP và IP nguồn. Dấu _ là biến dành cho cổng UDP nguồn mà ta không cần dùng.
                data, (ip, _) = udp.recvfrom(2048)
                # Giải mã UTF-8, bỏ khoảng trắng đầu/cuối rồi tách thành 4 trường theo dấu |.
                tag, name, port, status = data.decode().strip().split("|")
                # Chuyển cổng từ chữ sang số nguyên để dùng làm địa chỉ socket.
                port = int(port)
                # Chỉ nhận presence hợp lệ của người khác, có tên, cổng đúng phạm vi và trạng thái cho phép.
                if (
                    tag == "HELLO"
                    and name != self.name
                    and name
                    and 0 < port <= 65535
                    and status in ("online", "away")
                ):
                    # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
                    with self.lock:
                        # Kiểm tra tên này đã có trong bảng online chưa để chỉ báo trực tuyến ở lần đầu.
                        fresh = name not in self.peers
                        # Lưu bộ giá trị (địa chỉ TCP, trạng thái, thời điểm thấy gần nhất). monotonic đo thời gian không bị ảnh hưởng khi chỉnh đồng hồ.
                        self.peers[name] = ((ip, port), status, time.monotonic())
                    # Chỉ in thông báo người vừa xuất hiện, không in lại mỗi 3 giây.
                    if fresh:
                        self.log(f"[*] {name} ({ip}) đã trực tuyến [{status}].")
            except (ValueError, OSError):
                pass
            # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
            with self.lock:
                # List comprehension tạo danh sách tên đã im lặng quá 10 giây từ các bản ghi của peers.
                expired = [
                    n
                    for n, (_, _, seen) in self.peers.items()
                    if time.monotonic() - seen > 10
                ]
                # Xử lý từng người đã quá thời gian chờ.
                for name in expired:
                    # Xóa bản ghi người dùng khỏi danh sách online.
                    del self.peers[name]
                    # Nếu người này đang ở trong nhóm hiện tại thì thông báo rời nhóm.
                    if name in self.group:
                        self.log(f"[*] {name} đã rời khỏi nhóm.")
                    # Đóng và bỏ kết nối chat của người này nếu đang có.
                    self.drop(name)
                    self.log(f"[*] {name} đã ngoại tuyến.")

    # Luồng chờ TCP và tạo luồng nhận cho mỗi kết nối được chấp nhận. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def accept(self, server):
        # Lặp công việc cho tới khi tín hiệu dừng được bật.
        while not self.stopped.is_set():
            try:
                # Chờ một kết nối TCP mới; trả socket giao tiếp riêng, listener vẫn tiếp tục đón người khác.
                sock, _ = server.accept()
            except OSError:
                return
            # Mỗi socket có một luồng nhận riêng để nhiều người có thể gửi tới cùng lúc.
            background(self.receive, sock)

    # Hàm dùng chung để mở kết nối TCP tới một peer (nếu chưa có) và trả về địa chỉ (IP, port). Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def connect_peer(self, target):
        with self.lock:
            if target not in self.peers:
                raise ValueError(
                    f"Không tìm thấy '{target}'. Hãy gõ /list để kiểm tra."
                )
            address = self.peers[target][0]
            exists = target in self.chats
        # Chỉ mở TCP mới khi chưa có kết nối chat với đối tác.
        if not exists:
            # Thử kết nối tới IP/cổng đối tác; chờ kết nối tối đa 5 giây.
            sock = socket.create_connection(address, timeout=5)
            try:
                # Gửi tên của mình theo khung INTRO. sendall cố gửi toàn bộ dãy byte, gặp lỗi sẽ báo ngoại lệ.
                sock.sendall(fields("INTRO", self.name))
                # Cho phép kết nối chat rảnh chờ tin vô thời hạn mà không bị timeout.
                sock.settimeout(None)
            except OSError:
                # Giải phóng socket và tài nguyên hệ điều hành liên quan.
                sock.close()
                raise
            with self.lock:
                # Kiểm tra lại sau khi mở socket, vì luồng khác có thể vừa đăng ký một kết nối.
                if target not in self.chats:
                    # Đưa kết nối mới vào bảng chat.
                    self.chats[target] = sock
                    # Chạy luồng nhận trên socket vừa mở, truyền sẵn tên đối tác.
                    background(self.receive, sock, target)
                else:
                    # Giải phóng socket và tài nguyên hệ điều hành liên quan.
                    sock.close()
        with self.lock:
            if target not in self.chats:
                raise ConnectionError(f"{target} đã ngắt kết nối.")
        return address

    # Dọn một kết nối chat; expected giúp chỉ dọn đúng socket khi có nhiều luồng hoạt động. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def drop(self, name, expected=None):
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            # .get tìm socket theo tên và trả None nếu không tìm thấy.
            sock = self.chats.get(name)
            # Chỉ đóng đúng kết nối cần đóng, tránh một luồng cũ xóa nhầm kết nối mới của cùng người.
            if sock is None or (expected is not None and expected is not sock):
                return
            # Bỏ socket khỏi bảng các kết nối chat.
            del self.chats[name]
            # Nếu người sắp bị ngắt chính là đối tác đang trò chuyện thì bỏ lựa chọn đó.
            if self.partner == name:
                # Đưa phiên về trạng thái chưa chọn đối tác.
                self.partner = None
            # Loại bỏ người này khỏi nhóm hiện tại nếu đang tham gia nhóm.
            self.group.discard(name)
            # Nếu thao tác trong khối gặp OSError thì bỏ qua lỗi đó, ví dụ socket đã đóng.
            with suppress(OSError):
                # Ngừng cả gửi và nhận để đánh thức luồng đang chờ đọc socket.
                sock.shutdown(socket.SHUT_RDWR)
            # Giải phóng socket và tài nguyên hệ điều hành liên quan.
            sock.close()

    # Chọn 1 đối tác bằng tên hoặc số từ /list, mở TCP nếu cần và đọc tin đang chờ. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def select(self, arg):
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            if arg.isdecimal():
                index = int(arg) - 1
                if not 0 <= index < len(self.listed):
                    raise ValueError("Số thứ tự không có trong /list gần nhất.")
                arg = self.listed[index]
            # Từ chối chọn người không nằm trong danh sách online.
            if arg not in self.peers:
                raise ValueError(f"{arg or 'Người dùng'} chưa trực tuyến. Gõ /list để cập nhật.")
        # Đảm bảo đã có kết nối TCP tới đối tác.
        address = self.connect_peer(arg)
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            # Thoát chế độ nhóm (nếu đang ở nhóm) để chuyển sang chat 1-1.
            self.group.clear()
            if arg not in self.chats:
                raise ConnectionError(f"{arg} đã ngắt kết nối.")
            # Đặt tên đối tác hiện tại cho các tin nhắn tiếp theo.
            self.partner = arg
            # Lấy rồi xóa danh sách chưa đọc của người này; [] là kết quả dự phòng nếu chưa có tin.
            pending = self.unread.pop(arg, [])
            self.log(
                f"[*] Đã kết nối 1-1 với {arg} ({address[0]}:{address[1]}) · {len(pending)} tin chưa đọc."
            )
            # Hiển thị từng tin chưa đọc theo đúng thứ tự đã nhận.
            for text in pending:
                self.log(f"[{arg}] {text}")

    # Kết nối tới nhiều thành viên cùng lúc theo danh sách tên/số (tên1,tên2,...) hoặc 'all'. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def select_group(self, arg):
        # Chức năng nhóm mới: mở kết nối tới nhiều peer để chat và gửi tệp cùng lúc.
        # Mỗi thành viên trong nhóm vẫn là một kết nối TCP riêng.
        if not arg.strip():
            raise ValueError("Dùng /group <tên1,tên2,...> hoặc /group all.")
        with self.lock:
            names = self.listed or list(self.peers)
            # /group all chọn tất cả peer online; nếu không thì tách danh sách theo dấu phẩy.
            if arg.strip().lower() == "all":
                raw_items = list(self.peers)
            else:
                raw_items = [x.strip() for x in arg.split(",") if x.strip()]
            if not raw_items:
                raise ValueError("Chưa có người dùng nào trực tuyến để tạo nhóm.")
            # Đổi số thứ tự trong /list thành tên thật, bỏ chính mình và xác nhận peer online.
            resolved = []
            for item in raw_items:
                target = (
                    names[int(item) - 1]
                    if item.isdecimal() and 1 <= int(item) <= len(names)
                    else item
                )
                if target == self.name:
                    continue
                if target not in self.peers:
                    raise ValueError(
                        f"Không tìm thấy '{target}'. Hãy gõ /list để kiểm tra."
                    )
                resolved.append(target)
            # Loại bỏ tên trùng lặp nhưng vẫn giữ nguyên thứ tự người dùng nhập.
            targets = list(dict.fromkeys(resolved))
        if not targets:
            raise ValueError("Hãy chọn ít nhất 1 thành viên khác để kết nối nhóm.")
        # Thử kết nối từng người; một người lỗi không ngăn những kết nối khác thành công.
        connected = []
        for target in targets:
            try:
                self.connect_peer(target)
                connected.append(target)
            except (OSError, ConnectionError) as exc:
                self.log(f"[!] Không thể kết nối tới {target}: {exc}")
        if not connected:
            raise ConnectionError("Không kết nối được thành viên nào trong nhóm.")
        with self.lock:
            # Thoát chế độ chat 1-1 (nếu có) và kích hoạt nhóm mới.
            self.partner = None
            self.group = set(connected)
            self.log(
                f"[*] Đã kết nối nhóm ({len(self.group)} thành viên): {', '.join(sorted(self.group))}"
            )


    # ======================================================================
    # THÀNH VIÊN 3 — TCP, TIN NHẮN VÀ TRUYỀN TỆP
    # ======================================================================
    # Đọc khung theo thứ tự và xử lý tin nhắn đơn, tin nhắn nhóm, lời mời nhận tệp hoặc đóng hội thoại. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def receive(self, sock, name=None):
        # Nếu đã có tên truyền vào thì đây là kết nối mình chủ động mở; ngược lại phải đọc INTRO trước.
        outgoing = name is not None
        try:
            # Tạo bộ đọc byte có đệm từ socket. Khối with đóng cả reader và socket khi kết thúc.
            with sock, sock.makefile("rb") as reader:
                # Kết nối do người khác mở cần được kiểm tra và đọc tên giới thiệu.
                if not outgoing:
                    # Giao thức quy định trường đầu phải là INTRO; sai thì bỏ kết nối.
                    if read_field(reader) != "INTRO":
                        return
                    # Đọc tên người ở đầu bên kia từ trường tiếp theo.
                    name = read_field(reader)
                while True:
                    # Đọc loại khung TCP tiếp theo, ví dụ INTRO, MSG, GRP, OFFER hoặc BYE.
                    cmd = read_field(reader)
                    # Nhận lời giới thiệu trả về trên kết nối do mình mở, giữ tương thích với bản cũ.
                    if outgoing and cmd == "INTRO":
                        # Tên trả về phải trùng đối tác đã chọn, nếu khác thì dừng xử lý.
                        if read_field(reader) != name:
                            return
                    # Nhánh nhận một tin nhắn văn bản 1-1.
                    elif cmd in ("MSG", "GRP"):
                        # Tin nhóm có thêm trường danh sách thành viên trước độ dài payload.
                        members_label = read_field(reader) if cmd == "GRP" else None
                        size = read_size(reader)
                        # TCP có thể chia một khung thành nhiều gói. Bộ đọc có đệm chờ đủ byte.
                        data = reader.read(size)
                        if len(data) != size:
                            raise EOFError("Tin nhắn chưa đủ byte.")
                        text = data.decode(errors="replace")
                        with self.lock:
                            # Đăng ký kết nối nhận, để có thể dùng lại khi trả lời.
                            if name not in self.chats:
                                if not outgoing:
                                    sock.sendall(fields("INTRO", self.name))
                                self.chats[name] = sock
                            if members_label is not None:
                                room = ["group", *sorted(set(members_label.split(",")))]
                                self.remember(room, name, text)
                                self.log(f"[Nhóm ({members_label}) - {name}] {text}")
                            else:
                                self.remember(["dm", name], name, text)
                                if self.partner == name:
                                    self.log(f"[{name}] {text}")
                                else:
                                    pending = self.unread[name]
                                    pending.append(text)
                                    self.log(f"[*] Tin mới từ {name} ({len(pending)} tin chưa đọc)")
                    elif not outgoing and cmd in ("ATTACH","FETCH") and self.history_path:
                        sock.settimeout(30)
                        if cmd == "ATTACH":
                            self.receive_attachment(reader,sock,name)
                        else:
                            self.serve_file(sock,reader,name)
                        return
                    elif cmd == "FILE" and not outgoing:
                        filename = Path(read_field(reader)).name
                        size = read_size(reader)
                        sock.settimeout(15)
                        update = self.file_progress(name, filename, "Nhận")
                        finished = threading.Event()
                        with self.lock:
                            if self.stopped.is_set():
                                return
                            self.receiving[sock] = finished
                        update("0%")
                        try:
                            receive_file(reader, name, filename, size, self.log,
                                         lambda n: update(f"{n}%"))
                            sock.sendall(b"DONE|")
                        except (OSError, EOFError, ValueError) as exc:
                            update(f"Lỗi nhận tệp: {exc}")
                            raise
                        finally:
                            with self.lock:
                                self.receiving.pop(sock, None)
                                finished.set()
                        update("100%")
                        return
                    # Một kết nối nhận riêng gửi lời mời tải tệp; chuyển sang hỏi người dùng rồi kết thúc kết nối đó.
                    elif cmd == "OFFER" and not outgoing:
                        # Đọc tên và dung lượng tệp, hỏi y/N, chỉ nhận nội dung sau khi được đồng ý.
                        self.receive_offer(sock, reader, name)
                        return
                    else:  # BYE hoặc khung chưa được hỗ trợ.
                        return
        except (EOFError, OSError, ValueError, TypeError, sqlite3.Error) as exc:
            # Chỉ báo lỗi khi chương trình còn chạy, tránh in lỗi đóng socket lúc đang thoát.
            if not self.stopped.is_set():
                self.log(f"[!] Kết nối với {name or 'peer'} đã dừng: {exc}")
        finally:
            # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
            with self.lock:
                # Chỉ thông báo nếu đúng socket của đối tác hoặc thành viên nhóm hiện tại vừa kết thúc.
                if self.chats.get(name) is sock:
                    if name == self.partner:
                        self.log(f"[*] {name} đã đóng cuộc trò chuyện.")
                    elif name in self.group:
                        self.log(f"[*] {name} đã rời khỏi kết nối nhóm.")
                # Dọn kết nối này nếu nó vẫn là socket được lưu cho tên người dùng.
                self.drop(name, sock)

    def send_text(self, line, name, members):
        # Mã hóa một lần để cả hai loại khung dùng độ dài theo byte.
        data = line.encode()
        with self.lock:
            if name:
                # Nhánh gửi tin nhắn 1-1: mã hóa nguyên dòng tin nhắn sang byte UTF-8.
                try:
                    # Gửi header MSG|số_byte| theo sau là đúng các byte nội dung. Bên nhận dựa vào độ dài để tách tin.
                    self.chats[name].sendall(fields("MSG", len(data)) + data)
                except OSError:
                    # Đóng và bỏ kết nối chat của người này nếu đang có.
                    self.drop(name)
                    raise
                self.remember(["dm", name], self.name, line)
                self.log(f"[{self.name}] {line}")
                return [name]
            else:
                # Nhánh gửi tin nhắn nhóm: đóng gói khung GRP|<danh_sách_thành_viên>|<số_byte>|<nội_dung>.
                label = ",".join([self.name] + members)
                packet = fields("GRP", label, len(data)) + data
                sent_to = []
                for m in members:
                    if m not in self.chats:
                        continue
                    try:
                        self.chats[m].sendall(packet)
                        sent_to.append(m)
                    except OSError:
                        self.drop(m)
                if sent_to:
                    self.remember(["group", *sorted({self.name, *members})], self.name, line)
                    self.log(f"[Nhóm -> {','.join(sent_to)}] {line}")
                else:
                    self.log(
                        "[!] Không gửi được tin nhắn nhóm (các thành viên đã ngắt kết nối)."
                    )

                return sent_to

    # Chờ quyết định y/N từ người dùng trước khi cho bên gửi truyền nội dung tệp. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.

    def receive_offer(self, sock, reader, sender):
        # Đọc tên tệp và chỉ giữ phần tên cuối đường dẫn. Nếu tên rỗng thì dùng received_file.
        filename = Path(read_field(reader)).name or "received_file"
        # Đọc độ dài payload theo byte, không phải số chữ. Tiếng Việt có ký tự tốn nhiều byte UTF-8.
        size = read_size(reader)
        # Tạo tín hiệu để luồng nhận tệp chờ câu trả lời từ luồng nhập lệnh.
        decision = threading.Event()
        # Mặc định từ chối. accepted là thuộc tính bổ sung để giữ lựa chọn y/N.
        decision.accepted = False
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            # Từ chối thêm lời mời nếu đã có một lời mời đang chờ hoặc chương trình đang thoát.
            if self.offer is not None or self.stopped.is_set():
                # Gửi phản hồi từ chối, bên gửi sẽ dừng trước khi truyền nội dung.
                sock.sendall(b"NO|")
                return
            decision.details = f"{sender} muốn gửi {filename} ({size} B)"
            # Lưu lời mời hiện tại để command() biết câu trả lời y/N thuộc lời mời nào.
            self.offer = decision
            self.log(f"{sender} muốn gửi {filename!r} ({size} B). Tải về? [y/N]")
        # Chờ trả lời tối đa 45 giây trên luồng nhận tệp; luồng bàn phím và chat vẫn hoạt động.
        decision.wait(45)
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            # Nếu lời mời này vẫn đang chờ khi hết thời gian thì xóa nó.
            if self.offer is decision:
                # Đánh dấu không còn lời mời chờ trả lời.
                self.offer = None
            # Lấy lựa chọn đã lưu, vẫn là False nếu người dùng chưa đồng ý.
            accepted = decision.accepted
        # Gửi YES khi được chấp thuận, ngược lại gửi NO. Chưa có byte nội dung tệp nào được tải ở bước này.
        sock.sendall(b"YES|" if accepted else b"NO|")
        # Chỉ đi vào phần tải và ghi tệp nếu người nhận đã gõ y.
        if accepted:
            # Giới hạn mỗi lần chờ thao tác socket thành 15 giây khi đang truyền dữ liệu.
            sock.settimeout(15)
            # Nhận đủ nội dung và lưu tệp. Nếu lỗi, hàm dọn tệp nhận dở rồi báo ngoại lệ.
            receive_file(reader, sender, filename, size, self.log)
            # Báo bên gửi rằng ứng dụng đã lưu xong tệp, khác với chỉ gửi hết byte lên mạng.
            sock.sendall(b"DONE|")
        else:
            self.log(f"Đã bỏ qua tệp {filename!r}.")

    def file_progress(self, peer, filename, action):
        token = secrets.token_hex(8)
        def update(value):
            if self.on_progress:
                self.on_progress(token, peer, filename, action, value)
            else:
                self.log(f"{action} {filename} · {peer} · {value}")
        return update

    def send_file(self, path, address, recipient):
        update = self.file_progress(recipient, path.name, "Gửi")
        try:
            with path.open("rb") as source, socket.create_connection(address, timeout=15) as sock:
                # Lấy kích thước theo byte của chính tệp đang mở, kể cả tệp rỗng (0 byte).
                size = os.fstat(source.fileno()).st_size
                sock.sendall(fields("INTRO", self.name, "FILE", path.name.replace("|", "_"), size))
                update("0%")
                transfer(source, sock.sendall, size, lambda n: update(f"{n}%"))
                # Tạo bộ đọc có đệm để nhận các phản hồi YES/NO và DONE.
                with sock.makefile("rb") as reader:
                    # Chờ phản hồi lưu xong từ người nhận trước khi báo gửi thành công.
                    if read_field(reader) != "DONE":
                        raise ValueError("Thiếu xác nhận đã lưu tệp.")
                update("100%")
        except (OSError, EOFError, ValueError) as exc:
            update(f"Lỗi gửi tệp: {exc}")

    def record_file(self, room, sender, filename, token, size):
        with closing(sqlite3.connect(self.history_path)) as db, db:
            row = db.execute("INSERT INTO messages(owner,room,sender,body,created) VALUES (?,?,?,?,?)",
                             (self.name, json.dumps(room), sender, filename, int(time.time())))
            db.execute("INSERT INTO attachments(message_id,token,size) VALUES (?,?,?)",
                       (row.lastrowid, token, size))
            return row.lastrowid

    def receive_attachment(self, reader, sock, sender):
        length = read_size(reader)
        if length > 65536:
            raise ValueError("Thông tin tệp quá dài.")
        token, filename, size, members = json.loads(reader.read(length))
        if (not isinstance(token,str) or len(token)!=48 or not all(c in "0123456789abcdef" for c in token)
                or not isinstance(filename,str) or not filename.isprintable() or not filename
                or PureWindowsPath(filename).name != filename or filename in (".","..")
                or type(size) is not int or not 0 <= size < 2**63 or not isinstance(members,list)
                or not all(isinstance(n,str) and n.isprintable() for n in members)
                or (members and not {self.name,sender}.issubset(members))):
            raise ValueError("Thông tin tệp không hợp lệ.")
        room = ["group",*sorted(set(members))] if members else ["dm",sender]
        number = self.record_file(room,sender,filename,token,size)
        sock.sendall(b"OK|")
        self.log(f"[*] Tin mới từ {sender}: {filename} ({size} B). Tải bằng /download {number}")

    def serve_file(self, sock, reader, recipient):
        token = read_field(reader)
        with closing(sqlite3.connect(self.history_path)) as db:
            share = db.execute("SELECT path,size,modified FROM shares WHERE token=? AND owner=? AND recipient=?",
                               (token,self.name,recipient)).fetchone()
        if not share:
            sock.sendall(b"NO|")
            return
        with open(share[0],"rb") as source:
            stat = os.fstat(source.fileno())
            if (stat.st_size,stat.st_mtime_ns) != share[1:]:
                sock.sendall(b"NO|")
                return
            sock.settimeout(30)
            sock.sendall(fields("DATA",stat.st_size))
            transfer(source,sock.sendall,stat.st_size)

    def download(self, number):
        with closing(sqlite3.connect(self.history_path)) as db, db:
            row = db.execute("""SELECT sender,body,token,size,saved FROM messages JOIN attachments
                ON message_id=id WHERE id=? AND owner=? AND sender!=owner""",(number,self.name)).fetchone()
            if not row:
                raise ValueError("Không tìm thấy tệp đính kèm.")
            sender,filename,token,size,saved = row
            if saved and Path(saved).is_file():
                return saved
            with self.lock:
                if sender not in self.peers:
                    raise ValueError(f"{sender} đang ngoại tuyến.")
                address = self.peers[sender][0]
            with socket.create_connection(address,timeout=15) as sock, sock.makefile("rb") as reader:
                sock.sendall(fields("INTRO",self.name,"FETCH",token))
                if read_field(reader)!="DATA" or read_size(reader)!=size:
                    raise ValueError("Tệp không còn khả dụng trên máy gửi.")
                saved = str(receive_file(reader,sender,filename,size,self.log).resolve())
            db.execute("UPDATE attachments SET saved=? WHERE message_id=?",(saved,number))
            return saved

    def file_job(self, function, *args):
        try:
            function(*args)
        except (OSError,EOFError,ValueError,sqlite3.Error) as exc:
            self.log(f"[!] {exc}")


# Hàm dùng chung cho TCP và các luồng nền.
# Hàm chạy một công việc trên luồng nền để công việc chính không phải chờ. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.


def background(target, *args):
    # Tạo rồi chạy luồng nền: target là hàm cần chạy, args là các đối số. daemon=True cho phép thoát khi luồng chính kết thúc.
    threading.Thread(target=target, args=args, daemon=True).start()
# Đóng gói các trường header thành byte theo giao thức phân cách bằng dấu |. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.


def fields(*parts):
    # Đổi từng phần sang chuỗi, ghép bằng | rồi mã hóa UTF-8 thành byte để gửi qua socket. Ví dụ MSG, 5 thành b'MSG|5|'.
    return ("|".join(map(str, parts)) + "|").encode()


# Đọc một trường header từ luồng TCP. TCP có thể chia dữ liệu thành nhiều lần nhận.
def read_field(reader):
    # Tạo vùng chứa byte có thể nối thêm dữ liệu, ban đầu rỗng.
    data = bytearray()
    # Lặp khi trường header chưa dài quá giới hạn, tránh nhận header dài vô hạn.
    while len(data) <= 1024:
        # Đọc đúng một byte để tìm dấu |, chưa đọc lấn sang phần dữ liệu phía sau.
        char = reader.read(1)
        # Tiền tố b biểu thị dữ liệu byte. Dấu | đánh dấu kết thúc một trường.
        if char == b"|":
            # Giải mã các byte đã gom thành chuỗi UTF-8 rồi trả kết quả cho hàm gọi.
            return data.decode()
        # Đọc ra byte rỗng nghĩa là đầu bên kia đã đóng luồng dữ liệu.
        if not char:
            raise EOFError("Socket đã đóng.")
        # Nối byte vừa đọc vào cuối vùng chứa.
        data.extend(char)
    raise ValueError("Header quá dài.")
# Đọc và kiểm tra số byte mà bên gửi khai báo. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.


def read_size(reader):
    # Đọc một trường dạng chữ rồi đổi sang số nguyên, ví dụ chuỗi '123' thành số 123.
    size = int(read_field(reader))
    # Từ chối kích thước âm vì số byte cần nhận phải từ 0 trở lên.
    if size < 0:
        raise ValueError("Kích thước âm.")
    # Trả số byte đã kiểm tra cho nơi gọi hàm.
    return size
# Dùng chung cho gửi/nhận tệp: reader đọc dữ liệu, write ghi dữ liệu, size là tổng số byte. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.


def transfer(reader, write, size, progress=None):
    # Khởi tạo hai biến: done là số byte đã chuyển, previous là mốc tiến độ trước đó.
    done, previous = 0, 0
    # Tiếp tục sao chép cho tới khi đủ số byte khai báo. Tệp rỗng sẽ bỏ qua vòng lặp.
    while done < size:
        # Mỗi lần đọc tối đa 65.536 byte (64 KiB), và chỉ đọc phần còn thiếu của tệp.
        block = reader.read(min(65536, size - done))
        # Nếu hết dữ liệu trước khi đủ số byte yêu cầu, quá trình truyền đã bị gián đoạn.
        if not block:
            raise EOFError("Dữ liệu bị ngắt giữa chừng.")
        # Gọi hàm ghi được truyền vào: có thể là ghi xuống tệp hoặc gửi byte lên socket.
        write(block)
        # Cộng độ dài khối vừa chuyển vào tổng số byte đã xong.
        done += len(block)
        # // là chia lấy phần nguyên. Nhân 4 để chia tiến độ thành các mốc 25%, 50%, 75%, 100%.
        step = done * 4 // size
        # Chỉ gọi thông báo nếu có hàm progress và vừa vượt một mốc mới dưới 100%.
        if progress and previous < step < 4:
            # Truyền phần trăm hiện tại cho hàm hiển thị tiến độ.
            progress(step * 25)
        # Ghi nhớ mốc đã đạt để không in lặp cùng tiến độ ở lần đọc kế tiếp.
        previous = step


def receive_file(reader, name, filename, size, log, progress=None):
    # getattr lấy hàm kiểm tra tên cấm nếu Python có hỗ trợ; lambda là hàm ngắn dự phòng cho Python cũ.
    reserved = getattr(
        os.path, "isreserved", lambda n: PureWindowsPath(n).is_reserved()
    )
    # Kiểm tra tên nguy hiểm: . và .. chỉ thư mục; trên Windows còn loại tên cấm, dấu : và dấu chấm/khoảng trắng cuối tên.
    if filename in (".", "..") or (
        os.name == "nt"
        and (":" in filename or filename.rstrip(" .") != filename or reserved(filename))
    ):
        raise ValueError("Tên tệp không hợp lệ.")
    # Dấu / của Path ghép thư mục downloads với tên tệp, không phải phép chia số.
    dest = Path("downloads") / filename
    # Tạo thư mục downloads nếu chưa có; exist_ok=True cho phép thư mục đã tồn tại.
    dest.parent.mkdir(exist_ok=True)
    # Thử lần lượt tên gốc (i=0), rồi hậu tố _1, _2... nếu tên bị trùng.
    for i in count():
        # Biểu thức A if điều_kiện else B chọn tên gốc ở lần đầu. stem là tên bỏ đuôi, suffix là đuôi như .pdf.
        path = dest if not i else dest.with_name(f"{dest.stem}_{i}{dest.suffix}")
        try:
            # Mở tệp để ghi byte: x chỉ tạo mới, tuyệt đối không ghi đè tệp đã tồn tại; b là chế độ nhị phân.
            output = path.open("xb")
            break
        except FileExistsError:
            continue
    try:
        # with bảo đảm đóng tệp sau khối lệnh, kể cả khi có lỗi.
        with output:
            log(f"[*] Đang nhận {path.name} ({size} B) từ {name}...")
            transfer(reader, output.write, size, progress)
    except (OSError, EOFError):
        # Xóa tệp nhận dở để người dùng không nhầm đó là tệp hoàn chỉnh.
        path.unlink()
        raise
    log(f"[*] Đã nhận xong: {path}")
    return path


# Chỉ chạy main() khi bạn thực thi trực tiếp file này; import từ bài kiểm thử sẽ không tự mở phiên chat.


if __name__ == "__main__":
    try:
        # Gọi hàm khởi động chương trình.
        main()
    except KeyboardInterrupt:
        pass