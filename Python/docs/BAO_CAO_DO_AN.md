# BÁO CÁO ĐỒ ÁN LẬP TRÌNH SOCKET
## ỨNG DỤNG TRÒ CHUYỆN VÀ CHIA SẺ TỆP TRONG MẠNG LAN (PEER-TO-PEER)

---

**Thông tin nhóm thực hiện** *(sinh viên điền thông tin thực tế trước khi xuất PDF/Word)*:

| Hạng mục | Nội dung |
|---|---|
| Học phần | Mạng máy tính / Lập trình mạng (Socket Programming) |
| Đề tài | Ứng dụng trò chuyện và chia sẻ tệp trong mạng LAN (Console, TCP & UDP) |
| Thành viên nhóm | 1. [Họ và tên SV 1 – MSSV]<br>2. [Họ và tên SV 2 – MSSV]<br>3. [Họ và tên SV 3 – MSSV] *(nếu có)* |
| Giảng viên hướng dẫn | [Tên giảng viên] |
| Ngôn ngữ & Công cụ | Python 3 (Socket API gốc, `threading`), `prompt_toolkit`, Wireshark |
| Thời gian thực hiện | Tháng 12/2026 |

---

## MỤC LỤC

1. Tổng quan bài toán và mục tiêu đồ án
2. Kiến trúc hệ thống và tổ chức mã nguồn
3. Mô hình đa luồng (Thread Model) và đồng bộ dữ liệu
4. Thiết kế giao thức tầng ứng dụng và cơ chế đóng khung (Framing)
5. Giao diện dòng lệnh không gián đoạn và xử lý lỗi
6. Các vấn đề thực tế gặp phải và giải pháp khắc phục
7. Phân tích gói tin mạng bằng Wireshark
8. Các bước chạy chương trình, kết quả thu được và đánh giá
9. Kết luận và hướng phát triển

---

## 1. TỔNG QUAN BÀI TOÁN VÀ MỤC TIÊU ĐỒ ÁN

### 1.1. Mô tả bài toán

Trong môi trường mạng nội bộ (LAN/Wi-Fi như phòng thực hành, văn phòng hoặc nhóm làm việc), người dùng thường có nhu cầu trao đổi tin nhắn văn bản nhanh chóng và gửi tệp tin trực tiếp mà không phụ thuộc vào máy chủ trung gian hay kết nối Internet.

Đồ án xây dựng một ứng dụng **ngang hàng (Peer-to-Peer – P2P)** chạy trên cửa sổ dòng lệnh (`lanchat.py`), trong đó mọi máy tham gia đều chạy cùng một chương trình, vừa đóng vai trò client vừa đóng vai trò server. Chương trình đáp ứng bốn nhóm chức năng cốt lõi:

1. **Tự động phát hiện các máy ngang hàng (Peer Discovery):** Không cần nhập thủ công địa chỉ IP; mỗi máy tự quảng bá sự hiện diện và duy trì danh sách người dùng trực tuyến cùng trạng thái (`online` / `away`).
2. **Trò chuyện thời gian thực đa đối tác:** Cho phép chọn đối tác bất kỳ, gửi và nhận tin nhắn tức thì kể cả khi đang gõ; tự động lưu tin nhắn và đếm số tin chưa đọc từ những người không phải đối tác hiện tại.
3. **Truyền tệp tin cậy và song song:** Gửi tệp nhị phân/văn bản bất kỳ kèm thanh tiến độ phần trăm, lưu tự động vào thư mục `downloads/`, đồng thời vẫn đảm bảo trò chuyện bình thường trong suốt thời gian truyền tệp.
4. **Ổn định và xử lý lỗi đầy đủ:** Xử lý ngắt kết nối đột ngột, timeout, nhận thiếu byte (`partial recv`), tệp không tồn tại, truyền tệp bị gián đoạn và lệnh nhập sai.

### 1.2. Lý do kết hợp hai giao thức tầng giao vận: UDP và TCP

Ứng dụng sử dụng có chủ đích cả hai giao thức UDP và TCP, mỗi giao thức đảm nhiệm đúng vai trò phù hợp với bản chất kỹ thuật của nó:

| Tiêu chí so sánh | UDP (RFC 768) | TCP (RFC 9293) | Vai trò trong `lanchat.py` |
|---|---|---|---|
| Thiết lập kết nối | Không hướng kết nối (connectionless) | Hướng kết nối (bắt tay 3 bước: SYN, SYN-ACK, ACK) | UDP dùng phát hiện peer không cần biết trước IP; TCP dùng phiên chat & truyền tệp |
| Độ tin cậy | Không đảm bảo (best-effort), có thể mất/đảo gói | Đảm bảo gửi đủ, đúng thứ tự, tự phát lại khi mất gói | Mất 1 gói hiện diện UDP không sao vì 3 giây sau gửi lại; tin nhắn và tệp tuyệt đối không được mất |
| Hỗ trợ Broadcast | Hỗ trợ gửi quảng bá `1-tới-nhiều` (`255.255.255.255`) | Chỉ hỗ trợ `1-tới-1` (unicast) | Chỉ UDP mới có thể quảng bá tới toàn mạng LAN để tìm máy ngang hàng |
| Ranh giới thông điệp | Bảo toàn ranh giới từng datagram | Luồng byte liên tục (byte stream), không có ranh giới | Dữ liệu TCP phải tự thiết kế cơ chế đóng khung (message framing) ở tầng ứng dụng |
| Chi phí (Overhead) | Header nhỏ (8 byte), độ trễ thấp | Header tối thiểu 20 byte, kiểm soát luồng & tắc nghẽn | UDP nhẹ cho tín hiệu nhịp tim (heartbeat) 3 giây/lần; TCP đảm bảo toàn vẹn byte cho tệp lớn |

---

## 2. KIẾN TRÚC HỆ THỐNG VÀ TỔ CHỨC MÃ NGUỒN

### 2.1. Kiến trúc tổng thể (P2P phân lớp)

Mỗi nút mạng (peer) chạy một tiến trình `lanchat.py` độc lập với kiến trúc phân tách rõ ràng thành 5 thành phần:

```mermaid
flowchart TD
    User["Người dùng (Bàn phím / Màn hình Console)"] --> CLI["Tầng Giao diện & Điều phối (console.py + lanchat.py)<br/>LanChatCLI: prompt_toolkit + patch_stdout()"]
    CLI --> State["Trạng thái dùng chung (console.py)<br/>SharedState được bảo vệ bởi RLock"]
    CLI --> Discovery["Tầng Phát hiện Peer (udp.py)<br/>UdpService: UDP Broadcaster (3s) & Listener (9999)"]
    CLI --> Transport["Tầng Truyền tải TCP (tcp.py)<br/>TcpService + StreamReader: Acceptor, Receiver, File Sender"]
    Discovery <--> State
    Transport <--> State
    Discovery <--> LAN_UDP["Mạng LAN - UDP Broadcast :9999"]
    Transport <--> LAN_TCP["Mạng LAN - TCP Unicast :5000+"]
    Transport --> Disk["Hệ thống tệp (downloads/)"]
```

### 2.2. Tổ chức mã nguồn theo 4 tệp gọn nhẹ (khớp phân công 3 thành viên)

Mã nguồn được tổ chức tinh gọn thành 4 tệp độc lập để dễ đọc, dễ bảo trì và khớp trực tiếp với phân công 3 thành viên trong nhóm:

