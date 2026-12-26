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

import os         # Thao tác hệ điều hành & file: tạo thư mục, ghép/tách đường dẫn, đổi tên, xóa file, kiểm tra Windows/Linux
import re         # Biểu thức chính quy (Regex): lọc tên tệp chống Path Traversal và ký tự cấm trong safe_filename()
import socket     # Lập trình mạng TCP: tạo socket, bind/listen/accept/connect, gửi (sendall) và nhận (recv) byte
import threading  # Đa luồng: tạo luồng chạy song song (Thread) và ổ khóa chống đụng độ dữ liệu (Lock)
import time       # Đo thời gian: dùng time.monotonic() bấm giờ chính xác cho timeout 5s và 30s
import uuid       # Sinh mã ngẫu nhiên duy nhất cho tên tệp tạm .part (tránh 2 người gửi trùng tên file cùng lúc)

CHUNK_SIZE = 65536           # 64 KB mỗi khối đọc/ghi tệp (gửi tệp hàng GB cũng chỉ tốn ~64 KB RAM)
MAX_MSG_BYTES = 1024 * 1024  # Giới hạn an toàn 1 MB cho 1 tin nhắn văn bản (chống gửi độ dài giả làm tràn RAM)
FILE_TIMEOUT = 30.0          # Quá 30s không có thêm byte nào khi đang đọc dở khung/tệp -> báo TimeoutError
FILE_ACK_OK = b"FILE_ACK|OK|"  # Gói xác nhận 12 byte (kiểu bytes) máy nhận gửi trả sau khi đã lưu tệp xong xuống đĩa


def wait_file_ack(sock, timeout=5.0):
    """Chỉ báo thành công khi máy nhận xác nhận đã lưu tệp xuống đĩa."""
    # TCP có thể chia 12 byte FILE_ACK|OK| thành nhiều lần recv(). Tính tổng thời gian cho cả câu trả lời.
    deadline = time.monotonic() + timeout                      # Mốc giờ hết hạn (dùng monotonic để không bị lệch khi đổi giờ máy)
    reply = b""                                                # Chuỗi byte gom dần các mảnh nhận được
    while reply != FILE_ACK_OK:                                # Lặp đến khi gom đủ chính xác 12 byte b"FILE_ACK|OK|"
        remaining = deadline - time.monotonic()                # Tính số giây chờ còn lại tới mốc deadline
        if remaining <= 0:                                     # Hết giờ thì báo lỗi ngay (tránh truyền số <= 0 vào settimeout)
            raise TimeoutError("Hết thời gian chờ xác nhận lưu tệp.")
        sock.settimeout(remaining)                             # Đặt giới hạn chờ của lệnh recv() bằng đúng số giây còn lại
        try:
            chunk = sock.recv(len(FILE_ACK_OK) - len(reply))   # Chỉ đọc tối đa số byte còn thiếu (không đọc dư)
        except socket.timeout as exc:                          # Nếu quá thời gian remaining mà không có byte nào tới
            raise TimeoutError("Hết thời gian chờ xác nhận lưu tệp.") from exc
        if not chunk:                                          # recv() trả về b"" nghĩa là đầu kia đã đóng kết nối (EOF)
            raise EOFError("Bên nhận đã ngắt kết nối trước khi xác nhận lưu tệp.")
        reply += chunk                                         # Nối mảnh mới nhận vào kết quả đang gom
        if not FILE_ACK_OK.startswith(reply):                  # Kiểm tra sớm: nếu đầu chuỗi đã sai (VD b"ERR") -> báo lỗi ngay, khỏi chờ hết 5s
            raise ValueError("Bên nhận không xác nhận lưu tệp thành công.")


def safe_filename(raw):
    """[BẢO MẬT] Lọc tên tệp chống Path Traversal (`../../evil.exe`) và ký tự cấm trên Windows."""
    parts = [p for p in re.split(r"[\\/]+", raw) if p]         # Tách đường dẫn theo cả '/' lẫn '\' và bỏ các đoạn rỗng
    # Lấy phần tử cuối (tên tệp gốc, vứt sạch '../../'), thay mọi ký tự cấm Windows & ký tự điều khiển thành '_', cắt dấu cách/chấm thừa ở 2 đầu
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", parts[-1] if parts else "").strip(" .")
    return "received_file" if base in ("", ".", "..") else base[:180]  # Nếu tên rỗng/nguy hiểm -> đổi mặc định; cắt tối đa 180 ký tự


def fmt_size(n):
    """Đổi kích thước byte sang dạng dễ đọc (B, KB, MB, GB)."""
    if n < 1024:                                               # Dưới 1 KB thì giữ nguyên số nguyên byte (VD: "512 B")
        return f"{n} B"
    val = float(n)                                             # Đổi sang số thực để chia lẻ 1 chữ số thập phân
    for unit in ("KB", "MB", "GB"):                            # Lần lượt chia cho 1024 để nâng đơn vị
        val /= 1024.0
        if val < 1024.0 or unit == "GB":                       # Nhỏ hơn 1024 hoặc đã tới đơn vị lớn nhất GB thì dừng
            return f"{val:.1f} {unit}"                         # Trả về dạng 1 chữ số sau dấu phẩy (VD: "2.5 MB")
    return f"{n} B"                                            # Nhánh dự phòng an toàn


def progress_bar(done, total, width=20):
    """Vẽ thanh tiến độ `[##########----------]  50%` (xử lý an toàn tệp rỗng `total == 0`)."""
    pct = 100 if total <= 0 else min(int(done * 100 / total), 100)  # Nếu tệp 0 byte -> 100% (tránh chia cho 0); chặn tối đa 100%
    filled = width if total <= 0 else int(round(pct * width / 100)) # Tính số dấu '#' tương ứng với phần trăm trên độ rộng 20 ô
    return f"[{'#' * filled}{'-' * (width - filled)}] {pct:3d}%"    # Ghép '#' và '-', căn phải số % thành 3 ký tự cho thẳng hàng


