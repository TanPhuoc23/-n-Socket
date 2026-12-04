"""Chat và gửi tệp ngang hàng qua LAN. Chạy với --help để xem tham số."""
# =============================================================================
# PHÂN CÔNG DỰ ÁN LAN CHAT CHO 3 THÀNH VIÊN
#
# THÀNH VIÊN 1 — GIAO DIỆN TERMINAL VÀ ĐIỀU KHIỂN CHƯƠNG TRÌNH
# Phụ trách: Terminal, Chat.command(), Chat.run(), main().
# Làm phần nhập/xuất terminal, hướng dẫn lệnh, xử lý /chat, /send,
# /status, /leave, /quit và khởi chạy các phần mạng.
#
# THÀNH VIÊN 2 — UDP VÀ QUẢN LÝ NGƯỜI DÙNG TRỰC TUYẾN
# Phụ trách: Chat.broadcast(), Chat.discover(), Chat.drop(), Chat.accept().
# Làm phần phát HELLO, tìm địa chỉ người dùng, cập nhật trạng thái online/away,
# hết hạn người dùng cũ và nhận kết nối TCP mới.
#
# THÀNH VIÊN 3 — GIAO THỨC TCP, CHAT VÀ TRUYỀN TỆP
# Phụ trách: fields(), read_field(), read_size(), transfer(), receive_file(),
# Chat.receive(), Chat.select(), Chat.receive_offer(), Chat.send_file().
# Làm phần đóng khung dữ liệu, chat hai chiều, hỏi xác nhận y/N,
# gửi tệp, hiện tiến độ và dọn tệp nhận dở nếu truyền lỗi.
#
# Khối lượng chia theo ba mảng chức năng và đầu việc kiểm thử tương ứng.
# Cả nhóm cùng tích hợp và kiểm tra chương trình trước khi nộp.
# =============================================================================# HƯỚNG DẪN ĐỌC CHO NGƯỜI MỚI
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
# Trình tự nhận tệp: OFFER (tên/kích thước) -> YES/NO -> byte nội dung -> DONE.
# Nếu dùng bản không hỗ trợ OFFER, hai bên vẫn có thể chat nhưng không gửi tệp theo xác nhận.
# Nạp argparse để đọc các tham số bạn gõ khi chạy, ví dụ --name An và --port 5001.
import argparse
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
# contextmanager hỗ trợ khối with; suppress bỏ qua riêng loại lỗi được chỉ định.
from contextlib import contextmanager, suppress
# count() sinh các số 0, 1, 2... để tìm tên tệp chưa bị trùng.
from itertools import count
# Path thao tác đường dẫn và tệp; PureWindowsPath hỗ trợ kiểm tra tên dành riêng trên Windows.
from pathlib import Path, PureWindowsPath


# Hàm chạy một công việc trên luồng nền để công việc chính không phải chờ. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
def background(target, *args):
    # Tạo rồi chạy luồng nền: target là hàm cần chạy, args là các đối số. daemon=True cho phép thoát khi luồng chính kết thúc.
    threading.Thread(target=target, args=args, daemon=True).start()


# Đóng gói các trường header thành byte theo giao thức phân cách bằng dấu |. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
def fields(*parts):
    # Đổi từng phần sang chuỗi, ghép bằng | rồi mã hóa UTF-8 thành byte để gửi qua socket. Ví dụ MSG, 5 thành b'MSG|5|'.
    return ("|".join(map(str, parts)) + "|").encode()


# Đọc một trường header từ luồng TCP. TCP có thể chia dữ liệu thành nhiều lần nhận. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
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