| Tệp mã nguồn | Thành viên phụ trách | Vai trò chính |
|---|---|---|
| `code/udp.py` | Thành viên 1 (UDP) | Lớp `UdpService`, mã hóa/giải mã gói `HELLO`/`GOODBYE`, chạy 2 luồng `udp-broadcaster` (3s) và `udp-listener` (timeout 10s); hỗ trợ quảng bá đa card mạng Windows + `127.255.255.255` và đồng bộ nhóm P2P. |
| `code/tcp.py` | Thành viên 2 (TCP) | Hàm `wait_file_ack()`, `safe_filename()`, lớp `StreamReader` xử lý đóng khung & `partial recv`, lớp `TcpService` chạy `tcp-acceptor` (`SO_EXCLUSIVEADDRUSE` trên Windows), `tcp-recv` (1 luồng/kết nối) và `file-sender` (1 luồng & socket riêng/lần truyền); hỗ trợ chat 1-1, chat nhóm `GMSG`, dọn tệp `.part` khi đứt mạng lẫn `/quit`. |
| `code/console.py` | Thành viên 3 (Console) | Lớp `SharedState` bảo vệ dữ liệu chung bằng `threading.RLock` (chụp bản sao `_last_peers` & `_last_groups`), lớp `LanChatCLI` phân tích 9 lệnh CLI (`/list`, `/chat`, `/group`, `/send`, `/leave`, `/status`, `/help`, `/quit`, tin nhắn thường) và chạy `prompt_toolkit` + `patch_stdout()` + thanh trạng thái `_toolbar`. |
| `code/lanchat.py` | Thành viên 3 (Khởi chạy) | Điểm vào chương trình, phân tích tham số dòng lệnh (`--name`, `--port`, `--udp-port`, `--downloads-dir`, `--broadcast-addr`), tự động chuyển cổng dự phòng nếu cổng `5000` đang bận. |

---

## 3. MÔ HÌNH ĐA LUỒNG (THREAD MODEL) VÀ ĐỒNG BỘ DỮ LIỆU

### 3.1. Mô hình luồng theo yêu cầu kỹ thuật (Mục 5.1)

Ứng dụng triển khai đầy đủ mô hình 6 nhóm luồng (áp dụng bản cập nhật ngày 09/11/2026 cho phép mô hình *một luồng `TCP receiver` cho mỗi kết nối*):

| Tên luồng | Sự kiện chờ (Waits for) | Số lượng | Trách nhiệm cụ thể |
|---|---|---|---|
| **Main** | Bàn phím (`PromptSession.prompt`) | 1 | Đọc văn bản/lệnh người dùng nhập, thực thi các lệnh `/list`, `/chat`, `/send`, `/leave`, `/status`, `/help`, `/quit` và gửi khung `MSG` cho đối tác hiện tại. |
| **UDP broadcaster** | Bộ định thời 3 giây hoặc `_wake_event` | 1 | Gửi gói `HELLO\|<name>\|<tcp_port>\|<status>` mỗi 3 giây. Thức dậy ngay khi người dùng chạy `/status` hoặc khi phát hiện peer mới tham gia. Gửi `GOODBYE` trước khi thoát. |
| **UDP listener** | Socket UDP cổng `9999` (`recvfrom`, timeout `0.5s`) | 1 | Nhận gói `HELLO`/`GOODBYE`, cập nhật bảng `peers`, thông báo trực tuyến/ngoại tuyến/đổi trạng thái, và mỗi `1s` quét xóa các peer quá `10s` không phản hồi. |
| **TCP acceptor** | Socket TCP lắng nghe (`accept`, timeout `1s`) | 1 | Chấp nhận các kết nối TCP đến từ máy ngang hàng và khởi tạo một luồng `TCP receiver` độc lập cho mỗi kết nối. |
| **TCP receiver** | Socket TCP của kết nối tương ứng (`recv`, timeout `1s`) | 1 / mỗi kết nối TCP | Đọc liên tục các khung qua `StreamReader`. Nếu là kết nối trò chuyện: xử lý `IDENT`, `MSG`, `GMSG`, `BYE`. Nếu là kết nối truyền tệp: đọc luồng `FILE` ghi xuống đĩa và trả về `FILE_ACK`. |
| **File sender** | Đọc đĩa & ghi socket TCP | 1 / mỗi lần gửi tệp | Mở một kết nối TCP chuyên dụng tới đối tác, gửi `IDENT` + `FILE` theo từng khối `64 KB`, cập nhật tiến độ phần trăm, chờ `FILE_ACK` và đóng socket mà không làm chặn luồng chat. |

### 3.2. Đồng bộ hóa dữ liệu dùng chung và phòng tránh Race Condition

Vì nhiều luồng nền cùng truy cập trạng thái chung và cùng ghi ra màn hình console, hệ thống áp dụng 4 tầng khóa (Lock) độc lập, không lồng nhau theo vòng tròn để đảm bảo **không bao giờ xảy ra deadlock**:

1. **`SharedState.lock` (`threading.RLock`):** Bảo vệ toàn bộ các cấu trúc dữ liệu dùng chung gồm `peers`, `peer_names`, `_last_peers`, `_last_groups`, `partner`, `group`, `unread`, `group_unread`, `my_groups`, `chat_socks`. Các phương thức đọc luôn trả về bản sao (`dict(p)`) để luồng gọi không bao giờ thao tác trên đối tượng đang bị luồng khác sửa.
2. **`SharedState.send_lock(peer_key)` (`threading.Lock` theo từng kết nối):** Đảm bảo thao tác `sock.sendall()` cho mỗi kết nối TCP diễn ra nguyên tử, không bị xen kẽ byte giữa khung `MSG`/`GMSG` và khung `BYE` khi hai luồng cùng ghi vào một socket.
3. **`TcpService._file_lock` (`threading.Lock`):** Bảo vệ bước kiểm tra trùng tên và đổi tên tệp tạm `.part` thành tên tệp đích cuối cùng trong thư mục `downloads/`, tránh xung đột khi nhận đồng thời 2 tệp cùng tên.
4. **`SharedState.print_lock` (`threading.RLock`):** Bảo vệ lệnh `print(..., flush=True)` kết hợp với `prompt_toolkit.patch_stdout()`, tránh tình trạng hai luồng in cùng lúc làm trộn lẫn các dòng văn bản trên màn hình.

### 3.3. Cơ chế dừng luồng gọn gàng (Graceful Shutdown)

Mọi socket blocking (`recvfrom`, `accept`, `recv`) đều được đặt `settimeout(0.5s – 1.0s)` kết hợp cờ `threading.Event` (`stop_event`). Khi người dùng gõ `/quit`:
1. `UdpService.stop()` gửi gói `GOODBYE` ra mạng LAN, đánh thức `_wake` và đóng các socket UDP.
2. `TcpService.stop()` gửi `BYE|` tới mọi đối tác đang mở phiên chat, đánh dấu socket đóng chủ động trong `_local_closed` (tránh báo lỗi giả *"Mất kết nối"*), đóng socket lắng nghe và đóng các socket đang nhận tệp trong `_file_receivers`, sau đó nhả `state.lock` và `join()` các luồng nhận tệp để đảm bảo xóa sạch tệp tạm `.part` trước khi tiến trình thoát.

---

## 4. THIẾT KẾ GIAO THỨC TẦNG ỨNG DỤNG VÀ ĐÓNG KHUNG (FRAMING)

