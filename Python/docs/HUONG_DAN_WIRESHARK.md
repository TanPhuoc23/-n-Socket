# HƯỚNG DẪN CHỤP VÀ PHÂN TÍCH GÓI TIN WIRESHARK
*(Phục vụ Mục 7.3 – Sản phẩm cần nộp của đồ án)*

Tài liệu này hướng dẫn chi tiết từng bước để bắt đúng 2 loại gói tin bắt buộc trong đề bài (**UDP Broadcast** và **TCP Three-Way Handshake**), kèm thêm 1 ảnh điểm cộng (**TCP Stream của khung `MSG`/`FILE`**) và đoạn giải thích mẫu sẵn sàng đưa vào báo cáo.

---

## 1. Chuẩn bị trước khi bắt gói tin

1. Cài đặt **Wireshark** (khi cài nhớ tích chọn cài kèm **Npcap** và bật tùy chọn *"Support loopback traffic"* để bắt được cả trường hợp chạy 2 cửa sổ trên cùng 1 máy tính).
2. Xác định giao diện mạng cần bắt gói trong màn hình chính của Wireshark:
   - **Nếu demo trên 2 máy tính thật (khuyến nghị):** chọn card **Wi-Fi** hoặc **Ethernet** (card đang có đồ thị lưu lượng nhấp nhô).
   - **Nếu chạy 2 phiên bản trên cùng 1 máy tính:** chọn **Adapter for loopback traffic capture**.
3. Nhấp đúp vào giao diện mạng đã chọn để bắt đầu thu gói tin.

---

## 2. Ảnh chụp 1: Gói tin quảng bá hiện diện UDP Broadcast

### Bước thực hiện
1. Chạy ứng dụng trên Máy 1 (tại thư mục `Python`):
   ```powershell
   py code/lanchat.py --name Quan --port 5000
   ```
   *(Nếu test trên 1 máy, chạy thêm cửa sổ 2: `py code/lanchat.py --name Minh --port 5001`.)*
2. Đợi khoảng **6–9 giây** để chương trình phát ra 2–3 gói tin hiện diện liên tiếp.
3. Trên thanh **Display Filter** (ô lọc phía trên cùng của Wireshark), nhập chính xác bộ lọc sau rồi nhấn **Enter**:
   ```text
   udp.port == 9999
   ```
4. Bấm chọn một gói tin `UDP` có đích là `255.255.255.255` (hoặc `127.255.255.255` trên loopback).
5. Ở khung giữa (*Packet Details*), bấm mở rộng hai mục:
   - `User Datagram Protocol, Src Port: ..., Dst Port: 9999`
   - `Data (... bytes)`
6. Kiểm tra khung dưới cùng (*Packet Bytes* bên phải): bạn sẽ thấy rõ chuỗi ASCII:
   ```text
   HELLO|Quan|5000|online
   ```
7. Chụp màn hình toàn bộ cửa sổ Wireshark (nên khoanh đỏ 3 vị trí: **ô bộ lọc `udp.port == 9999`**, **cột `Destination = 255.255.255.255` & khoảng cách `Time ≈ 3s`**, và **payload `HELLO|Quan|5000|online`**).

### Mẫu giải thích ngắn ghép dưới Ảnh 1
> **Hình 1: Gói tin UDP Broadcast thông báo hiện diện trên cổng 9999.**  
> Chương trình gửi định kỳ mỗi **3 giây** một datagram UDP tới địa chỉ quảng bá `255.255.255.255`, cổng đích `9999` với nội dung `HELLO|Quan|5000|online`. Vì UDP là giao thức không hướng kết nối, gói tin được phát thẳng tới tất cả các máy trong cùng mạng LAN mà không cần bắt tay hay gói xác nhận (ACK), giúp tự động phát hiện người dùng trực tuyến nhanh chóng và tốn ít tài nguyên.

---

## 3. Ảnh chụp 2: Quá trình bắt tay ba bước TCP (TCP Three-Way Handshake)

### Bước thực hiện
1. Tiếp tục phiên Wireshark (hoặc bấm biểu tượng vây cá mập màu xanh để bắt phiên mới gọn gàng hơn).
2. Trên ô **Display Filter**, nhập bộ lọc:
   ```text
   tcp.port == 5000
   ```
   *(Nếu Minh chạy trên cổng `5001` khi test 1 máy, đổi thành `tcp.port == 5001`.)*
