# Ứng Dụng Trò Chuyện và Chia Sẻ Tệp Trong Mạng LAN (`lanchat.py`)

Ứng dụng trò chuyện ngang hàng (**Peer-to-Peer**) và chia sẻ tệp chạy trên giao diện dòng lệnh (Console), xây dựng bằng **Socket API gốc của Python (TCP & UDP)** cùng thư viện `prompt_toolkit` để nhập liệu không bị gián đoạn khi có tin nhắn đến.

---

## 1. Tính năng chính

- **Phát hiện máy ngang hàng tự động (UDP Broadcast):**
  - Định kỳ mỗi **3 giây** phát gói `HELLO|<tên>|<cổng_tcp>|<trạng_thái>` trên cổng UDP cố định (mặc định `9999`).
  - Tự động loại bỏ máy ngang hàng sau **10 giây** không nhận được tín hiệu (timeout), đồng thời hỗ trợ gói `GOODBYE` khi thoát chủ động.
  - Hỗ trợ phát quảng bá đồng thời trên nhiều card mạng IPv4 cục bộ (Wi-Fi, Ethernet, Mobile Hotspot) và địa chỉ loopback `127.255.255.255` khi kiểm thử trên cùng một máy tính.
- **Trạng thái trực tuyến (UDP):** Chuyển đổi linh hoạt giữa `online` và `away` bằng lệnh `/status <online|away>`.
- **Trò chuyện thời gian thực đa đối tác (TCP):**
  - Đóng khung thông điệp rõ ràng (`IDENT`, `MSG|<length>|<utf-8>`, `GMSG|<group>|<length>|<utf-8>`, `BYE|`), xử lý triệt để hiện tượng phân mảnh (`partial recv`) và gộp gói của luồng byte TCP.
  - Nhận tin nhắn ngay lập tức kể cả khi người dùng đang gõ chữ (dùng `prompt_toolkit` + `patch_stdout()`).
  - Tin nhắn từ người không phải đối tác hiện tại được lưu lại kèm thông báo số lượng tin chưa đọc và tự động hiển thị khi chuyển sang trò chuyện với họ.
- **Trò chuyện nhóm ngang hàng (P2P Group Chat):**
  - Không cần máy chủ trung gian: danh sách nhóm và thành viên trực tuyến được đồng bộ tự động qua gói UDP `HELLO` mở rộng (`HELLO|<tên>|<cổng>|<trạng_thái>|<nhóm1,nhóm2>`).
  - Gửi/nhận tin nhắn nhóm tin cậy qua TCP (`GMSG`), hỗ trợ lưu tin chưa đọc theo từng nhóm và gửi tệp song song tới tất cả thành viên trực tuyến trong nhóm.
- **Truyền tệp song song không chặn chat (TCP):**
  - Mỗi lần gửi tệp chạy trong **luồng riêng** (`File sender`) trên một kết nối TCP độc lập, hiển thị thanh tiến độ phần trăm và lưu tệp nhận vào thư mục `downloads/` (tự động đổi tên khi trùng, chống tấn công path traversal).
  - Tự động xóa tệp nhận dở (`.part`) và báo lỗi rõ ràng nếu quá trình truyền bị gián đoạn.

---

## 2. Cấu trúc thư mục

```text
.
├── lanchat.py                      # Điểm vào chính (CLI entry point)
├── requirements.txt                # Danh sách thư viện phụ thuộc (prompt_toolkit)
├── README.md                       # Tài liệu hướng dẫn cài đặt, chạy và kiểm thử
├── lanchat_pkg/
│   ├── __init__.py
│   ├── config.py                   # Các hằng số cấu hình mặc định (cổng, timeout, chunk size)
│   ├── protocol.py                 # Đóng khung TCP, BufferedSocketReader, mã hóa/giải mã UDP
│   ├── state.py                    # Dữ liệu dùng chung được bảo vệ bằng Lock (RLock)
│   ├── discovery.py                # Luồng UDP broadcaster (3s) & UDP listener (timeout 10s)
│   ├── transport.py                # Luồng TCP acceptor, TCP receiver (1 thread/kết nối), File sender
│   └── cli.py                      # Giao diện dòng lệnh prompt_toolkit và bộ xử lý lệnh
├── tests/
│   ├── test_protocol.py            # Kiểm thử đóng khung, partial recv 1 byte, path traversal
│   ├── test_discovery.py           # Kiểm thử phát hiện UDP, đổi trạng thái, timeout, đa card mạng
│   └── test_integration.py         # Kiểm thử đa phiên bản: chat, tin chưa đọc, gửi tệp 2 MB, xử lý lỗi
└── docs/
    ├── BAO_CAO_DO_AN.md            # Báo cáo đồ án đầy đủ (5–10 trang khi xuất Word/PDF)
    ├── HUONG_DAN_WIRESHARK.md      # Hướng dẫn bắt & giải thích gói UDP broadcast và TCP 3-way handshake
    └── KICH_BAN_DEMO_10_PHUT.md    # Kịch bản demo trực tiếp 10 phút trên ≥ 2 máy tính
```