### 4.1. Giao thức UDP (Phát hiện hiện diện và trạng thái)

Mỗi datagram UDP được mã hóa UTF-8 dạng văn bản ngăn cách bởi ký tự `|`:

| Loại gói | Cấu trúc | Ví dụ thực tế | Ý nghĩa |
|---|---|---|---|
| Quảng bá hiện diện | `HELLO\|<name>\|<tcp_port>\|<status>[\|<g1,g2>]` | `HELLO\|Quan\|5000\|online\|nhom1` | Thông báo tên, cổng TCP, trạng thái (`online`/`away`) và danh sách nhóm đã tham gia (trường thứ 5 tùy chọn, tương thích ngược), phát mỗi 3 giây. |
| Rời mạng chủ động | `GOODBYE\|<name>\|<tcp_port>` | `GOODBYE\|Quan\|5000` | Thông báo thoát chương trình để các máy khác xóa khỏi `/list` ngay lập tức (không phải chờ hết 10 giây timeout). |

**Cơ chế định danh duy nhất `peer_key`:**
- Với máy ngang hàng khác trong mạng LAN (`src_ip` không thuộc tập IP cục bộ `self_ips`): `peer_key = "<src_ip>:<tcp_port>"`.
- Với phiên bản khác chạy trên **cùng một máy tính** (`src_ip` thuộc `self_ips` và `tcp_port != my_tcp_port`): `peer_key = "local:<tcp_port>"`. Cách chuẩn hóa này gom nhất quán các gói đến từ IP Wi-Fi, IP card ảo và `127.0.0.1` vào đúng một mục duy nhất, triệt tiêu hoàn toàn lỗi hiển thị trùng người dùng.
- Gói tin có `src_ip ∈ self_ips` và `tcp_port == my_tcp_port` luôn bị bỏ qua (lọc gói của chính mình).

### 4.2. Giao thức TCP và cơ chế đóng khung (Message Framing)

**Vấn đề của luồng byte TCP:** TCP không bảo toàn ranh giới giữa các lần gọi `send()`. Một thông điệp `MSG|50|...` có thể bị tách thành nhiều lần `recv()` nhỏ (**partial read / fragmentation**), hoặc hai thông điệp gửi sát nhau có thể bị gộp chung vào một lần `recv()` (**coalescing**). Nếu chỉ gọi `sock.recv(4096)` một lần và giải mã ngay, ứng dụng sẽ bị cắt mất nội dung hoặc ghép nhầm tin nhắn.

**Định dạng khung tự thiết kế:** Mỗi khung bắt đầu bằng phần header dạng văn bản kết thúc bởi ký tự phân tách `|`, trong đó phần payload có độ dài byte tường minh:

| Loại khung | Cấu trúc trên đường truyền | Ghi chú kỹ thuật |
|---|---|---|
| Định danh phiên | `IDENT\|<name>\|<tcp_port>\|` | Gửi đầu tiên sau khi mở kết nối TCP giúp bên nhận biết chính xác danh tính người gửi (đặc biệt khi nhiều phiên bản chạy trên cùng 1 IP). Tùy chọn để vẫn tương thích khi test bằng `netcat`. |
| Tin nhắn văn bản | `MSG\|<byte_length>\|<utf-8 bytes>` | `<byte_length>` là số **byte** sau khi mã hóa UTF-8 (không phải số ký tự `len(str)`), đảm bảo chính xác tuyệt đối với tiếng Việt có dấu và biểu tượng. |
| Tin nhắn nhóm | `GMSG\|<group_name>\|<byte_length>\|<utf-8 bytes>` | Gửi tin nhắn nhóm tin cậy theo mô hình P2P mesh fan-out tới từng thành viên trực tuyến trong nhóm; hỗ trợ lưu tin chưa đọc riêng cho từng nhóm. |
| Truyền tệp | `FILE\|<filename>\|<size_in_bytes>\|<raw file bytes>` | Chạy trên một kết nối TCP chuyên dụng riêng (hỗ trợ gửi 1-1 lẫn gửi song song cho cả nhóm). Tên tệp được lọc ký tự cấm và đường dẫn tương đối (`safe_filename`). |
| Xác nhận tệp | `FILE_ACK\|<status>\|` | Bên nhận gửi `FILE_ACK\|OK\|` sau khi ghi hoàn tất và `os.replace()` sang tệp đích. Bên gửi gọi `wait_file_ack()` đọc đủ chính xác từng byte `FILE_ACK\|OK\|` trong 5 giây mới báo hoàn tất. |
| Kết thúc chat | `BYE\|` | Gửi khi người dùng chạy `/leave` hoặc `/quit` để đóng phiên trò chuyện rõ ràng. |

**Thuật toán đọc khung `StreamReader` (`tcp.py`):**
- Duy trì một bộ đệm nội bộ `bytearray` (`buf`) cho mỗi socket.
- `read_type()`: bỏ qua ký tự `\r`, `\n` thừa giữa các khung (tương thích kiểm thử bằng `nc`), đọc tới dấu `|` đầu tiên để xác định loại khung.
- `read_field()`: tìm dấu `|` trong `buf`; nếu chưa có thì lặp `recv()` nối thêm vào `buf`, kiểm soát giới hạn `4096 byte` nhằm tránh tràn bộ nhớ khi gặp gói tin độc hại.
- `read_exact(n)`: cắt trước phần có sẵn trong `buf`, sau đó lặp `recv(min(65536, rem))` cho tới khi đủ chính xác `n` byte. Nếu `recv()` trả về `b""` trước khi `rem == 0`, lập tức ném `EOFError`.
- `stream_exact(n, on_chunk)`: ghi trực tiếp từng khối `64 KB` ra tệp thông qua callback `on_chunk`, giúp nhận tệp hàng trăm MB–GB mà chỉ tiêu tốn bộ nhớ RAM cố định vài chục KB.

### 4.3. Sơ đồ trình tự tương tác giữa các máy ngang hàng

![Hình 4.1: Sơ đồ trình tự tương tác UDP Broadcast, TCP Chat và TCP File giữa Quân và Minh](images/diagram_4_3_sequence.png)

*Hình 4.1: Sơ đồ trình tự tương tác UDP Broadcast (cổng 9999), bắt tay 3 bước TCP Chat (cổng tạm 53120 → 5000) và truyền tệp song song TCP File (cổng tạm 53121 → 5000) giữa Quân và Minh.*

---

## 5. GIAO DIỆN DÒNG LỆNH KHÔNG GIÁN ĐOẠN VÀ XỬ LÝ LỖI

### 5.1. Cơ chế nhập liệu không bị gián đoạn khi tin nhắn đến

Cửa sổ console truyền thống chỉ có một luồng chuẩn chung cho cả đầu vào và đầu ra. Nếu một luồng nền gọi `print()` trong khi người dùng đang gõ dở câu `> bạn có thể ki_`, dòng đang nhập sẽ bị cắt ngang và biến dạng.

Ứng dụng áp dụng **Phương án 4.3a** của đề bài: sử dụng `prompt_toolkit.PromptSession` kết hợp trình quản lý ngữ cảnh `prompt_toolkit.patch_stdout.patch_stdout()`:

