# TÀI LIỆU HỌC & ÔN VẤN ĐÁP — THÀNH VIÊN 1: MẢNG UDP
*(Phát hiện máy ngang hàng, Trạng thái trực tuyến, Timeout 10s & Đồng bộ nhóm P2P)*

---

## 1. Phạm vi đảm nhiệm trong đồ án & Thang điểm liên quan

Bạn phụ trách toàn bộ tầng **UDP** và phần **quản lý danh sách người dùng trực tuyến**:
- **Tiêu chí chính:** *Phát hiện máy ngang hàng bằng UDP, danh sách trực tuyến, trạng thái* (**15% tổng điểm**).
- **Phần phối hợp:**
  - Đồng bộ danh sách nhóm chat & thành viên trực tuyến không cần server trung gian.
  - Đảm bảo an toàn đa luồng cho bảng `_peers` trong `AppState` (**một phần tiêu chí Xử lý lỗi & ổn định – 10%**).
  - Chụp và giải thích **Ảnh Wireshark #1: UDP Broadcast cổng `9999`** (**một phần Báo cáo – 10%**).

---

## 2. Bản đồ tệp & số dòng code cần nắm chắc
*(Đọc trực tiếp trong thư mục `D:\Python\bản có comment\`)*

| Tệp nguồn | Vị trí cần đọc kỹ | Nội dung chính |
|---|---|---|
| `lanchat_pkg/config.py` | Toàn bộ tệp | `DEFAULT_UDP_PORT = 9999`, `PRESENCE_BROADCAST_INTERVAL = 3.0`, `PEER_TIMEOUT_SECONDS = 10.0`, `PEER_CLEANUP_INTERVAL = 1.0`. |
| `lanchat_pkg/protocol.py` | `L72–L102` và `L159–L249` | `UdpPresencePacket`, `sanitize_header_field`, `sanitize_group_name`, `encode_hello`, `encode_goodbye`, `decode_udp_packet`. |
| `lanchat_pkg/discovery.py` | **Toàn bộ tệp (`L52–L288`)** | Lớp `UdpDiscoveryService`: `_create_broadcast_sockets` (`L82`), `start` (`L125`), `trigger_broadcast` (`L162`), `stop` (`L166`), `_broadcaster_loop` (`L206`), `_listener_loop` (`L221`), `_handle_packet` (`L252`). |
| `lanchat_pkg/state.py` | `L46–L286` | `PeerInfo`, `get_local_ip_addresses` (`L68`), `get_primary_lan_ip` (`L101`), `is_self` (`L162`), `make_peer_key` (`L170`), `upsert_peer` (`L197`), `remove_peer` (`L253`), `prune_expired_peers` (`L261`). |
| `tests/test_discovery.py` | Toàn bộ tệp (ở thư mục gốc) | Cách tự động kiểm thử phát hiện 2 máy, đổi trạng thái, timeout và khử trùng lặp đa card mạng. |

---

## 2.5. Giải thích các thuật ngữ khó bằng ví dụ đời thường (Đọc 1 lần là hiểu ngay!)

| Thuật ngữ trong code / đề bài | Hiểu nôm na ngoài đời thực |
|---|---|
| **UDP Broadcast (`255.255.255.255`)** | Giống **loa phường**: cứ hét 1 câu cho cả xóm (cả mạng Wi-Fi) cùng nghe, không cần biết trước nhà ai ở địa chỉ nào. |
| **Gói tin `HELLO` mỗi 3 giây** | Giống **điểm danh định kỳ**: cứ 3 giây bạn lại hô to *"Tôi là Quân, cổng 5000, đang online!"* để cả xóm biết bạn vẫn đang ngồi đó. |
| **Timeout 10 giây** | Nếu **quá 10 giây không thấy bạn lên tiếng** nữa (tắt máy đột ngột / rớt mạng) thì cả xóm tự gạch tên bạn khỏi danh sách. |
| **Gói tin `GOODBYE`** | Giống **chào tạm biệt trước khi về** (khi gõ `/quit`) để cả xóm gạch tên ngay lập tức, khỏi phải chờ đủ 10 giây. |
| **`SO_BROADCAST`** | **Giấy phép bật loa phường**: mặc định Windows cấm phát loa lung tung, bật dòng này lên mới được gửi tới `255.255.255.255`. |
| **`SO_REUSEADDR`** | **Cho nhiều người đứng chung một cửa sổ cổng 9999**: nhờ có nó mới mở được 2–3 cửa sổ app trên cùng 1 máy để test mà không bị báo lỗi trùng cổng. |
| **`_wake_event.wait(3.0)`** | Giống **ngủ trưa đặt báo thức 3 giây, nhưng có người gọi thì dậy ngay** (khi đổi `/status` hay vào `/group`), khác với `time.sleep(3)` là ngủ say ai gọi cũng không thèm dậy. |
| **`RLock` (khóa luồng)** | Giống **cuốn sổ điểm danh chỉ 1 người cầm bút ghi mỗi lúc**: luồng UDP đang ghi tên người mới thì luồng chính chờ 1 tích tắc rồi mới đọc `/list`, tránh ghi đè làm hỏng sổ. |
| **`127.255.255.255`** | Loa phường **chỉ phát nội bộ trong chính máy tính của bạn** — giúp test 2 cửa sổ trên 1 laptop ngay cả khi tắt Wi-Fi. |

---

## 3. Hiểu bản chất kiến trúc UDP trong 3 phút

```mermaid
flowchart LR
    B["Luồng udp-broadcaster<br/>(mỗi 3s hoặc khi _wake_event)"] -->|"HELLO|Quan|5000|online[|nhom1]"| S["Các socket gửi<br/>(từng IPv4 LAN -> 255.255.255.255<br/>+ loopback -> 127.255.255.255)"]
    S --> LAN["Mạng LAN / Wi-Fi<br/>Cổng UDP 9999"]
    LAN --> R["Socket nhận (_recv_sock)<br/>bind('', 9999) + SO_REUSEADDR"]
    R --> L["Luồng udp-listener<br/>recvfrom(4096) + quét timeout mỗi 1s"]
    L -->|"Lọc is_self(), giải mã"| State["AppState._peers (RLock)<br/>peer_key = local:port hoặc ip:port"]
    L -->|"joined / status_changed / expired"| UI["output() -> Console"]
```

### Luồng chạy từng bước:
1. Khi ứng dụng khởi động, `UdpDiscoveryService.start()` mở **các socket gửi broadcast** (`_send_socks`) và **1 socket nhận** (`_recv_sock`) gắn cố định vào cổng UDP `9999`, sau đó chạy 2 luồng nền song song: `udp-broadcaster` và `udp-listener`.
2. **Luồng `udp-broadcaster`** cứ **3 giây** gửi 1 datagram `HELLO|<tên>|<cổng_tcp>|<trạng_thái>[|<nhóm1,nhóm2>]`. Khi người dùng đổi `/status`, vào/rời `/group`, hoặc khi phát hiện máy mới vừa vào mạng, hàm `trigger_broadcast()` bật cờ `_wake_event` đánh thức luồng gửi ngay lập tức mà không chờ hết 3 giây.
3. **Luồng `udp-listener`** gọi `recvfrom(4096)` (timeout `0.5s`):
   - Lấy địa chỉ IP nguồn thực tế từ `addr[0]` (không tin vào IP tự khai).
   - Bỏ qua gói rác (`decode_udp_packet()` trả `None`) và bỏ qua gói của chính mình (`state.is_self()`).
   - Nếu là `HELLO`: gọi `state.upsert_peer()` để thêm mới hoặc gia hạn `last_seen = time.monotonic()`. Nếu phát hiện máy mới (`event == "joined"`), lập tức gọi `trigger_broadcast()` để máy mới thấy lại mình trong `<0.1s`!
   - Nếu là `GOODBYE`: gọi `state.remove_peer()` xóa ngay khỏi danh sách mà không cần chờ 10s.
   - Cứ mỗi `1 giây`, gọi `state.prune_expired_peers(10.0)` để xóa các máy đã tắt ngang/mất mạng quá 10 giây.

---

## 4. 7 kỹ thuật cốt lõi bạn BẮT BUỘC phải hiểu rõ

1. **Định dạng gói UDP tương thích ngược (`protocol.py:L159-L249`):**
   - Chưa vào nhóm nào: `HELLO|Quan|5000|online` (đúng 4 trường mẫu của đề).
   - Đã vào nhóm: `HELLO|Quan|5000|online|nhom1,nhom2` (trường thứ 5 tùy chọn).
   - Khi thoát `/quit`: `GOODBYE|Quan|5000`.
   - Mọi tên người dùng đều qua `sanitize_header_field()` thay ký tự `|` thành `_` để không phá vỡ cấu trúc tách cột.

2. **3 cờ Socket quan trọng nhất của UDP (`discovery.py:L82-L145`):**
   - `socket.AF_INET, socket.SOCK_DGRAM`: IPv4 + UDP (Datagram).
   - `SO_BROADCAST = 1`: Bắt buộc bật mới được gửi tới `255.255.255.255` và `127.255.255.255`.
   - `SO_REUSEADDR = 1` (và `SO_REUSEPORT` nếu chạy Linux/macOS): Cho phép **nhiều phiên bản trên cùng 1 máy** cùng `bind(("", 9999))` và cùng nhận được gói quảng bá.

3. **Tại sao phải tạo nhiều socket gửi theo từng card mạng Windows (`discovery.py:L82-L123`)?**
   - Trên laptop Windows thường có nhiều card mạng (Wi-Fi thật, Mobile Hotspot `192.168.137.1`, WSL, VirtualBox).
   - Nếu chỉ dùng 1 socket không `bind()` gửi tới `255.255.255.255`, Windows có thể đẩy gói ra nhầm card ảo -> máy kia trên Wi-Fi không nhận được!
   - Giải pháp: duyệt mọi IPv4 cục bộ (trừ `127.x`), mỗi card tạo 1 socket `bind((local_ip, 0))` gửi `255.255.255.255`, **cộng thêm** 1 socket gửi tới `127.255.255.255` để kiểm thử 1 máy kể cả khi tắt Wi-Fi.

4. **Tách riêng socket gửi và socket nhận + bắt `WinError 10054` (`discovery.py:L231-L236`):**
   - Trên Windows, nếu dùng chung 1 socket UDP vừa gửi vừa nhận, gói ICMP *Port Unreachable* sẽ làm lần `recvfrom()` tiếp theo ném `ConnectionResetError (WinError 10054)`. Tách socket và bắt `ConnectionResetError` giúp luồng listener chạy bền bỉ 100%.

5. **Cách tránh tự thấy chính mình & tránh trùng người dùng (`state.py:L158-L177`):**
   - Hai phiên bản trên cùng 1 máy luôn **khác cổng TCP** (`5000` vs `5001`). Do đó `is_self(ip, tcp_port)` chỉ trả `True` khi vừa là IP cục bộ VỪA trùng `self.my_tcp_port`.
   - Khi chạy 2 bản trên cùng 1 máy, gói từ bản kia có thể tới qua cả IP Wi-Fi lẫn `127.0.0.1`. Hàm `make_peer_key()` gom cả hai về cùng một khóa `"local:<tcp_port>"` -> không bao giờ bị trùng dòng trong `/list`!

6. **Dùng `time.monotonic()` thay `time.time()` cho timeout 10 giây (`state.py:L197-L273`):**
   - `time.monotonic()` là đồng hồ đơn điệu luôn tăng đều, không bao giờ bị sai lệch nếu Windows tự cập nhật giờ hệ thống.

7. **Dùng `threading.Event.wait(3.0)` thay `time.sleep(3.0)` (`discovery.py:L217`):**
   - `time.sleep(3.0)` không thể bị ngắt giữa chừng -> đổi `/status` phải đợi 3 giây, bấm `/quit` bị đơ 3 giây.
   - `self._wake_event.wait(timeout=3.0)` dậy ngay lập tức khi có lệnh `/status`, `/group`, `/quit` hoặc khi thấy máy mới!

---

## 4.5. Đọc code thật kèm `# comment` siêu dễ hiểu từng dòng

### Đoạn A: Mở cổng UDP 9999 để nghe loa phường (`discovery.py:L125-L160`)
```python
# Tạo "cái tai nghe" dùng giao thức UDP (SOCK_DGRAM = gửi/nhận từng gói rời rạc)
recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

# Cho phép nhiều cửa sổ trên CÙNG 1 máy cùng dùng chung cổng 9999 để dễ test
recv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

# Cho phép tai nghe này nhận được các gói phát quảng bá (Broadcast)
recv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

# Gắn tai nghe vào cổng 9999 trên TẤT CẢ card mạng của máy ("" nghĩa là mọi card mạng)
recv_sock.bind(("", self.udp_port))

# Đặt hẹn giờ 0.5 giây: nếu 0.5 giây không ai nói gì thì tạm ngẩng đầu lên kiểm tra
# xem người dùng có bấm /quit chưa, và kiểm tra xem có ai quá 10 giây im lặng không
recv_sock.settimeout(0.5)
```

### Đoạn B: Luồng phát loa mỗi 3 giây (`discovery.py:L206-L219`)
```python
# Chạy mãi mãi chừng nào người dùng chưa gõ /quit
while not self._stop_event.is_set():
    # Gói câu điểm danh thành chuỗi byte, ví dụ: b"HELLO|Quan|5000|online"
    payload = encode_hello(
        self.state.my_name,
        self.state.my_tcp_port,
        self.state.my_status,
        groups=self.state.get_my_groups(),
    )
    # Phát câu điểm danh đó ra tất cả các card mạng (Wi-Fi + nội bộ máy)
    self._send_datagram(payload)

    # Nghỉ 3 giây rồi phát tiếp; NHƯNG nếu ai đó bấm /status hoặc có bạn mới vào
    # thì cờ `_wake_event` bật lên -> dậy phát ngay lập tức, không cần đợi đủ 3 giây!
    self._wake_event.wait(timeout=self.broadcast_interval)
    self._wake_event.clear()  # Tắt cờ báo thức để chuẩn bị cho vòng nghỉ tiếp theo
```

### Đoạn C: Luồng lắng nghe & gạch tên người im lặng quá 10 giây (`discovery.py:L221-L280`)
```python
while not self._stop_event.is_set():
    try:
        # Ngồi nghe xem có ai phát gói UDP tới cổng 9999 không
        # - data: nội dung gói tin (vd b"HELLO|Minh|5001|online")
        # - addr: (IP thật của máy gửi, cổng nguồn) -> lấy luôn addr[0] làm IP chuẩn!
        data, addr = sock.recvfrom(4096)
    except socket.timeout:
        pass  # Quá 0.5s chưa có gói mới -> bình thường, đi xuống dưới kiểm tra timeout 10s
    except ConnectionResetError:
        continue  # Lỗi vặt riêng của Windows UDP -> bỏ qua để luồng không bị chết
    else:
        # Đọc nội dung gói tin -> nếu là của chính mình thì bỏ qua, nếu của bạn khác thì lưu vào sổ
        self._handle_packet(data, addr[0])

    # Cứ mỗi 1 giây, mở sổ kiểm tra xem ai quá 10 giây chưa điểm danh lại thì xóa tên
    now = time.monotonic()
    if now - last_cleanup >= PEER_CLEANUP_INTERVAL:
        last_cleanup = now
        expired = self.state.prune_expired_peers(self.peer_timeout, now=now)
        for peer in expired:
            self.output(f"[*] {peer.name} ({peer.ip}:{peer.tcp_port}) đã ngoại tuyến.")
```

---

## 5. Bộ 10 câu hỏi vấn đáp chuyên sâu (Mảng UDP) & Đáp án mẫu

1. **Tại sao phát hiện máy ngang hàng phải dùng UDP mà không dùng TCP?**
   > *Trả lời:* TCP là kết nối 1-tới-1 (unicast), bắt buộc biết trước IP mới gọi `connect()` được. Khi mới mở ứng dụng ta chưa biết ai đang trực tuyến trong LAN, nên phải dùng UDP vì UDP hỗ trợ quảng bá `Broadcast` (1-tới-tất-cả) và có header nhẹ (8 byte), mất 1 gói không sao vì 3 giây sau phát lại.

2. **Tại sao chu kỳ gửi là 3 giây còn thời gian xóa (timeout) là 10 giây?**
   > *Trả lời:* Vì UDP không đảm bảo tin cậy nên có thể rớt ngẫu nhiên 1–2 gói trên Wi-Fi. Đặt timeout `10s > 3 × 3s` giúp chịu được mất tối đa 2–3 gói liên tiếp mà không báo nhầm ngoại tuyến, nhưng vẫn đủ nhanh để loại bỏ máy bị sập nguồn/tắt ngang.

3. **Nếu người dùng thoát bình thường bằng `/quit`, máy khác có phải đợi 10 giây mới biết không?**
   > *Trả lời:* Không. Trong `UdpDiscoveryService.stop()` (`discovery.py:L166`), trước khi đóng socket ta gửi ngay gói `GOODBYE|<tên>|<cổng_tcp>` để máy khác xóa tức thì. Timeout 10 giây chỉ dùng cho trường hợp mất mạng hoặc crash đột ngột.

4. **Làm sao chương trình biết được địa chỉ IP của máy ngang hàng mà không cần ghi IP vào gói `HELLO`?**
   > *Trả lời:* Lời gọi `data, addr = sock.recvfrom(4096)` (`discovery.py:L231`) trả về `addr = (src_ip, src_udp_port)` do tầng IP của hệ điều hành cung cấp. Ta dùng trực tiếp `addr[0]` làm IP thật của peer (chính xác hơn và tránh giả mạo hoặc gửi nhầm IP card ảo).

5. **Hàm `get_local_ip_addresses()` (`state.py:L68`) gọi `probe.connect(("8.8.8.8", 80))` có cần Internet không?**
   > *Trả lời:* Không gửi bất kỳ gói tin nào ra mạng vì đó là socket **UDP**. Gọi `connect()` trên UDP chỉ tra bảng định tuyến nội bộ của hệ điều hành để tìm ra IP của card mạng mặc định (Wi-Fi/Ethernet); nếu máy hoàn toàn ngoại tuyến thì bắt `OSError` và fallback về `127.0.0.1`.

6. **Nếu quên bật `SO_REUSEADDR` ở socket UDP nhận thì điều gì xảy ra?**
   > *Trả lời:* Phiên bản thứ nhất bind cổng `9999` thành công, nhưng khi mở phiên bản thứ hai trên cùng một máy tính để kiểm thử, lệnh `bind(("", 9999))` sẽ báo lỗi `OSError: Address already in use` ngay lập tức.

7. **Tại sao khi máy A đang bật sẵn, máy B mới bật lên lại thấy máy A gần như ngay lập tức thay vì đợi 3 giây?**
   > *Trả lời:* Trong `_handle_packet()` (`discovery.py:L268`), khi máy A nhận gói `HELLO` lần đầu của B (`event == "joined"`), A lập tức gọi `self.trigger_broadcast()` để phản hồi `HELLO` ngay cho B.

8. **Nếu mạng LAN có một ứng dụng khác gửi dữ liệu rác vào cổng UDP 9999, chương trình có bị crash không?**
   > *Trả lời:* Không. Hàm `decode_udp_packet()` (`protocol.py:L192`) kiểm tra chặt UTF-8, định dạng `HELLO`/`GOODBYE`, phạm vi cổng `1..65535` và trạng thái `online`/`away`; mọi gói sai đều trả về `None` và bị bỏ qua an toàn.

9. **Làm sao tránh xung đột (Race Condition) khi luồng `udp-listener` đang thêm/xóa peer trong lúc luồng chính đang chạy `/list`?**
   > *Trả lời:* Mọi thao tác đọc/ghi trên `self._peers` trong `AppState` đều nằm trong `with self._lock:` (`threading.RLock`), và các hàm đọc luôn trả về bản sao (`PeerInfo(**p.__dict__)`) chứ không trả tham chiếu trực tiếp.

10. **Trên Wireshark, làm sao bạn chứng minh được phần UDP Broadcast hoạt động đúng?**
    > *Trả lời:* Lọc `udp.port == 9999`, chỉ ra 3 chi tiết: (1) Địa chỉ đích `255.255.255.255` (hoặc `127.255.255.255`), (2) Khoảng cách thời gian cột `Time` giữa 2 gói cùng nguồn là ~`3.0s`, (3) Payload ASCII rõ ràng là `HELLO|<tên>|<cổng>|<trạng_thái>`, không có gói ACK phản hồi.

---

## 6. Bài tập thực hành tự kiểm tra (15 phút trước khi demo)

1. **Chạy riêng bài test UDP:**
   ```powershell
   py -m unittest tests/test_discovery.py -v
   ```
   Đọc `tests/test_discovery.py` để thấy cách test tự động kiểm tra: phát hiện nhau, đổi `online -> away`, mô phỏng crash để kiểm tra timeout và kiểm tra đa card mạng không trùng lặp.
2. **Thử nghiệm timeout 10 giây thực tế:**
   - Mở 2 cửa sổ: `py lanchat.py --name Quan --port 5000` và `py lanchat.py --name Minh --port 5001`.
   - Gõ `/status away` ở Minh -> quan sát thông báo nhảy ngay ở Quân.
   - Bấm nút **X** đóng ngang cửa sổ Minh (không gõ `/quit`) -> đếm đúng ~10 giây xem Quân tự hiện `[*] Minh ... đã ngoại tuyến.` và `/list` trống.
3. **Bắt thử 1 ảnh Wireshark `udp.port == 9999`** theo hướng dẫn ở `docs/HUONG_DAN_WIRESHARK.md`.