3. Trên cửa sổ của **Quân**, gõ lệnh kết nối và gửi 1 tin nhắn tới **Minh**:
   ```text
   /chat Minh
   Chào Minh, kiểm tra TCP handshake!
   ```
4. Bấm nút **Stop** (ô vuông màu đỏ) trên Wireshark để dừng bắt gói.
5. Ở khung danh sách gói tin phía trên, bạn sẽ thấy ngay **3 gói đầu tiên** của phiên TCP:
   - Gói 1: `Src → Dst | TCP | [SYN] Seq=0 Win=... MSS=...`
   - Gói 2: `Dst → Src | TCP | [SYN, ACK] Seq=0 Ack=1 Win=... MSS=...`
   - Gói 3: `Src → Dst | TCP | [ACK] Seq=1 Ack=1 Win=...`
   - Các gói kế tiếp: `[PSH, ACK]` chứa dữ liệu khung `IDENT|Quan|5000|` và `MSG|...`.
6. Bấm chọn gói `[SYN]` (hoặc kéo chọn để cả 3 gói hiện rõ), mở rộng mục `Transmission Control Protocol` ở khung giữa để thấy `Flags: 0x002 (SYN)`, rồi chụp ảnh màn hình.

### Mẫu giải thích ngắn ghép dưới Ảnh 2
> **Hình 2: Quá trình bắt tay ba bước (TCP Three-Way Handshake) khi mở cuộc trò chuyện.**  
> Khi người dùng Quân gõ `/chat Minh`, client mở kết nối TCP tới cổng `5000` của Minh qua 3 gói: (1) Quân gửi `[SYN]` yêu cầu thiết lập kết nối; (2) Minh phản hồi `[SYN, ACK]` đồng ý và xác nhận số thứ tự; (3) Quân gửi `[ACK]` hoàn tất bắt tay. Chỉ sau khi kết nối tin cậy được thiết lập, các khung dữ liệu ứng dụng `IDENT` và `MSG` mới được truyền đi kèm cơ chế xác nhận và đảm bảo đúng thứ tự của TCP.

---

## 4. Ảnh chụp 3 (Điểm cộng): Theo dõi luồng đóng khung TCP (`Follow TCP Stream`)

1. Nhấp chuột phải vào một gói `[PSH, ACK]` trong ảnh 2 -> chọn **Follow** -> **TCP Stream**.
2. Wireshark sẽ mở cửa sổ hiển thị toàn bộ luồng dữ liệu hai chiều với hai màu (đỏ = bên gửi, xanh = bên nhận):
   ```text
   IDENT|Quan|5000|MSG|39|Chào Minh, kiểm tra TCP handshake!
   MSG|27|Rồi, mình nhận được rồi!
   BYE|
   ```
3. Nếu đồng thời thực hiện `/send slides.pdf`, có thể dùng bộ lọc `tcp.flags.syn == 1 && tcp.port == 5000` để chứng minh ứng dụng mở một kết nối TCP riêng biệt cho việc truyền tệp nhằm không làm gián đoạn luồng trò chuyện.

---

## 5. Xử lý nhanh nếu không thấy gói tin trên Wireshark

| Triệu chứng | Nguyên nhân & Cách xử lý |
|---|---|
| Lọc `udp.port == 9999` trống trơn khi test trên **1 máy** | Bạn đang chọn card Wi-Fi thay vì **Adapter for loopback traffic capture**. Hãy đổi sang card loopback hoặc chạy trên 2 máy thật. |
| Lọc `tcp.port == 5000` thấy nhiều gói lạ | Đổi bộ lọc hẹp hơn: `tcp.port == 5000 && ip.addr == <IP_máy_Minh>`. |
| Máy 2 không nhận được gói UDP broadcast từ Máy 1 | Kiểm tra Windows Defender Firewall (cho phép Python qua mạng Private/Public) hoặc chuyển sang phát **Mobile Hotspot** từ một laptop để tránh Wi-Fi trường chặn broadcast (AP Isolation). |