- `patch_stdout()` chặn mọi thao tác ghi vào `sys.stdout` từ các luồng nền (`udp-listener`, `tcp-recv`, `file-sender`), tạm xóa dòng nhập hiện tại, chèn thông báo hoặc tin nhắn mới lên phía trên, rồi tự động vẽ lại dấu nhắc `> ` cùng chính xác chuỗi văn bản và vị trí con trỏ mà người dùng đang gõ.
- Hỗ trợ đầy đủ bộ gõ tiếng Việt UTF-8 (Unikey/IME trên Windows), phím mũi tên chỉnh sửa giữa dòng và lịch sử lệnh.
- Bổ sung thanh trạng thái cuối màn hình (`bottom_toolbar`) tự động làm mới mỗi `1 giây`, hiển thị trực quan: tên người dùng, trạng thái `[online/away]`, cổng TCP, đối tác hiện tại, số người trực tuyến và tổng số tin chưa đọc.
- Bổ sung cơ chế **fallback tự động** sang vòng lặp `input("> ")` khi đầu vào không phải thiết bị tương tác TTY (ví dụ khi chạy qua ống dẫn chuẩn `stdin`/pipe) hoặc trên một số terminal giả lập không hỗ trợ bộ đệm màn hình Windows Console.

### 5.2. Tổng hợp các cơ chế xử lý lỗi và an toàn (Mục 5.3)

| Tình huống lỗi / Bất thường | Cách chương trình phát hiện & xử lý |
|---|---|
| Máy ngang hàng ngắt kết nối hoặc bị crash khi đang chat | Luồng `TCP receiver` nhận EOF (`b""`) hoặc `OSError`, gỡ socket khỏi `SharedState`, xóa `partner` nếu đúng đối tác hiện tại, hiển thị `[*] Mất kết nối với <Tên>. Đã quay lại dấu nhắc chính.` |
| Kết nối tới người dùng đã ngoại tuyến (`/chat <tên>`) | Kiểm tra bảng `peers` trực tuyến trước khi kết nối; nếu vừa ngoại tuyến trong lúc gọi `connect()`, bắt `OSError` / `TimeoutError` và in thông báo lỗi rõ ràng, chương trình không crash. |
| Không tìm thấy tệp hoặc đường dẫn là thư mục (`/send`) | Kiểm tra `os.path.isfile()` ngay tại luồng chính trước khi tạo luồng `File sender`. |
| Quá trình truyền tệp bị gián đoạn giữa chừng hoặc `/quit` lúc đang nhận | Dữ liệu được ghi vào tệp tạm `.part`; khi xảy ra `EOFError`, `TimeoutError`, `OSError` hoặc người dùng `/quit`, khối `except` lập tức đóng file, **xóa tệp `.part`** (`os.remove`) và `stop()` chờ luồng `_file_receivers` dọn xong mới thoát. |
| Bên nhận không lưu được tệp (ví dụ `PermissionError` hoặc hết đĩa) | Bên nhận không gửi `FILE_ACK\|OK\|` và xóa `.part`; bên gửi kiểm tra nghiêm ngặt bằng `wait_file_ack()` nên báo thất bại rõ ràng thay vì báo hoàn tất giả. |
| Tấn công *Path Traversal* trong tên tệp (`../../evil.txt`) | Hàm `safe_filename()` tách tên cơ sở theo cả `/` và `\`, lọc toàn bộ ký tự cấm trên Windows (`<>:"/\|?*`), đảm bảo tệp luôn nằm trong `downloads/`. |
| Nhận nhiều tệp trùng tên (`slides.pdf`) | Khối `_file_lock` trong `_recv_file()` tự động đặt tên `slides (1).pdf`, `slides (2).pdf`... để không ghi đè mất dữ liệu cũ. |
| Gửi tệp rỗng `0 byte` | Xử lý riêng điều kiện `file_size == 0` để tránh chia cho `0` khi tính phần trăm tiến độ và vẫn tạo đúng tệp rỗng tại `downloads/`. |
| Gõ lệnh không hợp lệ (`/abc`, `/status xyz`) hoặc chọn số khi chưa `/list` / `/group` | Hiển thị thông báo lỗi kèm hướng dẫn cú pháp ngắn; chỉ cho phép chọn `/chat <số>` hoặc `/group <số>` đúng theo bản chụp đã hiển thị gần nhất. |
| Cổng TCP mặc định `5000` bị chiếm dụng | Dùng `SO_EXCLUSIVEADDRUSE` trên Windows để phát hiện chính xác cổng đang bận; khi không ép `--port`, tự động dò sang `5001..5099` và thông báo cổng thực tế. |

---

## 6. CÁC VẤN ĐỀ THỰC TẾ GẶP PHẢI VÀ GIẢI PHÁP KHẮC PHỤC

Trong quá trình cài đặt và kiểm thử thực tế trên hệ điều hành Windows 11 với Python 3.13, nhóm đã phát hiện và xử lý 8 vấn đề kỹ thuật đáng chú ý sau:

1. **Quảng bá UDP trên máy Windows có nhiều card mạng (Multi-homed NIC):**
   - *Hiện tượng:* Máy tính kiểm thử có đồng thời card Wi-Fi (`10.11.1.152`) và adapter ảo Mobile Hotspot (`192.168.137.1`). Khi gửi UDP broadcast tới `255.255.255.255` bằng socket chưa `bind()`, hệ điều hành Windows chỉ đẩy gói tin ra card `192.168.137.1`, khiến các máy khác cùng Wi-Fi không nhận được gói `HELLO`.
   - *Giải pháp:* Duyệt toàn bộ địa chỉ IPv4 nội bộ không phải loopback, tạo socket gửi riêng `bind((local_ip, 0))` để phát `255.255.255.255` ra từng giao diện mạng thực, đồng thời gửi thêm qua `127.255.255.255` cho kịch bản kiểm thử ngoại tuyến trên cùng máy. Phía nhận dùng `peer_key = "local:<port>"` để khử trùng lặp hoàn toàn.

2. **Lỗi `ConnectionResetError: [WinError 10054]` trên socket UDP Windows:**
   - *Hiện tượng:* Trên Windows, nếu cùng một socket UDP dùng cả `sendto()` và `recvfrom()`, một phản hồi ICMP *Port Unreachable* bất kỳ có thể làm lời gọi `recvfrom()` tiếp theo ném ngoại lệ `WinError 10054` làm chết luồng lắng nghe.
   - *Giải pháp:* Tách riêng hoàn toàn socket gửi quảng bá và socket nhận lắng nghe; đồng thời bắt và bỏ qua an toàn `ConnectionResetError` trong vòng lặp `_listener_loop`.

3. **Định danh người gửi khi nhiều phiên bản chạy trên cùng một máy tính:**
   - *Hiện tượng:* Khi Quân (`127.0.0.1:5000`) kết nối TCP đến Minh (`127.0.0.1:5001`), cổng nguồn TCP của Quân là một cổng ngẫu nhiên do hệ điều hành cấp (ví dụ `54321`), không phải `5000`. Nếu chỉ dựa vào địa chỉ IP `127.0.0.1`, Minh không thể phân biệt kết nối đến là của Quân hay của Huy (`127.0.0.1:5002`).
   - *Giải pháp:* Bổ sung khung `IDENT|<name>|<tcp_port>|` ngay đầu mỗi kết nối TCP, cho phép ánh xạ chính xác sang `peer_key` tương ứng trong bảng UDP; vẫn giữ cơ chế fallback theo IP khi kiểm thử với client thô `netcat`.