# Kiểm tra tên, tìm tên chưa tồn tại và lưu tệp; xóa tệp dở nếu truyền bị lỗi. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
def receive_file(reader, name, filename, size, log):
    # getattr lấy hàm kiểm tra tên cấm nếu Python có hỗ trợ; lambda là hàm ngắn dự phòng cho Python cũ.
    reserved = getattr(os.path, "isreserved", lambda n: PureWindowsPath(n).is_reserved())
    # Kiểm tra tên nguy hiểm: . và .. chỉ thư mục; trên Windows còn loại tên cấm, dấu : và dấu chấm/khoảng trắng cuối tên.
    if filename in (".", "..") or (os.name == "nt" and
            (":" in filename or filename.rstrip(" .") != filename or reserved(filename))):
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
            # Đọc đủ số byte từ kết nối rồi ghi từng khối xuống tệp nhận.
            transfer(reader, output.write, size)
    except (OSError, EOFError):
        # Xóa tệp nhận dở để người dùng không nhầm đó là tệp hoàn chỉnh.
        path.unlink()
        raise
    log(f"[*] Đã nhận xong: {path}")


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
# >>> THÀNH VIÊN 1: GIAO DIỆN TERMINAL <<<
class Terminal:
    # Hàm khởi tạo tự chạy khi tạo một đối tượng; chuẩn bị các biến thuộc đối tượng đó. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
    def __init__(self):
        # Khóa màn hình: chỉ một luồng được in hoặc sửa dòng đang nhập tại một thời điểm.
        self.lock = threading.Lock()
        # Lưu bản nháp đang gõ, ban đầu là chuỗi rỗng.
        self.draft = ""
        # Cờ False cho biết hiện không vẽ dòng nhập đang gõ.
        self.typing = False

    # Vẽ lại một dòng nhập sau khi nó bị xóa hoặc có ký tự mới. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
    def redraw(self):
        # \r đưa con trỏ về đầu dòng, \033[K xóa phần còn lại. In lại > và bản nháp, không xuống dòng; flush=True hiển thị ngay.
        print("\r\033[K> " + self.draft, end="", flush=True)

    # In thông báo mà vẫn giữ lại bản nháp người dùng đang gõ. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
    def log(self, text):
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            # Nếu đang gõ thì xóa dòng nhập, sau đó in thông báo mới ở dòng đó.
            print(("\r\033[K" if self.typing else "") + text, flush=True)
            # Nếu người dùng vẫn đang gõ, cần vẽ lại phần đã nhập sau thông báo.
            if self.typing:
                # Vẽ lại dấu nhắc > và nội dung bản nháp.
                self.redraw()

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
                # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
                with self.lock:
                    # Bắt đầu một dòng nhập mới: xóa bản nháp và bật cờ đang gõ.
                    self.draft, self.typing = "", True
                    # Vẽ lại dấu nhắc > và nội dung bản nháp.
                    self.redraw()
                while True:
                    # Chờ một phím mới; các luồng nhận tin vẫn chạy trong lúc chờ.
                    ch = key()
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
                        # Vẽ lại dấu nhắc > và nội dung bản nháp.
                        self.redraw()
                # Hết đầu vào hoặc Ctrl+C thì kết thúc vòng nhập liệu.
                if ch in ("", "\x03"):
                    return
                # Trả nguyên dòng đã gõ cho chương trình xử lý lệnh hoặc gửi tin.
                yield self.draft


# Chuỗi ba dấu ngoặc kép cho phép viết nhiều dòng; các dòng bên trong là nội dung được in ra terminal.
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