class StreamReader:
    """[TRỌNG TÂM 10% ĐIỂM FRAMING] Bộ đọc luồng byte TCP có đệm `bytearray`.

    [CƠ CHẾ HOẠT ĐỘNG]:
    - Giữ lại các byte đọc dư của khung sau trong `self.buf` (tránh mất dữ liệu khi gộp gói).
    - Lặp `recv()` cho đến khi gặp dấu `|` hoặc đủ chính xác `n` byte (xử lý partial recv).
    """

    def __init__(self, sock, stop_event):
        self.sock = sock                                       # Socket TCP đang đọc dữ liệu
        self.stop_event = stop_event                           # Cờ báo hiệu chương trình đang dừng (/quit)
        self.buf = bytearray()                                 # Bộ đệm nội bộ lưu các byte đọc dư thuộc khung kế tiếp

    def _fill(self, n=4096, wait_idle=False):
        """Đọc thêm tối đa `n` byte từ socket.
        - `wait_idle=True`: đang rảnh chờ tin mới -> timeout 1s chỉ để kiểm tra `stop_event`, không bao giờ ngắt.
        - `wait_idle=False`: đang đọc dở khung/tệp -> quá 30s không có dữ liệu thì ném TimeoutError.
        """
        t0 = time.monotonic()                                  # Ghi lại thời điểm bắt đầu chờ dữ liệu
        while not self.stop_event.is_set():                    # Tiếp tục chờ miễn là chương trình chưa bị yêu cầu thoát
            try:
                return self.sock.recv(n)                       # Đọc tối đa n byte (trả b"" nếu đầu kia đóng kết nối)
            except socket.timeout:                             # Socket bật timeout 1s nên cứ 1s không có dữ liệu sẽ tỉnh dậy 1 lần
                if not wait_idle and time.monotonic() - t0 >= FILE_TIMEOUT:
                    raise TimeoutError("Hết thời gian chờ dữ liệu TCP.")  # Đang nhận dở mà im lặng >= 30s -> báo rớt mạng
        return b""                                             # Nếu stop_event đã bật -> trả b"" để vòng nhận thoát êm

    def read_type(self):
        """Đọc tên loại khung tiếp theo (bỏ qua \\r\\n thừa giữa các khung để tương thích netcat)."""
        while True:
            while self.buf and self.buf[0] in (10, 13):        # Xóa các ký tự xuống dòng lẻ '\n' (10) và '\r' (13) ở đầu đệm
                del self.buf[0]
            if self.buf:                                       # Đã có byte dữ liệu thật trong đệm -> thoát vòng nạp
                break
            chunk = self._fill(wait_idle=True)                 # Chưa có gì trong đệm -> chờ tin mới ở chế độ rảnh (không timeout 30s)
            if not chunk:                                      # Đầu kia đóng kết nối sạch ngay tại ranh giới giữa 2 khung
                return None
            self.buf.extend(chunk)                             # Nạp các byte vừa nhận vào cuối bộ đệm self.buf
        return self.read_field().decode("utf-8", errors="replace").strip().upper()  # Đọc trường đầu tới '|', giải mã UTF-8 và viết hoa (VD: "MSG")

    def read_field(self):
        """Đọc 1 trường header kết thúc bởi ký tự phân tách `|`."""
        while True:
            idx = self.buf.find(b"|")                          # Tìm vị trí dấu phân tách '|' đầu tiên trong bộ đệm
            if idx != -1:                                      # Nếu đã tìm thấy '|'
                out = bytes(self.buf[:idx])                    # Cắt lấy phần dữ liệu trước dấu '|'
                del self.buf[: idx + 1]                        # Xóa phần vừa lấy CÙNG dấu '|' khỏi đệm (giữ nguyên phần dư phía sau)
                return out
            if len(self.buf) > 4096:                           # Bảo vệ: header quá 4 KB mà không có '|' -> dữ liệu rác/tấn công
                raise ValueError("Header vượt quá độ dài cho phép.")
            chunk = self._fill()                               # Chưa thấy '|' -> đọc thêm dữ liệu (wait_idle=False: có giới hạn 30s)
            if not chunk:                                      # Đầu kia ngắt kết nối khi đang đọc dở header
                raise EOFError("Kết nối ngắt giữa chừng khi đọc header.")
            self.buf.extend(chunk)               #.extend() giống .append() nhưng extend xài cho dãy chuỗi # Nối thêm byte mới vào đệm rồi quay lại tìm '|'

    def read_exact(self, n):
        """[VẤN ĐÁP] Lặp `recv()` gom đủ CHÍNH XÁC `n` byte (dùng cho payload MSG/GMSG)."""
        chunks = []                                            # Danh sách gom từng mảnh byte nhỏ (nhanh hơn cộng chuỗi bytes liên tục)
        self.stream_exact(n, chunks.append)                    # Tận dụng stream_exact() để đọc đúng n byte và đẩy từng mảnh vào chunks
        return b"".join(chunks)                                # Ghép toàn bộ mảnh thành 1 đối tượng bytes hoàn chỉnh

    def stream_exact(self, n, on_chunk):
        """[VẤN ĐÁP] Đọc chính xác `n` byte theo từng khối 64 KB, gọi `on_chunk()` ghi thẳng ra đĩa.

        Chú ý `min(CHUNK_SIZE, rem)`: tuyệt đối không đọc lố sang byte của khung kế tiếp!
        """
        rem = n                                                # rem = số byte còn thiếu cần phải đọc tiếp
        if self.buf and rem > 0:                               # Bước 1: xả trước những byte đã lỡ nằm sẵn trong bộ đệm self.buf
            take = min(len(self.buf), rem)                     # Chỉ lấy tối đa số byte đang cần (không lấy lố khung sau)
            on_chunk(bytes(self.buf[:take]))                   # Giao mảnh này cho hàm xử lý (ghi ra file hoặc append vào list)
            del self.buf[:take]                                # Xóa phần đã giao khỏi bộ đệm
            rem -= take                                        # Giảm số byte còn thiếu
        while rem > 0:                                         # Bước 2: vẫn còn thiếu thì lặp đọc thẳng từ socket theo từng khúc <= 64 KB
            chunk = self._fill(min(CHUNK_SIZE, rem))           # min(64 KB, rem) đảm bảo KHÔNG BAO GIỜ đọc lẹm sang khung kế tiếp
            if not chunk:                                      # Đứt kết nối khi vẫn còn thiếu byte -> báo lỗi EOFError
                raise EOFError(f"Mất kết nối giữa chừng (thiếu {rem}/{n} byte).")
            on_chunk(chunk)                                    # Xử lý ngay khối vừa đọc (ghi thẳng xuống đĩa, không giữ trong RAM)
            rem -= len(chunk)                                  # Trừ đi số byte thực tế vừa đọc được