4. **Độ trễ phát hiện 3 giây và tình huống nhận tin TCP trước gói UDP `HELLO`:**
   - *Hiện tượng:* Khi Máy B khởi động sau Máy A 0,5 giây, Máy A đã nhận `HELLO` của Máy B và nhắn tin ngay cho B, nhưng Máy B phải chờ thêm 2,5 giây mới nhận chu kỳ `HELLO` tiếp theo của A; nếu B vội gõ `/chat A`, chương trình báo A chưa có trong bảng UDP.
   - *Giải pháp:* Hai cải tiến đồng thời: (i) khi `UdpService` phát hiện một peer mới (`old is None`), lập tức gọi `trigger()` đánh thức luồng broadcaster để phản hồi `HELLO` tức thì; (ii) `SharedState.resolve_peer()` cho phép chuyển sang các đối tác đã có kết nối TCP trò chuyện đang mở kể cả khi gói `HELLO` chưa tới.

5. **Không làm nghẽn trò chuyện khi đang truyền tệp kích thước lớn:**
   - *Hiện tượng:* Nếu truyền tệp hàng trăm MB trên cùng socket TCP với tin nhắn chat, toàn bộ khung `MSG` sẽ phải xếp hàng chờ sau luồng byte của tệp (head-of-line blocking).
   - *Giải pháp:* Mỗi lệnh `/send` khởi chạy một luồng `File sender` mở kết nối TCP riêng tới đối tác; phía nhận tạo một luồng `TCP receiver` riêng cho kết nối đó. Nhờ vậy hai người vẫn nhắn tin qua lại mượt mà trong lúc thanh tiến độ truyền tệp đang chạy.

6. **Trùng cổng TCP khi chạy nhiều phiên bản trên Windows với `SO_REUSEADDR`:**
   - *Hiện tượng:* Khác với Linux, trên Windows việc đặt `SO_REUSEADDR` cho socket TCP lắng nghe cho phép 2 tiến trình cùng `bind` cổng `5000` mà không ném lỗi `OSError`, khiến cơ chế tự chuyển cổng `5000 → 5001` không kích hoạt và 2 tiến trình tranh chấp kết nối của nhau.
   - *Giải pháp:* Bật cờ `socket.SO_EXCLUSIVEADDRUSE` khi chạy trên Windows (`os.name == "nt"`), tạo socket mới cho mỗi lần thử cổng trong vòng lặp `start()`, đảm bảo mỗi phiên bản luôn giữ độc quyền một cổng TCP riêng.

7. **Xác nhận lưu tệp tin cậy (`wait_file_ack`) và dọn `.part` khi `/quit` giữa chừng:**
   - *Hiện tượng:* Nếu bên gửi bỏ qua lỗi khi chờ `FILE_ACK` thì có thể báo *"Hoàn tất"* giả ngay cả khi bên nhận gặp lỗi ghi ổ đĩa; đồng thời nếu người nhận gõ `/quit` khi đang tải tệp dở, luồng daemon có thể bị hủy trước khi kịp xóa tệp `.part`.
   - *Giải pháp:* Cài đặt hàm `wait_file_ack()` đọc chính xác từng byte của `FILE_ACK|OK|` trong hạn 5 giây; ở phía nhận theo dõi các luồng ghi tệp trong `_file_receivers`, đóng socket và `join()` dọn sạch `.part` trong `TcpService.stop()` trước khi thoát.

8. **Bị chặn giao tiếp LAN do *AP Isolation* trên Wi-Fi công cộng và cấu hình Profile tường lửa Windows (`Public` / `Private`):**
   - *Hiện tượng:* Khi thử nghiệm 3 máy tính cùng kết nối vào một mạng Wi-Fi công cộng (cùng dải `192.168.60.x`), lệnh `/list` không phát hiện được nhau và kiểm tra `ping` giữa hai máy báo `Request timed out` do điểm truy cập bật chế độ *AP Isolation / Client Isolation* chặn lưu lượng ngang hàng giữa các máy khách. Khi chuyển sang phát **Mobile Hotspot** cục bộ (`192.168.137.x`), một máy thành viên vẫn không hiện trên mạng khi bật Windows Defender Firewall dù `ping` đã thông (`0% loss`), do các luật cho phép `python.exe` trong *Inbound Rules* chỉ kích hoạt ở hồ sơ `Public` mà bỏ trống hồ sơ `Private`.
   - *Giải pháp:* Sử dụng **Mobile Hotspot** phát từ một máy trong nhóm để tạo mạng LAN cục bộ không bị *AP Isolation* (độ trễ ~2 ms), đồng thời cấu hình lại *Windows Defender Firewall (`wf.msc`)* bật đủ cả hồ sơ `Private` và `Public` cho `python.exe` (kèm mở cổng UDP `9999` và TCP `5000`) và luôn khởi chạy lại ứng dụng sau khi đổi mạng để cập nhật đúng giao diện IPv4 gửi quảng bá.

---

## 7. PHÂN TÍCH GÓI TIN MẠNG BẰNG WIRESHARK

Thực nghiệm bắt gói tin trực tiếp bằng **Wireshark** trên giao diện mạng **Wi-Fi** giữa hai máy tính thật trong cùng mạng LAN: máy **Phong** (`172.16.2.221`, cổng TCP `5000`) và máy **Phước** (`172.16.3.28`, cổng TCP `5000`).

### 7.1. Ảnh chụp 1: Gói tin quảng bá hiện diện UDP Broadcast (Cổng 9999)

![Hình 7.1: Gói tin quảng bá hiện diện UDP Broadcast trên cổng 9999](images/wireshark_1_udp_broadcast.png)

*Hình 7.1: Bắt gói tin quảng bá hiện diện UDP Broadcast (`udp.port == 9999`) trên mạng Wi-Fi.*

**Giải thích ngắn gọn:**
- **Quảng bá toàn mạng LAN:** Khi lọc `udp.port == 9999`, máy Phong (`172.16.2.221`) gửi gói tin **UDP** tới địa chỉ quảng bá `255.255.255.255`, cổng `9999` để mọi máy trong cùng mạng đều nhận được mà không cần biết trước IP.
- **Chu kỳ 3 giây & nội dung `HELLO`:** Khoảng cách giữa các gói liên tiếp (cột *Delta*) đều khoảng **`3 giây`**, phần dữ liệu dài `23 bytes` chứa đúng chuỗi `HELLO|Phong|5000|online`.
- **Không cần bắt tay hay xác nhận:** Không có gói `ACK` trả về, đúng với bản chất nhẹ và không hướng kết nối của UDP.

---

### 7.2. Ảnh chụp 2: Quá trình bắt tay ba bước TCP (TCP Three-Way Handshake)

![Hình 7.2: Quá trình bắt tay ba bước TCP và truyền khung định danh IDENT](images/wireshark_2_tcp_handshake.png)

*Hình 7.2: Bắt quá trình bắt tay ba bước TCP (`tcp.port == 5000`) và gói truyền dữ liệu xác nhận ngay sau khi kết nối.*