---

## 3. Yêu cầu hệ thống & Cài đặt

- **Python:** phiên bản `3.10` trở lên (đã kiểm thử trên Python `3.13.6` Windows).
- **Thư viện ngoài:** chỉ cần `prompt_toolkit` cho giao diện console không gián đoạn (tầng mạng sử dụng 100% module `socket` và `threading` gốc của Python).

Cài đặt thư viện phụ thuộc:

```powershell
# Trên Windows (dùng py launcher hoặc python)
py -m pip install -r requirements.txt

# Hoặc trên Linux/macOS / Windows đã cấu hình PATH python
pip install -r requirements.txt
```

---

## 4. Hướng dẫn chạy chương trình

### 4.1. Chạy trên 2 máy tính trở lên trong cùng mạng LAN / Wi-Fi

Trên **Máy 1 (Quân)**:

```powershell
py lanchat.py --name Quan
```

Trên **Máy 2 (Minh)**:

```powershell
py lanchat.py --name Minh
```

Trên **Máy 3 (Huy)**:

```powershell
py lanchat.py --name Huy
```

> **Lưu ý về tường lửa Windows (Windows Defender Firewall):**
> - Lần đầu chạy, nếu Windows hiển thị hộp thoại **Windows Security Alert**, hãy tích chọn **Private networks** (và **Public networks** nếu đang dùng Wi-Fi trường) rồi nhấn **Allow access**.
> - Nếu hai máy trong cùng Wi-Fi không thấy nhau, hãy kiểm tra:
>   1. Cả hai máy cùng dải IP (chạy `ipconfig` trên Windows) và mạng không bật tính năng *AP Isolation / Client Isolation*.
>   2. Mở cổng UDP `9999` và TCP `5000` trong Windows Firewall (chạy PowerShell với quyền Administrator):
>      ```powershell
>      New-NetFirewallRule -DisplayName "LANChat UDP 9999" -Direction Inbound -Protocol UDP -LocalPort 9999 -Action Allow
>      New-NetFirewallRule -DisplayName "LANChat TCP 5000" -Direction Inbound -Protocol TCP -LocalPort 5000 -Action Allow
>      ```
>   3. Nếu dùng Wi-Fi công cộng bị chặn broadcast, có thể bật **Mobile Hotspot** trên một laptop cho các laptop còn lại kết nối vào cùng mạng cục bộ.

### 4.2. Chạy nhiều phiên bản trên cùng một máy tính (để kiểm thử nhanh)

Mở 2 hoặc 3 cửa sổ PowerShell / Terminal riêng biệt:

```powershell
# Cửa sổ 1
py lanchat.py --name Quan --port 5000 --downloads-dir downloads_quan

# Cửa sổ 2
py lanchat.py --name Minh --port 5001 --downloads-dir downloads_minh

# Cửa sổ 3
py lanchat.py --name Huy --port 5002 --downloads-dir downloads_huy
```

*(Nếu bỏ qua `--port`, chương trình mặc định chọn cổng `5000` và sẽ tự động tăng sang `5001`, `5002`... nếu cổng mặc định đang bận.)*

### 4.3. Tham số dòng lệnh đầy đủ

| Tham số | Mặc định | Mô tả |
|---|---|---|
| `--name`, `-n` | Nhập tương tác | Tên hiển thị của bạn trong mạng LAN |
| `--port`, `-p` | `5000` | Cổng TCP lắng nghe trò chuyện & nhận tệp |
| `--udp-port` | `9999` | Cổng UDP quảng bá và lắng nghe hiện diện |
| `--downloads-dir` | `downloads` | Thư mục lưu các tệp nhận được |
| `--bind-host` | `""` (mọi NIC) | Địa chỉ IP bind cho socket TCP |
| `--broadcast-addr` | Tự động | Ghi đè địa chỉ quảng bá UDP (ví dụ `127.255.255.255` hoặc `192.168.1.255`) |

---

## 5. Danh sách lệnh trong ứng dụng

| Lệnh | Mô tả |
|---|---|
| `/list` | Hiển thị danh sách người dùng trực tuyến kèm số thứ tự, tên, `IP:cổng`, trạng thái và số tin chưa đọc |
| `/chat <tên\|số>` | Mở/chuyển trò chuyện TCP 1-1 với người dùng theo tên hoặc số thứ tự từ `/list` |
| `/group [tên\|số]` | Không tham số: xem danh sách nhóm & thành viên; nhập `<tên\|số>`: tạo mới hoặc vào/chuyển sang trò chuyện nhóm |
| `<văn bản bất kỳ>` | Gửi tin nhắn văn bản tới đối tác 1-1 hoặc toàn bộ thành viên trong nhóm hiện tại |
| `/send <đường_dẫn_tệp>` | Gửi tệp tới đối tác hiện tại (hoặc tất cả thành viên trực tuyến trong nhóm) không chặn chat |
| `/leave` | Đóng cuộc trò chuyện 1-1 (gửi `BYE\|`) hoặc rời khỏi nhóm trò chuyện hiện tại |
| `/status <online\|away>` | Đổi trạng thái trực tuyến của bạn và quảng bá ngay qua UDP |
| `/help` | Hiển thị bảng trợ giúp các lệnh |
| `/quit` | Gửi thông báo rời mạng (`GOODBYE` & `BYE\|`) và thoát chương trình |