# Lớp Chat gom trạng thái người dùng và các chức năng mạng vào cùng một đối tượng.
class Chat:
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
        # listed nhớ thứ tự /list gần nhất; partner là tên đối tác đang chọn, None nghĩa là chưa chọn.
        self.listed, self.partner = [], None
        # Đánh dấu không còn lời mời chờ trả lời.
        self.offer = None
        # Hai tín hiệu liên lạc giữa luồng: changed báo đổi trạng thái, stopped báo cần thoát.
        self.changed, self.stopped = threading.Event(), threading.Event()

    # Luồng UDP gửi sự hiện diện của mình mỗi 3 giây hoặc ngay khi đổi trạng thái. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
    # >>> THÀNH VIÊN 2: PHÁT HIỆN NGƯỜI DÙNG QUA UDP <<<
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
                if tag == "HELLO" and name != self.name and name and 0 < port <= 65535 and status in ("online", "away"):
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
                expired = [n for n, (_, _, seen) in self.peers.items() if time.monotonic() - seen > 10]
                # Xử lý từng người đã quá thời gian chờ.
                for name in expired:
                    # Xóa bản ghi người dùng khỏi danh sách online.
                    del self.peers[name]
                    # Đóng và bỏ kết nối chat của người này nếu đang có.
                    self.drop(name)
                    self.log(f"[*] {name} đã ngoại tuyến.")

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
            # Nếu thao tác trong khối gặp OSError thì bỏ qua lỗi đó, ví dụ socket đã đóng.
            with suppress(OSError):
                # Ngừng cả gửi và nhận để đánh thức luồng đang chờ đọc socket.
                sock.shutdown(socket.SHUT_RDWR)
            # Giải phóng socket và tài nguyên hệ điều hành liên quan.
            sock.close()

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

    # Đọc khung theo thứ tự và xử lý tin nhắn, lời mời nhận tệp hoặc đóng hội thoại. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
    # >>> THÀNH VIÊN 3: NHẬN KHUNG CHAT VÀ LỜI MỜI TỆP QUA TCP <<<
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
                    # Đọc loại khung TCP tiếp theo, ví dụ INTRO, MSG, OFFER hoặc BYE.
                    cmd = read_field(reader)
                    # Nhận lời giới thiệu trả về trên kết nối do mình mở, giữ tương thích với bản cũ.
                    if outgoing and cmd == "INTRO":
                        # Tên trả về phải trùng đối tác đã chọn, nếu khác thì dừng xử lý.
                        if read_field(reader) != name:
                            return
                    # Nhánh nhận một tin nhắn văn bản.
                    elif cmd == "MSG":
                        # Đọc độ dài payload theo byte, không phải số chữ. Tiếng Việt có ký tự tốn nhiều byte UTF-8.
                        size = read_size(reader)
                        # Bộ đọc có đệm chờ đủ số byte yêu cầu hoặc tới khi socket bị đóng.
                        data = reader.read(size)
                        # Đối chiếu số byte thực nhận với độ dài đã khai báo để phát hiện mất dữ liệu.
                        if len(data) != size:
                            raise EOFError("Tin nhắn chưa đủ byte.")
                        # Đổi byte UTF-8 thành chữ; nếu byte lỗi thì thay bằng ký tự thay thế thay vì dừng chương trình.
                        text = data.decode(errors="replace")
                        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
                        with self.lock:
                            # Đăng ký socket nhận tin nếu chưa có kết nối chat nào cho người này.
                            if name not in self.chats:
                                # Bản chat cũ cần nhận INTRO trước tin trả lời đầu tiên để biết người gửi là ai.
                                # Kết nối do người khác mở cần được kiểm tra và đọc tên giới thiệu.
                                if not outgoing:
                                    # Gửi tên của mình theo khung INTRO. sendall cố gửi toàn bộ dãy byte, gặp lỗi sẽ báo ngoại lệ.
                                    sock.sendall(fields("INTRO", self.name))
                                # Lưu socket theo tên người gửi để dùng lại khi trả lời.
                                self.chats[name] = sock
                            # Nếu người sắp bị ngắt chính là đối tác đang trò chuyện thì bỏ lựa chọn đó.
                            if self.partner == name:
                                # Hiển thị trực tiếp tin nhắn của người đang chat.
                                self.log(f"[{name}] {text}")
                            else:
                                # append thêm tin vào cuối danh sách chưa đọc của người gửi này.
                                self.unread[name].append(text)
                                self.log(f"[*] Tin mới từ {name} ({len(self.unread[name])} tin chưa đọc)")
                    # Một kết nối nhận riêng gửi lời mời tải tệp; chuyển sang hỏi người dùng rồi kết thúc kết nối đó.
                    elif cmd == "OFFER" and not outgoing:
                        # Đọc tên và dung lượng tệp, hỏi y/N, chỉ nhận nội dung sau khi được đồng ý.
                        self.receive_offer(sock, reader, name)
                        return
                    else:  # BYE hoặc khung chưa được hỗ trợ.
                        return
        except (EOFError, OSError, ValueError) as exc:
            # Chỉ báo lỗi khi chương trình còn chạy, tránh in lỗi đóng socket lúc đang thoát.
            if not self.stopped.is_set():
                self.log(f"[!] Kết nối với {name or 'peer'} đã dừng: {exc}")
        finally:
            # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
            with self.lock:
                # Chỉ thông báo nếu đúng socket của đối tác hiện tại vừa kết thúc. is kiểm tra cùng một đối tượng.
                if name == self.partner and self.chats.get(name) is sock:
                    self.log(f"[*] {name} đã đóng cuộc trò chuyện.")
                # Dọn kết nối này nếu nó vẫn là socket được lưu cho tên người dùng.
                self.drop(name, sock)

    # Chọn đối tác bằng tên hoặc số từ /list, mở TCP nếu cần và đọc tin đang chờ. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
    def select(self, arg):
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            # Ưu tiên thứ tự /list đã hiện; nếu chưa gọi /list thì dùng thứ tự hiện tại của bảng peer.
            names = self.listed or list(self.peers)
            # Nếu đối số toàn chữ số và nằm trong danh sách, xem nó là số thứ tự người dùng.
            if arg.isdecimal() and 1 <= int(arg) <= len(names):
                # Python đếm phần tử từ 0, nên số người dùng nhập phải trừ 1 khi tra danh sách.
                arg = names[int(arg) - 1]
            # Từ chối chọn người không nằm trong danh sách online.
            if arg not in self.peers:
                raise ValueError("Hãy gõ /list rồi chọn /chat <tên|số>.")
            # Lấy tuple (IP, cổng TCP) nằm ở phần tử đầu của bản ghi peer.
            address = self.peers[arg][0]
            # Kiểm tra có socket đang mở chưa để tránh tạo kết nối dư.
            exists = arg in self.chats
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
            # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
            with self.lock:
                # Kiểm tra lại sau khi mở socket, vì luồng khác có thể vừa đăng ký một kết nối.
                if arg not in self.chats:
                    # Đưa kết nối mới vào bảng chat.
                    self.chats[arg] = sock
                    # Chạy luồng nhận trên socket vừa mở, truyền sẵn tên đối tác.
                    background(self.receive, sock, arg)
                else:
                    # Giải phóng socket và tài nguyên hệ điều hành liên quan.
                    sock.close()
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            # Kiểm tra lại sau khi mở socket, vì luồng khác có thể vừa đăng ký một kết nối.
            if arg not in self.chats:
                raise ConnectionError("Đối tác đã ngắt kết nối.")
            # Đặt tên đối tác hiện tại cho các tin nhắn tiếp theo.
            self.partner = arg
            # Lấy rồi xóa danh sách chưa đọc của người này; [] là kết quả dự phòng nếu chưa có tin.
            pending = self.unread.pop(arg, [])
            self.log(f"[*] Đã kết nối với {arg} ({address[0]}:{address[1]}) · {len(pending)} tin chưa đọc.")
            # Hiển thị từng tin chưa đọc theo đúng thứ tự đã nhận.
            for text in pending:
                self.log(f"[{arg}] {text}")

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

    # Chạy riêng ở luồng nền: đề nghị gửi, chờ đồng ý, gửi byte rồi chờ xác nhận lưu. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
    def send_file(self, path, address):
        try:
            # Mở tệp để đọc byte và kết nối TCP riêng, chờ tối đa 10 giây. with dọn cả hai khi xong.
            with path.open("rb") as source, socket.create_connection(address, timeout=10) as sock:
                # Lấy kích thước theo byte của chính tệp đang mở, kể cả tệp rỗng (0 byte).
                size = os.fstat(source.fileno()).st_size
                # Chỉ gửi tên mình, loại OFFER, tên và dung lượng. Đổi | trong tên thành _ để không phá dấu phân cách.
                sock.sendall(fields("INTRO", self.name, "OFFER", path.name.replace("|", "_"), size))
                self.log(f"Đang chờ người nhận đồng ý tải {path.name!r}.")
                # Tạo bộ đọc có đệm để nhận các phản hồi YES/NO và DONE.
                with sock.makefile("rb") as reader:
                    # Chờ phản hồi tối đa 50 giây, dài hơn hạn 45 giây phía người nhận.
                    sock.settimeout(50)
                    # Nếu không nhận YES thì không truyền nội dung, ghi thông báo rồi rời hàm.
                    if read_field(reader) != "YES":
                        self.log(f"Người nhận không tải {path.name!r}.")
                        return
                    # Giới hạn mỗi lần chờ thao tác socket thành 15 giây khi đang truyền dữ liệu.
                    sock.settimeout(15)
                    # Đọc tệp từng khối và gửi qua socket. lambda nhận phần trăm n rồi in tiến độ.
                    transfer(source, sock.sendall, size, lambda n: self.log(f"[*] Đang gửi {path.name} ... {n}%"))
                    # Chờ phản hồi lưu xong từ người nhận trước khi báo gửi thành công.
                    if read_field(reader) != "DONE":
                        raise ValueError("Thiếu xác nhận đã lưu tệp.")
                self.log(f"[*] Đã gửi {path.name} ({size} B) ... 100%.")
        except (OSError, EOFError, ValueError) as exc:
            self.log(f"[!] Gửi tệp thất bại: {exc}")

    # Đầu vào là một dòng chữ; ưu tiên trả lời y/N cho lời mời, rồi xử lý lệnh hoặc tin. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
    # >>> THÀNH VIÊN 1: XỬ LÝ LỆNH VÀ TIN NHẮN NGƯỜI DÙNG <<<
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
        # Lệnh chọn đối tác được xử lý trước khối giữ khóa chung vì việc kết nối có thể mất vài giây.
        if cmd == "/chat":
            # Gọi hàm chọn hoặc kết nối tới người được nhập bằng tên/số.
            self.select(arg)
            return
        # Giữ khóa trong khối thụt lề, tự nhả khóa khi ra khỏi khối để tránh nhiều luồng sửa cùng dữ liệu.
        with self.lock:
            # Ghi nhận người đang chọn để gửi tin hoặc gửi tệp.
            name = self.partner
            # Xử lý yêu cầu hiển thị danh sách online.
            if cmd == "/list":
                # Ghi nhớ thứ tự tên hiện tại, để /chat <số> khớp với danh sách vừa in.
                self.listed = list(self.peers)
                # Tạo một dòng cho mỗi người. enumerate(..., 1) đánh số từ 1, addr[0] lấy IP từ địa chỉ TCP.
                rows = [f"  {i}. {n} ({addr[0]}) {status}"
                        for i, (n, (addr, status, _)) in enumerate(self.peers.items(), 1)]
                # Ghép các dòng bằng ký tự xuống dòng; danh sách rỗng thì hiện thông báo chưa thấy ai.
                self.log("\n".join(rows) or "[*] Chưa thấy người dùng nào.")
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
            # Đóng kết nối với đối tác đang chọn.
            elif cmd == "/leave":
                # Chỉ gửi BYE khi thực sự có đối tác hiện tại.
                if name:
                    # Nếu thao tác trong khối gặp OSError thì bỏ qua lỗi đó, ví dụ socket đã đóng.
                    with suppress(OSError):
                        # Thông báo cho đối tác rằng cuộc trò chuyện đang kết thúc.
                        self.chats[name].sendall(b"BYE|")
                    # Đóng và bỏ kết nối chat của người này nếu đang có.
                    self.drop(name)
                self.log("[*] Bạn hiện không ở trong cuộc trò chuyện nào.")
            # Hiển thị cú pháp cho /help hoặc cho lệnh bắt đầu bằng / mà không được hỗ trợ.
            elif cmd == "/help" or (cmd.startswith("/") and cmd != "/send"):
                # In toàn bộ danh sách chức năng đã định nghĩa trong biến HELP.
                self.log(HELP)
            # Nếu chưa chọn người nhận thì chưa thể chat hoặc gửi tệp.
            elif not name:
                self.log("[!] Hãy chọn người nhận bằng /chat <tên|số>.")
            # Xử lý yêu cầu đề nghị gửi tệp.
            elif cmd == "/send":
                # Kiểm tra người dùng đã điền đường dẫn sau /send chưa.
                if not arg:
                    raise ValueError("Dùng /send <đường dẫn>.")
                # Bỏ dấu ngoặc kép bao quanh đường dẫn rồi gửi tệp ở luồng riêng để chat không bị chặn.
                background(self.send_file, Path(arg.strip('"')), self.peers[name][0])
            else:
                # Mã hóa nguyên dòng tin nhắn sang byte UTF-8, giữ nội dung gốc người dùng gõ.
                data = line.encode()
                try:
                    # Gửi header MSG|số_byte| theo sau là đúng các byte nội dung. Bên nhận dựa vào độ dài để tách tin.
                    self.chats[name].sendall(fields("MSG", len(data)) + data)
                except OSError:
                    # Đóng và bỏ kết nối chat của người này nếu đang có.
                    self.drop(name)
                    raise
                self.log(f"[{self.name}] {line}")

    # Khởi tạo socket, chạy các luồng mạng và xử lý bàn phím tới khi người dùng thoát. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
    # >>> THÀNH VIÊN 1: KHỞI CHẠY ỨNG DỤNG VÀ VÒNG NHẬP LỆNH <<<
    def run(self, args, terminal):
        # Tạo listener TCP và socket UDP IPv4. SOCK_DGRAM là UDP; socket mặc định ở đây dùng TCP.
        with socket.socket() as server, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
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
            # In toàn bộ danh sách chức năng đã định nghĩa trong biến HELP.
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