**Giải thích kỹ thuật:**
- Khi người dùng **Phong** (`172.16.2.221`) gõ lệnh `/chat` kết nối tới máy **Phước** (`172.16.3.28`), hệ điều hành cấp cổng nguồn tạm (*ephemeral port*) `56034` kết nối tới cổng lắng nghe `5000` của Phước qua đủ **3 bước bắt tay (Three-Way Handshake)**:
  1. **Gói `12421` (`[SYN]`):** Máy Phong (`172.16.2.221:56034 → 172.16.3.28:5000`) gửi gói khởi tạo với cờ `Flags: 0x002 (SYN)`, số thứ tự tương đối `Seq=0, Len=0` cùng các tham số thương lượng `Win=65535, MSS=1460, WS=256, SACK_PERM`.
  2. **Gói `12422` (`[SYN, ACK]`):** Máy Phước (`172.16.3.28:5000 → 172.16.2.221:56034`) chấp nhận kết nối, phản hồi cờ `[SYN, ACK]` với `Seq=0` và `Ack=1` (xác nhận cờ `SYN` của Phong).
  3. **Gói `12423` (`[ACK]`):** Máy Phong (`172.16.2.221:56034 → 172.16.3.28:5000`) gửi cờ `[ACK]` với `Seq=1, Ack=1, Len=0`, hoàn tất bắt tay ba bước và chuyển kết nối sang trạng thái `ESTABLISHED`.
- **Truyền khung dữ liệu & cơ chế xác nhận theo byte của TCP:**
  - **Gói `12424` (`[PSH, ACK]`):** Ngay sau khi bắt tay thành công, máy Phong gửi gói dữ liệu ứng dụng đầu tiên với `Seq=1, Ack=1, Len=17` mang khung định danh `IDENT|Phong|5000|` (dài đúng **17 byte**). Cờ `PSH` (*Push*) chỉ thị cho hệ điều hành phía nhận chuyển ngay dữ liệu lên hàm `recv()` của ứng dụng mà không giữ chờ gom bộ đệm.
  - **Gói `12431` (`[ACK]`):** Máy Phước gửi gói xác nhận `Seq=1, Ack=18, Len=0`, chứng tỏ phía nhận đã nhận đủ và toàn vẹn 17 byte dữ liệu (`1 + 17 = 18`).

---

### 7.3. Ảnh chụp 3: Theo dõi luồng đóng khung dữ liệu ứng dụng (`Follow TCP Stream`)

![Hình 7.3: Luồng dữ liệu hai chiều Follow TCP Stream giữa Phong và Phước](images/wireshark_3_tcp_stream.png)

*Hình 7.3: Cửa sổ `Follow TCP Stream` hiển thị luồng byte hai chiều và cấu trúc đóng khung `IDENT` / `MSG`.*

**Giải thích ngắn gọn:**
- **Màu đỏ/cam (Phong → Phước):** Khung định danh `IDENT|Phong|5000|` nối liền ngay với khung tin nhắn `MSG|29|hello ban Phuoc, toi la phong` trên cùng một luồng byte liên tục.
- **Màu xanh dương (Phước → Phong):** Khung phản hồi `MSG|26|toi da nhan duoc tin nhan ` truyền ngược lại song công trên chính kết nối TCP đó (tổng toàn phiên `86 bytes`).
- Nhờ cơ chế đóng khung kèm độ dài byte tường minh (`29`, `26`), bộ đọc `StreamReader` (`code/tcp.py`) tách chuẩn xác từng thông điệp dù TCP không có ranh giới gói tin tự nhiên.

---

## 8. CÁC BƯỚC CHẠY CHƯƠNG TRÌNH, KẾT QUẢ THU ĐƯỢC VÀ ĐÁNH GIÁ

Thực nghiệm chạy chương trình trên **2–3 máy tính thật trong cùng mạng LAN/Wi-Fi** theo đúng kịch bản trong [HUONG_DAN_CHAY_THU_VA_CHUP_ANH.md](HUONG_DAN_CHAY_THU_VA_CHUP_ANH.md). Dưới đây trình bày 6 kịch bản chạy thử đại diện cho toàn bộ chức năng của đồ án (cú pháp lệnh, ảnh chụp màn hình thực tế, lưu ý và phân tích kết quả thu được).

### 8.1. Các bước chạy chương trình và kết quả thu được

#### 8.1.1. Khởi động, tự động phát hiện máy ngang hàng (UDP), `/list` và `/status`

- **Cú pháp lệnh:**
  ```text
  py code/lanchat.py --name <tên>
  /list
  /status <online|away>
  ```
- **Ảnh chụp màn hình kết quả:**

  ![Hình 8.1: Khởi động chương trình, tự động phát hiện UDP, lệnh /list và đổi trạng thái /status](images/demo_1_udp_list_status.png)

  *Hình 8.1: Khởi động `Phong`, tự động phát hiện 3 peer (`Phuoc`, `toan`, `Phong2`), kiểm tra `/list` và cập nhật trạng thái `/status away`.*

- **Lưu ý:** Không cần nhập IP thủ công; các máy nằm chung mạng LAN/Mobile Hotspot và mở quyền Python trên Windows Firewall (cả `Private` và `Public`).
- **Phân tích kết quả thu được:**
  - Ngay khi khởi chạy `py code/lanchat.py --name Phong`, chương trình mở cổng TCP `5000` và UDP `9999`, tự động phát hiện 2 máy trong mạng là `toan` (`192.168.137.171:5000`) và `Phuoc` (`192.168.137.114:5000`) mà không cần cấu hình IP.
  - **Chú thích (1):** Khi mở thêm phiên bản `Phong2` trên cùng máy, cơ chế `SO_EXCLUSIVEADDRUSE` phát hiện cổng `5000` đang bận nên tự chuyển sang cổng TCP `5001` và được phát hiện ngay qua UDP Broadcast (`[*] Phong2 (192.168.137.1:5001) đã trực tuyến [online].`).
  - **Chú thích (2):** Gõ `/list` hiển thị đủ 3 người dùng trực tuyến (`Phong2`, `Phuoc`, `toan`) kèm `IP:cổng` và trạng thái `online`; đặc biệt `Phong2` không bị trùng dòng dù máy có nhiều card mạng (`192.168.137.1` và `192.168.60.244`) nhờ cơ chế gom khóa `local:5001`.
  - **Chú thích (3) & (4):** Khi `Phong2` chạy lệnh `/status away`, chương trình nhận gói `HELLO` cập nhật tức thì (`[*] Phong2 đã đổi trạng thái: online -> away.`), và lệnh `/list` kế tiếp lập tức phản ánh trạng thái mới `away`.
  - **Chú thích (5):** Thanh trạng thái cuối màn hình (`bottom_toolbar`) tự động cập nhật theo thời gian thực hiển thị tên `Phong [online]`, cổng `TCP:5000`, `Đối tác: Chưa chọn` và tổng số `Online:3`.

---

#### 8.1.2. Trò chuyện TCP 1-1 (`/chat`) và nhập liệu không bị gián đoạn

- **Cú pháp lệnh:**
  ```text
  /chat <tên|số>
  <nội dung tin nhắn văn bản>
  ```
- **Ảnh chụp màn hình kết quả:**

  ![Hình 8.2: Trò chuyện TCP 1-1 và chứng minh nhập liệu không bị gián đoạn khi có tin nhắn đến](images/demo_2_chat_nonblocking.png)

  *Hình 8.2: Mở phiên trò chuyện TCP với `Phong2` và chứng minh cơ chế nhập liệu không bị gián đoạn khi nhận liên tiếp 2 tin nhắn tiếng Việt.*