### Ví dụ phiên làm việc

```text
$ py lanchat.py --name Quan
[*] Người dùng: Quan (192.168.1.10)
[*] Đang lắng nghe trên cổng TCP 5000
[*] Đang quảng bá trạng thái hiện diện trên cổng UDP 9999
[*] Thư mục lưu tệp nhận: downloads
[*] Gõ /help để xem danh sách lệnh, /list để xem người dùng trực tuyến.
> /list
  1. Huy (192.168.1.20:5000) online
  2. Lan (192.168.1.15:5000) away
  3. Minh (192.168.1.12:5000) online
> /chat Minh
[*] Đã kết nối với Minh (192.168.1.12:5000)
> Chào Minh, bạn đã sẵn sàng cho buổi demo chưa?
[Quan] Chào Minh, bạn đã sẵn sàng cho buổi demo chưa?
[Minh] Rồi! Gửi slide cho mình nhé.
[*] Tin nhắn mới từ Huy (1 tin chưa đọc)
> /send slides.pdf
[*] Đang gửi slides.pdf (2.4 MB) đến Minh ...
[*] Đang gửi slides.pdf (2.4 MB) [####################] 100% Hoàn tất.
> /group nhom_doan
[*] Đã vào nhóm #nhom_doan (1 thành viên: Quan (bạn))
[*] Minh đã tham gia nhóm #nhom_doan.
[*] Huy đã tham gia nhóm #nhom_doan.
> /group
[*] Danh sách nhóm chat:
  1. #nhom_doan (3 thành viên: Quan (bạn), Huy, Minh) [đang mở]
> Chào cả nhóm, 9h tối nay họp nhé!
[#nhom_doan | Quan] Chào cả nhóm, 9h tối nay họp nhé!
[#nhom_doan | Minh] Ok Quân!
> /leave
[*] Đã rời khỏi nhóm #nhom_doan.
> /quit
[*] Đang thoát chương trình...
```

---

## 6. Hướng dẫn kiểm thử

### 6.1. Chạy bộ kiểm thử tự động

Chạy toàn bộ kiểm thử đơn vị (`test_protocol.py`, `test_discovery.py`) và kiểm thử tích hợp đa phiên bản (`test_integration.py`):

```powershell
py -m unittest discover -s tests -v
```

Bộ kiểm thử tự động xác minh:
- Mã hóa/giải mã gói UDP `HELLO`/`GOODBYE` và lọc gói sai định dạng.
- Đóng khung TCP trong điều kiện phân mảnh cực đoan (`1 byte/lần recv()`) và gộp nhiều khung trong cùng một lần `recv()`.
- Bảo vệ tên tệp chống tấn công *path traversal* (`../../etc/passwd`).
- Phát hiện máy ngang hàng đa card mạng không trùng lặp, đổi trạng thái tức thì và tự xóa sau timeout.
- Kịch bản 3 người dùng (Quân – Minh – Huy): chat hai chiều, thông báo tin nhắn chưa đọc và chuyển đối tác.
- Kịch bản chat nhóm P2P 3 nút (`#nhom1`): đồng bộ thành viên nhóm qua UDP, tin chưa đọc theo nhóm, gửi tệp tới toàn bộ thành viên nhóm và rời nhóm.
- Gửi tệp 2 MB song song trong khi vẫn chat bình thường, đối chiếu mã băm SHA-256, xử lý tệp trùng tên và tệp 0 byte.
- Ngắt kết nối giữa chừng khi truyền tệp: xác nhận báo lỗi và tự xóa sạch tệp `.part` nhận dở.
- Chạy 2 tiến trình `lanchat.py` thật song song qua giao diện dòng lệnh.

### 6.2. Kiểm thử thủ công bằng công cụ thô (Netcat / Python)

Bạn có thể kiểm tra tương thích giao thức TCP trực tiếp (ví dụ với `ncat` hoặc `nc` khi ứng dụng đang chạy ở cổng `5000`):

```bash
printf "MSG|11|Xin chao ncBYE|" | nc 127.0.0.1 5000
```

*(Lưu ý: với chuỗi UTF-8 có dấu tiếng Việt, độ dài `<length>` là số **byte UTF-8**, không phải số ký tự.)*

---

## 7. Tài liệu đi kèm cho nộp bài

- **Báo cáo đồ án (5–10 trang):** [docs/BAO_CAO_DO_AN.md](docs/BAO_CAO_DO_AN.md)
- **Hướng dẫn bắt & phân tích gói tin Wireshark:** [docs/HUONG_DAN_WIRESHARK.md](docs/HUONG_DAN_WIRESHARK.md)
- **Kịch bản demo trực tiếp 10 phút:** [docs/KICH_BAN_DEMO_10_PHUT.md](docs/KICH_BAN_DEMO_10_PHUT.md)