class TcpService:
    """Quản lý luồng TCP acceptor, TCP receiver (1 thread/kết nối) và File sender (1 thread/tệp)."""

    def __init__(self, state, tcp_port=5000, downloads_dir="downloads", auto_port=False):
        self.state = state                                     # Trạng thái dùng chung (SharedState) giữa UDP, TCP và giao diện Console
        self.tcp_port = tcp_port                               # Cổng TCP mong muốn lắng nghe (mặc định 5000)
        self.downloads_dir = downloads_dir                     # Thư mục lưu tệp tải về (mặc định "downloads")
        self.auto_port = auto_port                             # True: nếu cổng bận thì tự dò cổng tiếp theo (5001, 5002...)
        self._server = None                                    # Socket TCP server đang lắng nghe kết nối đến
        self._file_receivers = {}                              # {thread: sock} theo dõi các luồng đang nhận file để dọn .part khi /quit
        self._file_lock = threading.Lock()                     # Khóa chống 2 luồng nhận file cùng lúc chọn trùng tên đích trong downloads/
        self._local_closed = set()                             # Lưu id(sock) của các socket do CHÍNH MÌNH chủ động đóng (/leave, /quit)

    @staticmethod
    def _close(sock):
        """Đóng socket an toàn (gọi shutdown trước để đánh thức luồng đang chờ ở recv)."""
        for fn in (lambda: sock.shutdown(socket.SHUT_RDWR), sock.close):  # Bước 1: ngắt 2 chiều đọc/ghi (đánh thức recv); Bước 2: giải phóng socket
            try:
                fn()                                           # Thực thi shutdown rồi close
            except OSError:                                    # Bỏ qua lỗi nếu socket vốn đã bị đóng từ trước
                pass

    def start(self):
        """Mở socket TCP server (`AF_INET`, `SOCK_STREAM`), bind cổng (tự dò nếu bận) và lắng nghe."""
        os.makedirs(self.downloads_dir, exist_ok=True)         # Đảm bảo thư mục downloads/ luôn tồn tại ngay từ lúc khởi động
        # Windows cho phép hai tiến trình cùng chiếm cổng nếu dùng SO_REUSEADDR.
        # Mỗi phiên cần một cổng TCP riêng để UDP phân biệt người dùng trên cùng máy.
        last_port = min(self.tcp_port + 99, 65535) if self.auto_port else self.tcp_port  # Nếu bật auto_port thì thử tối đa 100 cổng (5000..5099)
        for port in range(self.tcp_port, last_port + 1):       # Thử bind từng cổng từ tcp_port đến last_port
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)  # Tạo socket IPv4 (AF_INET) dùng giao thức TCP (SOCK_STREAM)
            try:
                if os.name == "nt":                            # Nếu đang chạy trên Windows ("nt")
                    srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # Khóa độc quyền cổng -> cửa sổ sau bind trùng sẽ ném OSError
                else:                                          # Nếu đang chạy trên Linux / macOS
                    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)         # Cho phép mở lại ngay cổng đang ở trạng thái TIME_WAIT
                srv.bind(("", port))                           # Gắn socket vào mọi card mạng ("") tại cổng port
                srv.listen(32)                                 # Chuyển sang trạng thái lắng nghe, hàng đợi tối đa 32 kết nối chờ accept
                break                                          # Bind & listen thành công -> thoát vòng dò cổng
            except OSError:                                    # Cổng này đang bị chương trình khác chiếm
                srv.close()                                    # Đóng socket thử thất bại để tránh rò rỉ tài nguyên
                if port == last_port:                          # Nếu đã thử tới cổng cuối cùng mà vẫn lỗi -> ném lỗi ra ngoài
                    raise
        self.tcp_port = srv.getsockname()[1]                   # Lấy số cổng thực tế đã chiếm được (hữu ích khi tcp_port=0 hoặc auto_port=True)
        self.state.my_tcp_port = self.tcp_port                 # Cập nhật vào state để bên UDP quảng bá đúng cổng trong gói HELLO
        srv.settimeout(1.0)                                    # Đặt timeout 1s cho accept() để vòng lặp _acceptor không bị treo khi /quit
        self._server = srv                                     # Lưu socket server lại để đóng khi stop()
        threading.Thread(target=self._acceptor, name="tcp-acceptor", daemon=True).start()  # Chạy luồng nền tcp-acceptor chờ người khác kết nối tới
        return self.tcp_port                                   # Trả về cổng thực tế đang mở

    def stop(self):
        """Gửi khung `BYE|` đóng toàn bộ phiên chat đang mở và tắt socket lắng nghe."""
        self.state.stop_event.set()                            # Bật cờ dừng chung để tất cả các luồng TCP biết cần thoát vòng lặp
        with self.state.lock:                                  # Khóa state khi lấy danh sách & xóa sạch trạng thái chat
            receivers = list(self._file_receivers.items())     # Chụp lại danh sách các luồng đang nhận tệp dở
            socks = list(self.state.chat_socks.items())        # Chụp lại danh sách toàn bộ socket chat đang mở
            self.state.chat_socks.clear()                      # Xóa bảng socket chat
            self.state.partner = None                          # Thoát trạng thái đang chat 1-1
            self.state.group = None                            # Thoát trạng thái đang ở phòng nhóm
        for pkey, sock in socks:                               # Lần lượt chào tạm biệt và đóng từng socket chat
            self._local_closed.add(id(sock))                   # Đánh dấu là do chính ta đóng để _receiver không in nhầm "Mất kết nối"
            with self.state.send_lock(pkey):                   # Dùng khóa gửi riêng của đối tác để không đè byte với tin đang gửi
                try:
                    sock.sendall(b"BYE|")                      # Gửi khung BYE| báo đối tác mình thoát lịch sự
                except OSError:
                    pass                                       # Nếu đầu kia đã tắt trước thì bỏ qua lỗi
            self._close(sock)                                  # Đóng socket chat
        for _, file_sock in receivers:                         # Đóng hết các socket đang nhận tệp dở
            self._local_closed.add(id(file_sock))              # Đánh dấu là do mình chủ động đóng
            self._close(file_sock)                             # Đóng socket giúp recv() trong _recv_file() văng ra ngay để kịp xóa tệp .part
        if self._server:                                       # Nếu socket lắng nghe đã được mở
            self._close(self._server)                          # Đóng socket server để _acceptor thoát

        # Đóng socket nhận tệp ở trên giúp recv() thoát ngay lập tức để xóa tệp .part.
        # Phải nhả state.lock trước khi join vì luồng nhận cũng cần khóa này (tránh Deadlock).
        for receiver, _ in receivers:                          # Chờ tối đa 3s cho mỗi luồng nhận file dọn sạch tệp .part rồi mới tắt hẳn
            receiver.join(timeout=3.0)

    def _acceptor(self):
        """[LUỒNG TCP ACCEPTOR]: Chấp nhận kết nối đến và giao mỗi kết nối cho 1 luồng receiver riêng."""
        while not self.state.stop_event.is_set():              # Lặp liên tục cho tới khi người dùng /quit
            try:
                csock, addr = self._server.accept()            # Chờ người khác connect() tới -> trả về socket riêng (csock) và (ip, port) nguồn
            except socket.timeout:                             # Quá 1s chưa có ai kết nối -> quay lại vòng lặp kiểm tra stop_event
                continue
            except OSError:                                    # Socket server đã bị đóng (trong stop()) -> thoát luồng
                break
            csock.settimeout(1.0)                              # Đặt timeout 1s cho socket mới để luồng _receiver có thể kiểm tra stop_event
            # Đẻ ngay 1 luồng _receiver riêng phục vụ kết nối này (pkey=None, pname=None, is_chat=False vì chưa biết là chat hay file)
            threading.Thread(target=self._receiver, args=(csock, addr, None, None, False), daemon=True).start()

    def _receiver(self, sock, addr, pkey, pname, is_chat):
        """[LUỒNG TCP RECEIVER - 1 LUỒNG/KẾT NỐI]: Đọc liên tục khung trên 1 kết nối TCP."""
        rip, rport = addr                                      # Tách địa chỉ IP nguồn (rip) và cổng nguồn tạm thời (rport) của đầu kia
        pname = pname or rip                                   # Nếu chưa biết tên đối tác thì tạm hiển thị IP
        reader = StreamReader(sock, self.state.stop_event)     # Bọc socket trong StreamReader để tách khung chính xác
        graceful = False                                       # Cờ đánh dấu kết nối có đóng êm đẹp (nhận BYE hoặc xong FILE) hay không

        def ensure_id():
            """Dự phòng nhận diện nếu client thô (như netcat) gửi MSG mà không gửi IDENT trước."""
            nonlocal pkey, pname                               # Cho phép sửa biến pkey, pname của hàm _receiver bên ngoài
            if pkey:                                           # Nếu đã biết danh tính (từ IDENT hoặc do mình chủ động connect) -> dùng luôn
                return pkey, pname
            with self.state.lock:                              # Tìm trong danh sách peer online xem có ai trùng IP nguồn không
                found = [p for p in self.state.peers.values() if p["ip"] == rip]
            if len(found) == 1:                                # Nếu đúng duy nhất 1 người dùng IP đó -> nhận diện được luôn
                pkey, pname = found[0]["key"], found[0]["name"]
            else:                                              # Nếu không có hoặc nhiều máy trùng IP (localhost) -> dùng tạm "ip:port"
                pkey = pname = f"{rip}:{rport}"
            return pkey, pname

        try:
            while not self.state.stop_event.is_set():          # Vòng lặp chính: đọc lần lượt từng khung trên kết nối TCP này
                ftype = reader.read_type()                     # Đọc loại khung tiếp theo ("IDENT", "MSG", "GMSG", "FILE", "BYE"...)
                if not ftype:                                  # Trả về None nghĩa là đầu kia đóng kết nối (EOF) hoặc chương trình đang dừng
                    break

                # 1. IDENT: ghi nhận tên & cổng lắng nghe (CHƯA đăng ký chat_socks vì có thể là kết nối FILE!)
                if ftype == "IDENT":
                    pname = reader.read_field().decode("utf-8", errors="replace").strip() or rip  # Đọc trường <tên>, rỗng thì dùng IP
                    port = int(reader.read_field())            # Đọc trường <cổng_tcp> và đổi sang số nguyên
                    pkey = self.state.peer_key(rip, port)      # Ghép thành khóa định danh duy nhất "ip:port"
                    with self.state.lock:
                        self.state.peer_names[pkey] = pname    # Lưu tên hiển thị của đối tác vào state

                # 2. MSG: tin nhắn trò chuyện 1-1 -> in ngay nếu đúng đối tác, ngược lại lưu chưa đọc
                elif ftype == "MSG":
                    pk, pn = ensure_id()                       # Đảm bảo đã có mã định danh & tên người gửi
                    is_chat = True                             # Xác nhận đây chính là socket chat (không phải socket truyền file)
                    with self.state.lock:
                        self.state.chat_socks.setdefault(pk, sock)  # Lưu socket vào chat_socks (nếu chưa có) để tái sử dụng chiều gửi lại
                    size = int(reader.read_field())            # Đọc trường <số_byte_utf8> của nội dung tin nhắn
                    if not (0 <= size <= MAX_MSG_BYTES):       # Chặn kích thước âm hoặc vượt quá 1 MB
                        raise ValueError("Tin nhắn quá lớn.")
                    text = reader.read_exact(size).decode("utf-8", errors="replace")  # Đọc đúng chính xác size byte rồi giải mã UTF-8
                    with self.state.lock:
                        active = self.state.partner == pk      # Kiểm tra mình có đang mở khung chat với đúng người này không
                        if not active:                         # Nếu đang ở màn hình chính hoặc chat người khác -> cất vào danh sách chưa đọc
                            self.state.unread.setdefault(pk, []).append((pn, text))
                            cnt = len(self.state.unread[pk])   # Đếm tổng số tin chưa đọc từ người này
                    # In thẳng tin nhắn nếu đang mở khung chat với họ; ngược lại chỉ in dòng thông báo có tin mới
                    self.state.output(f"[{pn}] {text}" if active else f"[*] Tin nhắn mới từ {pn} ({cnt} tin chưa đọc)")

                # 3. GMSG: tin nhắn nhóm P2P -> chỉ nhận nếu bản thân là thành viên nhóm đó
                elif ftype == "GMSG":
                    pk, pn = ensure_id()                       # Đảm bảo có định danh & tên người gửi
                    is_chat = True                             # Xác nhận đây là socket chat
                    with self.state.lock:
                        self.state.chat_socks.setdefault(pk, sock)  # Lưu lại socket chat để tái sử dụng
                    grp = self.state.clean_group(reader.read_field().decode("utf-8", errors="replace"))  # Đọc & chuẩn hóa tên <nhóm>
                    size = int(reader.read_field())            # Đọc trường <số_byte_utf8> của tin nhắn nhóm
                    if not (0 <= size <= MAX_MSG_BYTES):       # Kiểm tra giới hạn an toàn 1 MB
                        raise ValueError("Tin nhắn nhóm quá lớn.")
                    text = reader.read_exact(size).decode("utf-8", errors="replace")  # Đọc đủ chính xác size byte và giải mã UTF-8
                    with self.state.lock:
                        in_grp = grp in self.state.my_groups   # Kiểm tra bản thân có thuộc nhóm này không (đã rời nhóm thì bỏ qua)
                        active = self.state.group == grp       # Kiểm tra màn hình hiện tại có đang mở đúng nhóm này không
                        if in_grp and not active:              # Có trong nhóm nhưng đang xem chỗ khác -> lưu vào tin nhóm chưa đọc
                            self.state.group_unread.setdefault(grp, []).append((pn, text))
                            cnt = len(self.state.group_unread[grp])
                    if in_grp:                                 # Chỉ hiển thị nếu mình thực sự là thành viên nhóm
                        self.state.output(
                            f"[#{grp} | {pn}] {text}"
                            if active else f"[*] Tin nhắn mới trong nhóm #{grp} từ {pn} ({cnt} tin chưa đọc)"
                        )

                # 4. FILE: nhận tệp theo luồng 64 KB vào downloads/
                elif ftype == "FILE":
                    _, pn = ensure_id()                        # Lấy tên người gửi tệp để in thông báo
                    fname = reader.read_field().decode("utf-8", errors="replace")  # Đọc trường <tên_tệp>
                    fsize = int(reader.read_field())           # Đọc trường <số_byte> kích thước tệp
                    if fsize < 0:                              # Chặn kích thước tệp âm
                        raise ValueError("Kích thước tệp không hợp lệ.")
                    receiver = threading.current_thread()      # Lấy đối tượng luồng hiện tại
                    with self.state.lock:
                        if self.state.stop_event.is_set():     # Nếu chương trình đang tắt thì không bắt đầu nhận file nữa
                            break
                        self._file_receivers[receiver] = sock  # Đăng ký luồng nhận file để stop() biết mà đợi xóa .part nếu user /quit
                    try:
                        self._recv_file(reader, sock, pn, fname, fsize)  # Bắt đầu đọc từng khối 64 KB và lưu file
                    finally:
                        with self.state.lock:
                            self._file_receivers.pop(receiver, None)     # Nhận xong (hoặc lỗi) -> hủy đăng ký khỏi _file_receivers
                    if not is_chat:                            # Nếu đây là kết nối chuyên dụng chỉ để truyền file -> đánh dấu đóng sạch và thoát
                        graceful = True
                        break

                # 5. BYE: đối tác chủ động /leave hoặc /quit -> đóng sạch và quay về dấu nhắc chính
                elif ftype == "BYE":
                    pk, pn = ensure_id()                       # Lấy định danh & tên đối tác
                    graceful = True                            # Đánh dấu đóng lịch sự (để khối finally không báo "Mất kết nối")
                    with self.state.lock:
                        old = self.state.chat_socks.pop(pk, None)  # Gỡ socket của đối tác khỏi danh sách chat đang mở
                        was_active = self.state.partner == pk      # Kiểm tra có đang mở màn hình chat với người này không
                        if was_active:
                            self.state.partner = None              # Đưa dấu nhắc về màn hình chính
                    if old and old is not sock:                # Nếu trước đó có 1 socket cũ khác của cùng đối tác -> đóng nốt
                        self._local_closed.add(id(old))
                        self._close(old)
                    self.state.output(
                        f"[*] {pn} đã rời khỏi cuộc trò chuyện. Đã quay lại dấu nhắc chính."
                        if was_active else f"[*] {pn} đã đóng cuộc trò chuyện."
                    )
                    break                                      # Thoát vòng đọc -> xuống finally đóng socket
                elif ftype == "FILE_ACK":                      # Phòng trường hợp nhận nhầm khung FILE_ACK trên luồng này -> đọc bỏ trường "OK"
                    reader.read_field()
        except Exception as exc:                               # Bắt mọi lỗi mạng/giao thức (TimeoutError, EOFError, ValueError, OSError...)
            if not self.state.stop_event.is_set() and id(sock) not in self._local_closed:
                self.state.output(f"[!] Lỗi kết nối từ {pname}: {exc}")  # Chỉ báo lỗi nếu không phải do ta tự thoát/đóng
        finally:
            # [MỤC 5.3]: Nếu đối tác ngắt kết nối đột ngột / bị crash -> báo lỗi & quay về dấu nhắc chính
            local = id(sock) in self._local_closed             # Kiểm tra socket này có phải do chính mình tự đóng (/leave, /quit) không
            self._local_closed.discard(id(sock))               # Xóa khỏi tập theo dõi để giải phóng bộ nhớ
            if is_chat and pkey:                               # Chỉ xử lý dọn dẹp trạng thái chat nếu đây là socket chat
                with self.state.lock:
                    # Chỉ gỡ chat_socks[pkey] nếu nó vẫn đang trỏ tới ĐÚNG socket này (tránh gỡ nhầm socket mới vừa mở lại)
                    removed = self.state.chat_socks.pop(pkey, None) if self.state.chat_socks.get(pkey) is sock else None
                    was_active = self.state.partner == pkey    # Kiểm tra có đang chat trực tiếp với người này không
                    if removed and was_active:
                        self.state.partner = None              # Đưa người dùng quay về dấu nhắc chính
                # Nếu socket bị ngắt BẤT THƯỜNG (không BYE, không tự đóng, không /quit) -> thông báo mất kết nối
                if removed and not graceful and not local and not self.state.stop_event.is_set():
                    self.state.output(
                        f"[*] Mất kết nối với {pname}. Đã quay lại dấu nhắc chính."
                        if was_active else f"[*] Mất kết nối nền với {pname}."
                    )
            self._close(sock)                                  # Luôn luôn đóng socket khi kết thúc luồng để tránh rò rỉ tài nguyên

    def _recv_file(self, reader, sock, sender, raw_name, fsize):
        """[TRỌNG TÂM MỤC 3.4 & 5.3] Nhận tệp vào `.part`; xong mới đổi tên, lỗi thì XÓA `.part`."""
        name = safe_filename(raw_name)                         # Lọc tên tệp an toàn (chặn ../../ và ký tự cấm)
        os.makedirs(self.downloads_dir, exist_ok=True)         # Đảm bảo thư mục downloads/ tồn tại
        # Tạo đường dẫn tệp tạm có đuôi uuid 8 ký tự ngẫu nhiên để 2 người gửi trùng tên cùng lúc không ghi đè nhau
        part = os.path.join(self.downloads_dir, f".{name}.{uuid.uuid4().hex[:8]}.part")
        self.state.output(f"[*] Đang nhận '{name}' từ {sender} ({fmt_size(fsize)}) ...")
        got, last_pct = 0, 0                                   # got: số byte đã nhận; last_pct: mốc % lần in tiến độ gần nhất
        try:
            with open(part, "wb") as fp:                       # Mở tệp tạm ở chế độ ghi nhị phân ("wb" = write binary)
                def write_chunk(chunk):                        # Hàm callback được stream_exact() gọi mỗi khi đọc xong 1 khối <= 64 KB
                    nonlocal got, last_pct                     # Cho phép cập nhật biến got và last_pct ở hàm _recv_file bên ngoài
                    fp.write(chunk)                            # Ghi thẳng khối byte vừa nhận xuống đĩa
                    got += len(chunk)                          # Cộng dồn tổng số byte đã nhận
                    if fsize > 0:                              # Tính tiến độ cho tệp có kích thước > 0
                        pct = int(got * 100 / fsize)           # Phần trăm hiện tại (0..100)
                        if pct - last_pct >= 25 and pct < 100: # Cứ tăng thêm mỗi 25% (25%, 50%, 75%) thì in thanh tiến độ 1 lần
                            last_pct = pct
                            self.state.output(f"[*] Đang nhận '{name}' ({fmt_size(fsize)}) {progress_bar(got, fsize)}")
                reader.stream_exact(fsize, write_chunk)        # Lặp đọc ĐÚNG fsize byte và gọi write_chunk() cho từng khối

            # Đủ 100% byte -> chọn tên không ghi đè (`slides (1).pdf`) rồi đổi tên nguyên tử `os.replace`
            with self._file_lock:                              # Khóa lại để 2 luồng không cùng chọn trùng 1 tên đích
                stem, ext = os.path.splitext(name)             # Tách tên và đuôi mở rộng (VD: "slides.pdf" -> "slides", ".pdf")
                dest, idx = os.path.join(self.downloads_dir, name), 1  # Thử tên gốc trước, bộ đếm trùng bắt đầu từ 1
                while os.path.exists(dest):                    # Nếu tên tệp đã tồn tại -> đổi thành "stem (1)ext", "stem (2)ext"...
                    dest, idx = os.path.join(self.downloads_dir, f"{stem} ({idx}){ext}"), idx + 1
                os.replace(part, dest)                         # Đổi tên tệp tạm .part thành tệp hoàn chỉnh (an toàn/nguyên tử)
            try:
                sock.sendall(FILE_ACK_OK)                      # Chỉ gửi xác nhận FILE_ACK|OK| SAU KHI tệp đã lưu xong xuôi vào dest
            except OSError:
                pass                                           # Nếu bên gửi đã đóng sớm thì bỏ qua lỗi gửi ACK
            self.state.output(f"[*] Đã nhận '{name}' từ {sender} ({fmt_size(fsize)}) {progress_bar(fsize, fsize)} Hoàn tất -> {dest}")
        except Exception as exc:                               # Bắt mọi lỗi khi đang nhận (đứt mạng, timeout, /quit, đầy ổ cứng...)
            if os.path.exists(part):                           # Nếu tệp tạm .part vẫn còn trên đĩa
                os.remove(part)                                # Mục 5.3: BẮT BUỘC xóa sạch tệp nhận dở
            self.state.output(f"[!] Nhận tệp '{name}' bị gián đoạn ({exc}). Đã xóa tệp nhận dở.")
            raise                                              # Ném lại lỗi để _receiver biết là nhận thất bại

    def _ensure_socket(self, peer):
        """Tái sử dụng socket TCP 2 chiều đang có, hoặc gọi `connect()` (bắt tay 3 bước TCP) mở mới."""
        with self.state.lock:
            existing = self.state.chat_socks.get(peer["key"])  # Kiểm tra đã có sẵn socket chat với đối tác này chưa
        if existing:                                           # Có rồi -> trả về dùng lại ngay (reused=True), không cần bắt tay lại
            return existing, True, None
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)  # Chưa có -> tạo socket TCP IPv4 mới
        sock.settimeout(5.0)                                   # Giới hạn tối đa 5s cho quá trình connect() & gửi IDENT
        try:
            sock.connect((peer["ip"], peer["port"]))           # Bắt tay 3 bước TCP (SYN -> SYN-ACK -> ACK) tới IP & cổng đối tác
            sock.sendall(f"IDENT|{self.state.my_name}|{self.state.my_tcp_port}|".encode("utf-8"))  # Xưng tên và cổng TCP của mình ngay lập tức
        except OSError as exc:                                 # Kết nối thất bại (đối tác tắt máy, sai cổng, bị tường lửa chặn...)
            self._close(sock)                                  # Đóng socket lỗi
            return None, False, f"Không thể kết nối đến {peer['name']} ({peer['ip']}:{peer['port']}): {exc}"
        sock.settimeout(1.0)                                   # Kết nối xong -> hạ timeout xuống 1s cho vòng lặp đọc trong _receiver
        with self.state.lock:
            self.state.chat_socks[peer["key"]] = sock          # Lưu socket mới vào bảng chat_socks để gửi/nhận về sau
        # Tạo ngay luồng _receiver để lắng nghe tin nhắn trả lời từ đối tác trên CHÍNH socket vừa mở (is_chat=True)
        threading.Thread(
            target=self._receiver, args=(sock, (peer["ip"], peer["port"]), peer["key"], peer["name"], True), daemon=True
        ).start()
        return sock, False, None                               # Trả về (socket mới, reused=False, không lỗi)

    def open_chat(self, peer):
        """Mở hoặc chuyển sang trò chuyện 1-1 và xả danh sách tin chưa đọc của đối tác."""
        sock, reused, err = self._ensure_socket(peer)          # Lấy socket đang có hoặc tự kết nối mới tới đối tác
        if not sock:                                           # Nếu không kết nối được -> báo lỗi
            return False, err, []
        with self.state.lock:
            self.state.partner = peer["key"]                   # Đặt người này làm đối tác chat 1-1 hiện tại
            self.state.group = None                            # Thoát khung hiển thị nhóm (vẫn giữ tư cách thành viên trong my_groups)
            unread = self.state.unread.pop(peer["key"], [])    # Lấy toàn bộ tin chưa đọc của đối tác này (và xóa khỏi kho chưa đọc)
        verb = "Đã chuyển sang" if reused else "Đã kết nối với"  # Phân biệt câu chữ: chuyển qua socket cũ hay mới kết nối
        return True, f"{verb} {peer['name']} ({peer['ip']}:{peer['port']})", unread  # Trả về trạng thái, thông báo và list tin chưa đọc

    def send_msg(self, text):
        """Đóng khung `MSG|<số_byte_utf8>|<text>` và gửi tin 1-1 bằng `sendall()` dưới `send_lock`."""
        with self.state.lock:
            pk = self.state.partner                            # Lấy khóa của đối tác đang chat 1-1
            sock = self.state.chat_socks.get(pk) if pk else None  # Lấy socket tương ứng
            pname = self.state.peer_names.get(pk, pk) if pk else None  # Lấy tên hiển thị của đối tác
        if not pk:                                             # Chưa chọn đối tác nào (đang ở dấu nhắc chính)
            return False, "Bạn chưa chọn đối tác. Dùng /list rồi /chat <tên|số> hoặc /group <tên>."
        if not sock:                                           # Có partner nhưng socket đã bị đóng từ trước
            with self.state.lock:
                self.state.partner = None
            return False, f"Kết nối với {pname} đã đóng. Hãy /chat lại."
        payload = text.encode("utf-8")                         # PHẢI encode UTF-8 trước để lấy đúng số BYTE tiếng Việt có dấu!
        frame = f"MSG|{len(payload)}|".encode("utf-8") + payload  # Đóng khung: b"MSG|<số_byte>|" + nội dung dạng bytes
        with self.state.send_lock(pk):                         # Khóa chiều gửi riêng cho đối tác pk (tránh 2 luồng gửi xen byte)
            try:
                sock.sendall(frame)                            # Gửi đảm bảo HẾT toàn bộ mảng byte của khung
                return True, None                              # Gửi thành công
            except OSError:                                    # Đường truyền đã đứt khi gửi
                self._local_closed.add(id(sock))               # Đánh dấu ta tự dọn socket này
                with self.state.lock:
                    self.state.chat_socks.pop(pk, None)        # Gỡ socket hỏng
                    self.state.partner = None                  # Đưa dấu nhắc về màn hình chính
                self._close(sock)                              # Đóng socket hỏng
                return False, f"Mất kết nối với {pname}. Đã quay lại dấu nhắc chính."

    def send_group_msg(self, group, text):
        """[CHAT NHÓM P2P - MESH FAN-OUT] Gửi khung `GMSG` qua TCP tới từng thành viên trong nhóm."""
        payload = text.encode("utf-8")                         # Chuyển nội dung tin nhắn sang bytes UTF-8
        frame = f"GMSG|{group}|{len(payload)}|".encode("utf-8") + payload  # Đóng khung tin nhắn nhóm 1 lần, dùng gửi cho mọi thành viên
        members = self.state.group_members(group)              # Lấy danh sách thành viên khác đang trực tuyến trong nhóm
        sent, failed = 0, []                                   # Đếm số người gửi thành công và danh sách người gửi lỗi
        for peer in members:                                   # Duyệt từng thành viên (mô hình P2P mesh: gửi trực tiếp tới từng người)
            ok, err = False, ""
            for _ in range(2):                                 # Tối đa 2 lần thử: nếu socket cũ vừa hỏng thì mở socket mới gửi lại 1 lần
                sock, reused, err = self._ensure_socket(peer)  # Lấy socket cũ hoặc kết nối mới
                if not sock:                                   # Không mở được kết nối -> bỏ qua người này
                    break
                with self.state.send_lock(peer["key"]):        # Khóa chiều gửi cho thành viên này
                    try:
                        sock.sendall(frame)                    # Gửi toàn bộ khung GMSG
                        ok = True
                        break                                  # Gửi thành công -> thoát vòng thử lại
                    except OSError as exc:                     # Gửi thất bại (có thể socket cũ đã chết ngầm)
                        err = str(exc)
                        self._local_closed.add(id(sock))       # Đánh dấu đóng socket chết
                        with self.state.lock:
                            self.state.chat_socks.pop(peer["key"], None)  # Xóa socket chết để vòng sau _ensure_socket() mở cái mới
                        self._close(sock)
                if not reused:                                 # Nếu ngay từ socket MỚI TINH mà gửi vẫn lỗi -> không cần thử lại nữa
                    break
            if ok:                                             # Ghi nhận kết quả cho thành viên hiện tại
                sent += 1
            else:
                failed.append(f"{peer['name']}: {err}")
        return sent, failed                                    # Trả về (số người nhận được, danh sách lỗi)

    def leave_chat(self):
        """Gửi `BYE|` đóng cuộc trò chuyện 1-1 hiện tại và giải phóng socket."""
        with self.state.lock:
            pk = self.state.partner                            # Kiểm tra hiện có đang chat 1-1 với ai không
            if not pk:
                return False, "Bạn hiện không ở trong cuộc trò chuyện nào."
            pname = self.state.peer_names.get(pk, pk)          # Lấy tên đối tác để in thông báo
            self.state.partner = None                          # Thoát chế độ chat 1-1 về dấu nhắc chính
            sock = self.state.chat_socks.pop(pk, None)         # Gỡ socket ra khỏi bảng quản lý
        if sock:                                               # Nếu socket vẫn còn mở
            self._local_closed.add(id(sock))                   # Đánh dấu tự đóng để _receiver không báo nhầm "Mất kết nối"
            with self.state.send_lock(pk):                     # Khóa gửi rồi gửi khung BYE| chào tạm biệt
                try:
                    sock.sendall(b"BYE|")
                except OSError:
                    pass
            self._close(sock)                                  # Đóng socket
        return True, f"Đã đóng cuộc trò chuyện với {pname}."

    def send_file(self, raw_path):
        """Kiểm tra tệp tồn tại rồi sinh luồng `File sender` riêng cho đối tác 1-1 hoặc cả nhóm."""
        path = os.path.expanduser(raw_path.strip().strip('"').strip("'"))  # Bỏ dấu cách/nháy kép bao đường dẫn (khi kéo thả file) và mở rộng '~'
        if not path or not os.path.isfile(path):               # Kiểm tra đường dẫn phải là 1 tệp thật (không phải thư mục hay không tồn tại)
            return False, f"Không tìm thấy tệp hợp lệ: {path}"
        fsize = os.path.getsize(path)                          # Lấy kích thước tệp chính xác tính bằng byte
        fname = os.path.basename(path)                         # Lấy tên tệp gốc (bỏ phần thư mục phía trước, VD "C:\a\b.pdf" -> "b.pdf")

        with self.state.lock:
            grp, pk = self.state.group, self.state.partner     # Xem người dùng đang ở trong nhóm hay đang chat 1-1
            peer = self.state.peers.get(pk) if pk else None    # Lấy thông tin đối tác 1-1 nếu có
        targets = self.state.group_members(grp) if grp else ([peer] if peer else [])  # Danh sách người nhận: cả nhóm hoặc 1 đối tác
        if not targets:                                        # Không có ai để gửi (chưa /chat hoặc nhóm chỉ có mình)
            return False, "Không có đối tác/thành viên nhóm trực tuyến để gửi tệp."

        for target in targets:                                 # Tạo 1 luồng _file_worker chạy nền RIÊNG cho từng người nhận (không chặn chat!)
            threading.Thread(target=self._file_worker, args=(target, path, fname, fsize), daemon=True).start()
        return True, ""                                        # Trả về ngay lập tức để người dùng tiếp tục gõ phím chat bình thường

    def _file_worker(self, peer, path, fname, fsize):
        """[LUỒNG FILE SENDER]: Mở kết nối TCP RIÊNG gửi từng khối 64 KB -> KHÔNG CHẶN CHAT!"""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)  # Mở 1 socket TCP ĐỘC LẬP hoàn toàn với socket chat
        sock.settimeout(5.0)                                   # Giới hạn 5s cho bước bắt tay connect() ban đầu
        try:
            sock.connect((peer["ip"], peer["port"]))           # Bắt tay 3 bước TCP tạo kênh riêng để truyền tệp
            sock.settimeout(FILE_TIMEOUT)                      # Nâng timeout lên 30s cho các thao tác gửi khối dữ liệu lớn
            sock.sendall(f"IDENT|{self.state.my_name}|{self.state.my_tcp_port}|".encode("utf-8"))  # Xưng danh người gửi
            sock.sendall(f"FILE|{safe_filename(fname)}|{fsize}|".encode("utf-8"))                  # Gửi header khung FILE|<tên>|<byte>|
            self.state.output(f"[*] Đang gửi {fname} ({fmt_size(fsize)}) đến {peer['name']} ...")
            sent, last_pct = 0, 0                              # sent: số byte đã gửi; last_pct: mốc % gần nhất đã in
            with open(path, "rb") as fp:                       # Mở tệp cần gửi ở chế độ đọc nhị phân ("rb" = read binary)
                while chunk := fp.read(CHUNK_SIZE):            # Toán tử := vừa đọc tối đa 64 KB vừa gán vào chunk; hết tệp (b"") thì dừng
                    sock.sendall(chunk)                        # Đẩy toàn bộ khối 64 KB vừa đọc qua mạng
                    sent += len(chunk)                         # Cộng dồn số byte đã gửi
                    if fsize > 0:                              # Tính và in thanh tiến độ tại các mốc 25%, 50%, 75%
                        pct = int(sent * 100 / fsize)
                        if pct - last_pct >= 25 and pct < 100:
                            last_pct = pct
                            self.state.output(f"[*] Đang gửi {fname} ({fmt_size(fsize)}) {progress_bar(sent, fsize)}")
            wait_file_ack(sock)                                # BẮT BUỘC chờ máy nhận trả đủ FILE_ACK|OK| (đã lưu đĩa xong)
            self.state.output(f"[*] Đang gửi {fname} ({fmt_size(fsize)}) {progress_bar(fsize, fsize)} Hoàn tất.")
        except Exception as exc:                               # Bắt mọi lỗi (rớt mạng, máy nhận không ACK, lỗi đọc đĩa...)
            self.state.output(f"[!] Gửi tệp '{fname}' đến {peer['name']} thất bại: {exc}")
        finally:
            self._close(sock)                                  # Luôn đóng socket truyền tệp riêng khi xong hoặc gặp lỗi