- **Lưu ý:** Có thể gọi `/chat` bằng tên hiển thị hoặc bằng số thứ tự vừa hiện ở lần `/list` gần nhất; hỗ trợ đầy đủ tiếng Việt có dấu UTF-8.
- **Phân tích kết quả thu được:**
  - **Chú thích (1):** Gõ `/chat Phong2` thiết lập thành công kết nối TCP 1-1 tới `192.168.60.244:5001` (`[*] Đã kết nối với Phong2 (192.168.60.244:5001)`).
  - **Chú thích (2):** Khi `Phong2` gửi liên tiếp 2 tin nhắn tiếng Việt có dấu (`[Phong2] Chào Phong, tin nhắn 1 đến khi bạn đang gõ nè!` và `[Phong2] Tin nhắn 2: kiểm tra dòng đang gõ không bị vỡ!`), chương trình giải mã chính xác từng byte UTF-8 qua khung `MSG|<len>|<payload>` và chèn gọn lên phía trên.
  - **Chú thích (3):** Dòng đang gõ dở `> Đang gõ tin nhắn này và chưa ấn gửi` (chưa nhấn `Enter`) ở phía dưới vẫn **nguyên vẹn hoàn toàn**, không bị chèn ngang hay biến dạng nhờ `prompt_toolkit` kết hợp `patch_stdout()`.
  - **Chú thích (4):** Thanh trạng thái cuối màn hình tự động cập nhật sang `Đối tác: Phong2` để người dùng luôn biết mình đang trò chuyện với ai.

---

#### 8.1.3. Trò chuyện đa đối tác, thông báo tin chưa đọc và chuyển đối tác

- **Cú pháp lệnh:**
  ```text
  /list
  /chat <tên|số>
  ```
- **Ảnh chụp màn hình kết quả:**

  ![Hình 8.3: Trò chuyện đa đối tác, thông báo tin nhắn chưa đọc và chuyển đối tác bằng /chat](images/demo_3_multi_partner_unread.png)

  *Hình 8.3: Thông báo 2 tin chưa đọc từ `toan` trong lúc đang trò chuyện với `Phong2`, kiểm tra `/list` và chuyển sang `/chat toan`.*

- **Lưu ý:** Tin nhắn từ người không phải đối tác đang mở không bị mất đi mà được lưu vào hàng đợi `unread[peer_key]` trong `SharedState`.
- **Phân tích kết quả thu được:**
  - **Chú thích (1):** Trong khi `Phong` đang mở phiên trò chuyện với `Phong2`, đối tác thứ ba là `toan` (`192.168.137.171:5000`) gửi 2 tin nhắn liên tiếp; chương trình chỉ hiển thị 2 dòng thông báo gọn `[*] Tin nhắn mới từ toan (1 tin chưa đọc)` và `(2 tin chưa đọc)` mà không làm xáo trộn cuộc trò chuyện hiện tại.
  - **Chú thích (2):** Gõ `/list` hiển thị đồng thời cả nhãn `(đang trò chuyện)` bên cạnh `Phong2` và bộ đếm `(2 tin chưa đọc)` bên cạnh `toan`.
  - **Chú thích (3):** Gõ `/chat toan` chuyển sang đối tác mới và tự động hiển thị đầy đủ 2 tin nhắn chưa đọc đúng thứ tự gửi (`[*] Đã chuyển sang toan – 2 tin chưa đọc:`).
  - **Chú thích (4):** Gửi tin nhắn phản hồi `OK Toàn` (`[Phong] OK Toàn`) thành công ngay trên kết nối TCP hai chiều đã mở sẵn với `toan`.
  - **Chú thích (5):** Thanh trạng thái cuối màn hình tự động cập nhật sang `Đối tác: toan` và xóa trạng thái chưa đọc.

---

#### 8.1.4. Trò chuyện nhóm ngang hàng P2P (`/group` và `/leave`)

- **Cú pháp lệnh:**
  ```text
  /group                  # Xem danh sách nhóm và thành viên trực tuyến
  /group <tên_nhóm|số>    # Tạo mới, tham gia hoặc chuyển sang nhóm chat
  /leave                  # Rời khỏi nhóm đang mở
  ```
- **Ảnh chụp màn hình kết quả:**

  ![Hình 8.4: Tạo nhóm, đồng bộ thành viên P2P, nhắn tin nhóm và rời nhóm bằng /leave](images/demo_4_group_chat.png)

  *Hình 8.4: Đóng phiên chat 1-1, tạo nhóm P2P `#nhom_doan`, đồng bộ thành viên `Phong2` & `toan`, trao đổi tin nhắn nhóm và rời nhóm bằng `/leave`.*

- **Lưu ý:** Hoạt động hoàn toàn ngang hàng (P2P) không cần máy chủ trung gian; tên nhóm được tự động chuẩn hóa (chữ thường, không khoảng trắng) và đồng bộ qua trường thứ 5 của gói UDP `HELLO`.
- **Phân tích kết quả thu được:**
  - **Chú thích (1):** Lệnh `/leave` khi đang mở chat 1-1 gửi khung `BYE|` và đóng gọn cuộc trò chuyện với `toan` (`[*] Đã đóng cuộc trò chuyện với toan.`).
  - **Chú thích (2):** Gõ `/group nhom_doan` tạo mới và tham gia ngay nhóm `#nhom_doan` (`[*] Đã vào nhóm #nhom_doan (1 TV: Phong (bạn))`), đồng thời phát ngay gói UDP `HELLO` chứa tên nhóm cho các máy trong LAN.
  - **Chú thích (3):** Khi `Phong2` và `toan` lần lượt tham gia `#nhom_doan`, chương trình tự động thông báo thành viên mới và nhận đầy đủ các khung tin nhắn nhóm TCP `GMSG` kèm tiền tố phân biệt (`[#nhom_doan | Phong2] hello`, `[#nhom_doan | toan] hello tớ mới vào!`).
  - **Chú thích (4):** Khi `toan` rời nhóm, hệ thống lập tức thông báo `[*] toan đã rời khỏi nhóm #nhom_doan.`; sau đó `Phong` gõ `/leave` để rời nhóm và thanh trạng thái dưới đáy tự động trả về `Đối tác: Chưa chọn`.

---

#### 8.1.5. Truyền tệp song song không chặn chat (`/send`) và kiểm tra thư mục `downloads/`

- **Cú pháp lệnh:**
  ```text
  /send <đường_dẫn_tệp>
  ```