# Đọc cấu hình từ dòng lệnh, kiểm tra tên và khởi chạy ứng dụng. Các tên trong ngoặc là tham số nhận từ nơi gọi hàm.
def main():
    # Tạo bộ đọc tham số dòng lệnh; argparse tự cung cấp --help cho cách chạy chương trình.
    parser = argparse.ArgumentParser(description="LAN Chat & File Sharing (P2P)")
    # --name là tên hiển thị bắt buộc, ví dụ --name An.
    parser.add_argument("--name", required=True)
    # --port phải là số nguyên, mặc định 5000. Nhiều phiên trên cùng máy cần cổng khác nhau hoặc dùng 0 để tự chọn.
    parser.add_argument("--port", type=int, default=5000)
    # Cổng tìm người mặc định 9999; các phiên phải dùng cùng cổng UDP để nhận presence của nhau.
    parser.add_argument("--udp-port", type=int, default=9999)
    # Địa chỉ broadcast mặc định dùng để gửi HELLO tới mạng LAN.
    parser.add_argument("--bcast", default="255.255.255.255")
    # Đọc tham số từ dòng lệnh và lưu vào args; tham số thiếu/sai được argparse thông báo.
    args = parser.parse_args()
    # Bỏ khoảng trắng thừa trước và sau tên.
    name = args.name.strip()
    # Tên phải có nội dung, không chứa dấu phân cách | hay ký tự điều khiển.
    if not name or "|" in name or not name.isprintable():
        # Hiển thị thông báo tên không hợp lệ và kết thúc bằng lỗi tham số.
        parser.error("Tên phải có nội dung và không chứa dấu | hoặc ký tự điều khiển.")
    # Tạo đối tượng quản lý việc nhập và in trên màn hình.
    term = Terminal()
    # Tạo đối tượng Chat, truyền hàm in của terminal vào, rồi bắt đầu lắng nghe và xử lý bàn phím.
    Chat(name, term.log).run(args, term)


# Chỉ chạy main() khi bạn thực thi trực tiếp file này; import từ bài kiểm thử sẽ không tự mở phiên chat.
if __name__ == "__main__":
    try:
        # Gọi hàm khởi động chương trình.
        main()
    except KeyboardInterrupt:
        pass
