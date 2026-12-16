# TÀI LIỆU HỌC & ÔN VẤN ĐÁP — THÀNH VIÊN 1: MẢNG UDP
*(Phát hiện máy ngang hàng, Trạng thái trực tuyến, Timeout 10s & Đồng bộ nhóm P2P)*

---

## 1. Phạm vi đảm nhiệm trong đồ án & Thang điểm liên quan

Bạn phụ trách toàn bộ tệp **`udp.py`** (bản chính `code/udp.py` 210 dòng, bản có chú thích 249 dòng — 100% thư viện chuẩn `socket` + `threading`):
- **Tiêu chí chính:** *Phát hiện máy ngang hàng bằng UDP, danh sách trực tuyến, trạng thái* (**15% tổng điểm**).
- **Phần phối hợp:**
  - Đồng bộ danh sách nhóm chat & thành viên trực tuyến không cần server trung gian.
  - Bảo vệ bảng `state.peers` dưới `RLock` (**một phần Xử lý lỗi & ổn định – 10%**).
  - Chụp và giải thích **Ảnh Wireshark #1: UDP Broadcast cổng `9999`** (**một phần Báo cáo – 10%**).

---

## 2. Bản đồ tệp & số dòng code cần nắm chắc
*(Đọc trực tiếp trong `D:\Python\Bản có comment\code có comment\`)*

| Tệp nguồn | Vị trí cần đọc kỹ | Nội dung chính |
|---|---|---|
| `code có comment/udp.py` | **Toàn bộ tệp (`L1–L249`)** | `encode_hello` (`L36`), `decode_udp` (`L49`), lớp `UdpService` (`L82`): `_make_send_socks` (`L96`), `start` (`L129`), `trigger` (`L150`), `stop` (`L154`), `_send_all` (`L167`), `_broadcaster` (`L175`), `_listener` (`L184`), `_handle_packet` (`L209`). |
| `code có comment/console.py` | `L48–L117` | `detect_local_ips` (`L48`), `SharedState` (`L67`), `is_local` (`L107`), `is_self` (`L110`), `peer_key` (`L114`). |
| `docs/HUONG_DAN_WIRESHARK.md` & `docs/HUONG_DAN_CHAY_THU_VA_CHUP_ANH.md` | Mục 2 (Wireshark) & Ảnh 1, 6 (Chạy thử) | Cách thực hành bắt gói UDP Broadcast `9999` và chụp kết quả phát hiện peer, `/status`, timeout 10s. |

---

## 3. Hiểu bản chất kiến trúc UDP trong 3 phút

```mermaid
flowchart LR
    B["Luồng udp-broadcaster<br/>(mỗi 3s hoặc khi _wake)"] -->|"HELLO|Quan|5000|online[|nhom1]"| S["_send_socks<br/>(mỗi IPv4 LAN -> 255.255.255.255<br/>+ loopback -> 127.255.255.255)"]
    S --> LAN["Mạng LAN / Wi-Fi<br/>Cổng UDP 9999"]
    LAN --> R["Socket nhận (_recv_sock)<br/>bind('', 9999) + SO_REUSEADDR"]
    R --> L["Luồng udp-listener<br/>recvfrom(4096) + quét timeout mỗi 1s"]
    L -->|"Lọc is_self(), decode_udp()"| State["SharedState.peers (RLock)<br/>peer_key = local:port hoặc ip:port"]
    L -->|"online / status / offline"| UI["state.output() -> Console"]
```

### Luồng chạy từng bước:
1. `UdpService.start()` (`udp.py:L129`) mở các socket gửi `_send_socks` và socket nhận `_recv_sock` gắn cố định cổng `9999`, rồi tạo 2 luồng nền: `udp-broadcaster` và `udp-listener`.
2. **`_broadcaster()` (`udp.py:L175`)** cứ **3 giây** gửi `HELLO|<tên>|<cổng_tcp>|<trạng_thái>[|<nhóm>]`. Khi người dùng đổi `/status`, vào/rời `/group` hoặc phát hiện máy mới, gọi `trigger()` (`L150`) đánh thức `_wake` gửi ngay lập tức!
3. **`_listener()` (`udp.py:L184`)** gọi `recvfrom(4096)` (timeout `0.5s`):
   - Lấy IP nguồn thật từ `src_ip` do hệ điều hành trả về.
   - Bỏ qua gói rác (`decode_udp()` trả `None`) và gói của chính mình (`state.is_self()`).
   - Cập nhật `state.peers[pkey]` kèm `last_seen = time.monotonic()`; nếu thấy máy mới thì gọi `self.trigger()` phản hồi `HELLO` ngay trong `<0.1s`.
   - Nếu gặp `GOODBYE`: xóa peer ngay lập tức.
   - Mỗi `1s`, xóa mọi peer có `now - p["last_seen"] > 10.0` và in thông báo ngoại tuyến.

---

## 4. 7 kỹ thuật cốt lõi bạn BẮT BUỘC phải hiểu rõ

1. **Định dạng gói UDP tương thích ngược (`udp.py:L36-L80`):**
   - 4 trường chuẩn đề bài khi chưa vào nhóm: `HELLO|Quan|5000|online`.
   - 5 trường khi có nhóm: `HELLO|Quan|5000|online|nhom1,nhom2`.
   - Thoát chủ động `/quit`: `GOODBYE|Quan|5000`.
2. **3 cờ Socket quan trọng (`udp.py:L96-L143`):**
   - `AF_INET, SOCK_DGRAM`: IPv4 + UDP.
   - `SO_BROADCAST = 1`: cho phép gửi quảng bá `255.255.255.255` và `127.255.255.255`.
   - `SO_REUSEADDR = 1` (và `SO_REUSEPORT` trên Linux/macOS): cho phép nhiều cửa sổ trên cùng 1 máy cùng `bind(("", 9999))` và cùng nhận gói broadcast.
3. **Quảng bá đa card mạng Windows (`udp.py:L96-L127`):**
   - Laptop Windows có nhiều card mạng (Wi-Fi, Mobile Hotspot `192.168.137.1`, WSL, VirtualBox). Tạo riêng 1 socket `bind((ip, 0))` cho mỗi IPv4 LAN gửi `255.255.255.255`, cộng thêm 1 socket gửi `127.255.255.255` (chạy offline 1 máy).
4. **Tách riêng socket gửi & nhận + bắt `ConnectionResetError` (`udp.py:L189`):**
   - Tránh lỗi đặc thù Windows `WinError 10054` (ICMP Port Unreachable) làm chết luồng lắng nghe.
5. **Khử tự thấy mình & khử trùng lặp local peer (`console.py:L110-L116`):**
   - `is_self(ip, port)` chỉ bỏ qua khi vừa là IP máy mình VỪA trùng `my_tcp_port` (hai cửa sổ cùng máy luôn khác cổng TCP `5000` vs `5001`, được đảm bảo nhờ `SO_EXCLUSIVEADDRUSE` bên `tcp.py`!).
   - `peer_key()` gom mọi gói cùng máy (từ Wi-Fi, card ảo, `127.0.0.1`) về đúng 1 khóa `"local:<port>"` -> không bao giờ trùng dòng trong `/list`.
6. **Dùng `time.monotonic()` đo timeout 10s (`udp.py:L186, L198`):**
   - Không bị lệch khi Windows tự đồng bộ giờ hệ thống.
7. **Dùng `_wake.wait(3.0)` thay vì `time.sleep(3.0)` (`udp.py:L181`):**
   - Phản hồi tức thì khi `/status`, `/group`, `/quit` hoặc thấy máy mới.

---

## 5. Bộ 10 câu hỏi vấn đáp chuyên sâu (Mảng UDP) & Đáp án mẫu

1. **Tại sao phát hiện máy ngang hàng dùng UDP chứ không dùng TCP?**
   > *Trả lời:* TCP chỉ kết nối điểm-tới-điểm (unicast), phải biết trước IP mới `connect()` được. UDP hỗ trợ gửi quảng bá `Broadcast` (1-tới-tất-cả trong LAN) và header nhẹ 8 byte; mất 1 gói không sao vì 3 giây sau phát lại.

2. **Tại sao chu kỳ gửi là 3 giây còn timeout xóa là 10 giây?**
   > *Trả lời:* `10s > 3 × 3s` cho phép mạng Wi-Fi rớt tối đa 2–3 gói UDP liên tiếp mà không báo ngoại tuyến nhầm, nhưng vẫn phát hiện tắt máy ngang khá nhanh.

3. **Khi người dùng thoát bằng `/quit`, máy khác có phải đợi 10 giây không?**
   > *Trả lời:* Không. `UdpService.stop()` (`udp.py:L154`) gửi ngay gói `GOODBYE|<tên>|<cổng>` để máy khác xóa tức thì; timeout 10s dùng cho trường hợp mất mạng hoặc tắt ngang.

4. **Làm sao biết IP thật của máy ngang hàng mà không cần ghi IP trong gói `HELLO`?**
   > *Trả lời:* `recvfrom(4096)` (`udp.py:L188`) trả về `(data, (src_ip, src_udp_port))` từ tầng IP của HĐH, lấy trực tiếp `src_ip`.

5. **Hàm `detect_local_ips()` (`console.py:L48`) gọi `p.connect(("8.8.8.8", 80))` có cần Internet không?**
   > *Trả lời:* Không gửi gói nào ra mạng vì là socket UDP; chỉ tra bảng định tuyến HĐH để lấy IP card mạng chính, nếu ngoại tuyến thì fallback về `127.0.0.1`.

6. **Quên bật `SO_REUSEADDR` ở socket UDP nhận thì bị gì?**
   > *Trả lời:* Mở phiên bản thứ 2 trên cùng 1 máy sẽ lập tức báo lỗi `Address already in use` khi `bind(("", 9999))`.

7. **Tại sao máy B mới bật lên thấy máy A ngay lập tức thay vì chờ 3 giây?**
   > *Trả lời:* Trong `_handle_packet()` (`udp.py:L236`), khi A nhận gói `HELLO` lần đầu của B (`old is None`), A lập tức gọi `self.trigger()` gửi phản hồi `HELLO` ngay cho B.

8. **Nếu mạng LAN có thiết bị khác gửi gói rác vào cổng 9999 thì chương trình có crash không?**
   > *Trả lời:* Không. `decode_udp()` (`udp.py:L49`) kiểm tra UTF-8, định dạng `HELLO`/`GOODBYE`, cổng `1..65535` và trạng thái `online`/`away`, trả `None` cho mọi gói sai.

9. **Làm sao tránh xung đột dữ liệu khi luồng `udp-listener` sửa `state.peers` lúc luồng chính gõ `/list`?**
   > *Trả lời:* Mọi thao tác đọc/ghi `state.peers` đều bọc trong `with self.state.lock:` (`threading.RLock`), và `list_peers()` trả bản sao `dict(p)`.

10. **Trên Wireshark, chứng minh UDP Broadcast bằng cách nào?**
    > *Trả lời:* Mở Ảnh 1 (`docs/images/wireshark_1_udp_broadcast.png`), lọc `udp.port == 9999`, chỉ rõ: máy Phong (`172.16.2.221:57303`) gửi tới đích quảng bá `255.255.255.255:9999`, cột `Delta` giữa các gói liên tiếp xấp xỉ `3.0s` (`3.003–3.015s`), payload `23 bytes` đọc rõ `HELLO|Phong|5000|online`, không có gói bắt tay hay `ACK`.

---

## 6. Bài tập tự kiểm tra (15 phút trước khi demo)
1. Mở 2 cửa sổ `py code/lanchat.py --name Quan --port 5000` và `py code/lanchat.py --name Minh --port 5001` (hoặc chạy trên 2 laptop cùng Wi-Fi) → gõ `/list` kiểm tra không bị trùng dòng → gõ `/status away` ở Minh → xác nhận Quân cập nhật ngay lập tức.
2. Đóng ngang dấu **X** cửa sổ Minh và đếm đúng ~10 giây xem Quân tự động báo `[*] Minh đã ngoại tuyến.` và xóa khỏi `/list`.
3. Kiểm tra lại Ảnh 1 Wireshark (`udp.port == 9999`) trong `docs/HUONG_DAN_WIRESHARK.md` và thực hành kịch bản Ảnh 1 trong `docs/HUONG_DAN_CHAY_THU_VA_CHUP_ANH.md`.