- **Ảnh chụp màn hình kết quả:**

  ![Hình 8.5: Truyền tệp song song 2.0 GB có thanh tiến độ không chặn chat và lưu đúng vào thư mục downloads/](images/demo_5_file_transfer.png)

  *Hình 8.5: Nhận tệp lớn `Test_2GB.bin` (`2.0 GB`) từ `Toannedeptrai` song song với trò chuyện TCP và kiểm chứng tệp lưu toàn vẹn trong thư mục `D:\Python\downloads\`.*

- **Lưu ý:** Nếu đường dẫn có khoảng trắng, nhập nguyên đường dẫn sau `/send ` (hoặc đặt trong dấu ngoặc kép); tệp trùng tên tại máy nhận sẽ tự động thêm hậu tố `(1)`, `(2)` để không ghi đè tệp cũ.
- **Phân tích kết quả thu được:**
  - **Chú thích (1):** Khi máy `Toannedeptrai` (`192.168.137.171:5000`) chạy `/send Test_2GB.bin`, máy `Phong` tiếp nhận kết nối TCP truyền tệp riêng biệt (`[*] Đang nhận 'Test_2GB.bin' từ Toannedeptrai (2.0 GB) ...`) và ghi luồng dữ liệu theo từng khối `64 KB` nên không gây tràn RAM kể cả với tệp `2.0 GB`.
  - **Chú thích (2):** Ngay trong lúc quá trình truyền tệp đang chạy (xen giữa mốc `25%` và `50%`), hai máy vẫn gửi và nhận tin nhắn trò chuyện bình thường (`[Phong] có chứ tôi vẫn nhận được tin nhắn và gửi tin nhắn`, `[Toannedeptrai] oke cậu<3`), chứng minh kết nối truyền tệp hoàn toàn độc lập, không chặn luồng chat (*no head-of-line blocking*).
  - **Chú thích (3):** Thanh tiến độ phần trăm cập nhật đều qua các mốc `25%`, `50%`, `75%` cho đến `100% Hoàn tất -> downloads\Test_2GB.bin`, sau đó đổi tên tệp tạm `.part` thành tệp đích và gửi xác nhận `FILE_ACK|OK|`.
  - **Chú thích (4):** Cửa sổ File Explorer bên trái mở thư mục `D:\Python\downloads` xác nhận tệp `Test_2GB.bin` (`Tệp BIN`) đã được lưu đúng vị trí với dung lượng toàn vẹn chính xác **`2,00 GB`**.

---

#### 8.1.6. Xử lý lỗi đầu vào, mất kết nối đột ngột / Timeout 10s và thoát sạch (`/quit`)

- **Cú pháp lệnh:**
  ```text
  /abc                    # Kiểm chứng nhập lệnh sai
  /status busy            # Kiểm chứng tham số sai
  /send khong_ton_tai.pdf # Kiểm chứng tệp không tồn tại
  /quit                   # Thoát chương trình gọn gàng
  ```
- **Ảnh chụp màn hình kết quả:**

  ![Hình 8.6: Xử lý lệnh sai, tệp không tồn tại, mất kết nối đột ngột / UDP timeout 10s và thoát /quit](images/demo_6_error_handling_quit.png)

  *Hình 8.6: Kiểm chứng xử lý lỗi lệnh sai (`/abc`, `/status busy`), tệp không tồn tại (`/send khong_ton_tai.pdf`), tắt ngang đối tác `Phong2` (`WinError 10054` + UDP timeout 10 giây) và thoát sạch bằng `/quit`.*

- **Lưu ý:** Khi tắt ngang cửa sổ của đối tác (mô phỏng crash hoặc rớt mạng), kết nối TCP ngắt ngay lập tức còn danh sách UDP sẽ tự xóa sau `10 giây` không nhận thêm gói `HELLO`.
- **Phân tích kết quả thu được:**
  - **Chú thích (1):** Nhập lệnh không hợp lệ `/abc` và tham số trạng thái sai `/status busy` đều được bắt lỗi và in hướng dẫn cú pháp ngắn (`[!] Lệnh không hợp lệ: '/abc'. Gõ /help để xem danh sách lệnh.`, `[!] Cú pháp: /status <online|away>`), chương trình không bị dừng bất thường.
  - **Chú thích (2):** Gõ `/send khong_ton_tai.pdf` bị chặn ngay tại luồng chính trước khi tạo kết nối truyền tệp (`[!] Không tìm thấy tệp hợp lệ: khong_ton_tai.pdf`).
  - **Chú thích (3):** Khi đóng đột ngột cửa sổ của `Phong2` (`192.168.60.244:5001`), luồng `TCP receiver` lập tức bắt ngoại lệ `[WinError 10054] An existing connection was forcibly closed by the remote host`, báo `[*] Mất kết nối với Phong2. Đã quay lại dấu nhắc chính.`; sau đúng `10 giây` không nhận gói UDP `HELLO`, luồng `UDP listener` tự động báo `[*] Phong2 (192.168.60.244:5001) đã ngoại tuyến.` và xóa khỏi bảng trực tuyến.
  - **Chú thích (4):** Gõ `/quit` thực hiện thoát sạch (`[*] Đang thoát chương trình...`), gửi `GOODBYE` + `BYE|`, đóng toàn bộ socket/luồng nền và trả về dấu nhắc hệ thống `D:\Python>`.

---

### 8.2. Đánh giá mức độ hoàn thành từng chức năng

| STT | Tên chức năng | Mức độ hoàn thành (%) |
|---|---|---|
| 1 | Tự động phát hiện máy ngang hàng trong mạng LAN bằng UDP Broadcast (chu kỳ 3 giây) | 100% |
| 2 | Hiển thị danh sách người dùng trực tuyến (`/list`) và cập nhật trạng thái `online` / `away` (`/status`) | 100% |
| 3 | Tự động phát hiện ngoại tuyến sau 10 giây timeout và thoát chủ động bằng gói `GOODBYE` | 100% |
| 4 | Trò chuyện văn bản TCP thời gian thực hai chiều, hỗ trợ tiếng Việt UTF-8 (`/chat`) | 100% |
| 5 | Hỗ trợ nhiều đối tác, lưu tin nhắn chưa đọc và thông báo khi có tin mới từ người khác | 100% |
| 6 | Đóng khung thông điệp TCP (`IDENT`, `MSG`, `GMSG`, `FILE`, `FILE_ACK`, `BYE`) và xử lý phân mảnh `partial recv` | 100% |
| 7 | Truyền tệp nhị phân/văn bản song song trên kết nối TCP riêng không chặn chat (`/send`) | 100% |
| 8 | Hiển thị thanh tiến độ phần trăm, lưu vào `downloads/`, chống trùng tên & chống *path traversal* | 100% |
| 9 | Giao diện console nhập liệu không bị gián đoạn khi tin nhắn đến (`prompt_toolkit` + `patch_stdout()`) | 100% |
| 10 | Xử lý lỗi đầy đủ (ngắt kết nối đột ngột, xóa tệp `.part` khi gián đoạn/`/quit`, tệp thiếu, lệnh sai) | 100% |
| 11 | Mở rộng: Trò chuyện nhóm ngang hàng P2P không cần máy chủ trung gian (`/group`, `/leave`, `/send` nhóm) | 100% |
| 12 | Bắt và phân tích gói tin thực tế trên Wireshark (UDP Broadcast, TCP 3-Way Handshake, Follow TCP Stream) | 100% |

---

## 9. KẾT LUẬN VÀ HƯỚNG PHÁT TRIỂN

### 9.1. Kết luận

Đồ án đã hoàn thành toàn bộ yêu cầu chức năng và yêu cầu kỹ thuật của một ứng dụng trò chuyện và chia sẻ tệp P2P trong mạng LAN bằng Socket API gốc của Python. Thông qua quá trình thiết kế và kiểm thử thực tế, nhóm đã làm chủ sự khác biệt giữa TCP và UDP, kỹ thuật đóng khung trên luồng byte, mô hình đa luồng có đồng bộ khóa và xử lý các đặc thù mạng trên Windows.

### 9.2. Hướng phát triển trong tương lai

- **Bảo mật dữ liệu:** Tích hợp TLS (`ssl` module của Python) hoặc trao đổi khóa Diffie-Hellman + AES-GCM để mã hóa đầu cuối tin nhắn và tệp trên mạng LAN công cộng.
- **Gửi nhiều tệp / thư mục cùng lúc:** Tự động nén thư mục thành `.zip` khi truyền và hỗ trợ xác nhận trước khi nhận tệp dung lượng lớn.
- **Giao diện đồ họa (GUI):** Tái sử dụng nguyên vẹn tầng mạng `udp.py` và `tcp.py` để gắn thêm giao diện Tkinter/PyQt mà không cần sửa phần socket.
