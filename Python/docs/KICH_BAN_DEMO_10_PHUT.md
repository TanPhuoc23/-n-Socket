# KỊCH BẢN DEMO TRỰC TIẾP 10 PHÚT (TRÊN ≥ 2 MÁY TÍNH)
*(Phục vụ Mục 7.4 – Demo trực tiếp và vấn đáp cuối kỳ)*

---

## 1. Checklist chuẩn bị trước giờ demo 5 phút

- [ ] **Kết nối mạng:** Kết nối 2 (hoặc 3) laptop vào cùng một mạng LAN/Wi-Fi. *(Mẹo an toàn: nếu Wi-Fi phòng học bật chặn broadcast giữa các client, bật **Mobile Hotspot** trên Laptop 1 cho Laptop 2 và Laptop 3 kết nối vào — đảm bảo broadcast 100% thành công.)*
- [ ] **Tường lửa Windows:** Mở sẵn hoặc cho phép `python.exe` / `py.exe` qua Windows Firewall (Private network).
- [ ] **Tệp kiểm thử chuẩn bị sẵn trên Máy 1 (Quân):**
  - 1 tệp nhỏ dễ mở kiểm tra nội dung (ví dụ `demo_notes.txt` có tiếng Việt hoặc 1 ảnh `.png`).
  - 1 tệp dung lượng trung bình **20–50 MB** (ví dụ video ngắn hoặc tạo nhanh bằng PowerShell: `fsutil file createnew test_30mb.bin 31457280`) để khi gửi qua Wi-Fi, thanh tiến độ chạy trong vài giây giúp giảng viên thấy rõ **vẫn chat bình thường trong lúc đang truyền tệp**.
- [ ] **Phông chữ terminal:** Phóng to cỡ chữ PowerShell / Windows Terminal lên `14–16pt` để giảng viên ngồi xa vẫn đọc rõ.
- [ ] **Mở sẵn Wireshark** (đặt sẵn bộ lọc `udp.port == 9999 || tcp.port == 5000`) nếu giảng viên muốn xem bắt gói trực tiếp.

---

## 2. Phân công nhóm (2–3 sinh viên)

- **Thành viên 1 (Máy Quân – điều phối & giới thiệu kiến trúc):** Trình bày tổng quan, mô hình luồng, thao tác máy Quân.
- **Thành viên 2 (Máy Minh – demo chat đa đối tác & nhận tệp):** Thao tác máy Minh, kiểm tra thư mục `downloads/`, giải thích cơ chế đóng khung & xóa tệp `.part`.
- **Thành viên 3 (Máy Huy – nếu nhóm 3 người):** Thao tác máy Huy gửi tin nhắn nền tạo thông báo chưa đọc, trình bày kết quả chạy thử thực tế & ảnh Wireshark. *(Nếu nhóm 2 người, Máy 2 mở thêm 1 cửa sổ thứ hai cho Huy với `--port 5001`.)*

---

## 3. Lịch trình chi tiết 10 phút

### Phút 00:00 – 01:30 | Khởi động & Phát hiện máy ngang hàng (UDP – 15%)
1. Khởi chạy chương trình trên các máy (tại thư mục `Python`):
   - Máy 1: `py code/lanchat.py --name Quan`
   - Máy 2: `py code/lanchat.py --name Minh`
   - Máy 3: `py code/lanchat.py --name Huy`
2. Chỉ cho giảng viên thấy các thông báo `[*] ... đã trực tuyến [online]` tự động hiện ra không cần nhập IP.
3. Gõ `/list` trên máy Quân để hiển thị danh sách có số thứ tự, tên, `IP:cổng` và trạng thái.
4. Trên máy Minh, gõ `/status away` -> chỉ ngay lập tức máy Quân hiện thông báo `Minh đã đổi trạng thái: online -> away` và `/list` cập nhật `away`. Sau đó Minh gõ `/status online`.

### Phút 01:30 – 04:00 | Trò chuyện TCP, Nhập liệu không gián đoạn & Tin chưa đọc (35%)
1. **Demo nhập liệu không bị gián đoạn (15%):**
   - Quân gõ `/chat Minh`. Minh gõ `/chat Quan`.
   - Quân gõ dở câu `Đang kiểm tra tính năng nhập liệu...` (**KHÔNG nhấn Enter**).
   - Minh gửi 2 tin nhắn liên tiếp (có dấu tiếng Việt): `"Quân ơi nghe rõ không?"`, `"Tin nhắn thứ hai đến nè!"`.
   - Chỉ cho giảng viên thấy 2 tin của Minh hiện gọn phía trên, còn dòng Quân đang gõ dở ở dưới **vẫn nguyên vẹn**, sau đó Quân gõ tiếp rồi Enter gửi đi.
2. **Demo đa đối tác, tin chưa đọc & chat nhóm mở rộng (20%):**
   - Khi Minh đang chat với Quân, Huy mở `/chat Minh` và gửi 2 tin nhắn.
   - Trên màn hình Minh hiện `[*] Tin nhắn mới từ Huy (1 tin chưa đọc)` và `(2 tin chưa đọc)` mà không làm gián đoạn cuộc chat với Quân.
   - Minh gõ `/chat Huy` -> hiển thị `[*] Đã chuyển sang Huy – 2 tin chưa đọc:` kèm đầy đủ nội dung 2 tin nhắn, rồi Minh nhắn trả lời Huy.
   - *(Điểm cộng chat nhóm P2P)*: Quân gõ `/group nhom1`, Minh gõ `/group nhom1` (hoặc gõ `/group` xem danh sách rồi `/group 1`), Huy gõ `/group 1`, nhắn qua lại trong `#nhom1` (có thể gõ `/send` ngay trong nhóm để gửi tệp đồng thời cho cả nhóm và dùng `/leave` để rời nhóm).

### Phút 04:00 – 06:30 | Truyền tệp song song không chặn chat (15%)
1. Minh gõ `/chat Quan`.
2. Quân gõ `/send test_30mb.bin` (hoặc tệp demo).
3. **Ngay trong lúc thanh tiến độ `[#####-----]` đang chạy**, Quân và Minh lập tức gửi qua lại 2–3 tin nhắn trò chuyện (`"Đang gửi tệp 30MB, bạn vẫn nhận được tin chat chứ?"` -> `"Nhận bình thường nhé!"`) để chứng minh **luồng truyền tệp không chặn luồng trò chuyện**.
4. Khi tiến độ đạt `100% Hoàn tất`, mở thư mục `downloads/` trên máy Minh cho giảng viên kiểm tra tệp nhận được đúng kích thước (và mở thử ảnh/văn bản nếu gửi tệp nhỏ).

### Phút 06:30 – 08:30 | Xử lý lỗi, Timeout & Thoát sạch (10%)
1. **Lệnh sai & tệp không tồn tại:** Quân gõ `/abc` (hiển thị hướng dẫn ngắn) và `/send khong_ton_tai.pdf` (báo lỗi rõ ràng, không crash).
2. **Ngắt kết nối đột ngột:**
   - Đóng ngang cửa sổ terminal của Huy (hoặc nhấn tắt đột ngột).
   - Trên máy Minh (nếu đang chat với Huy) hiển thị ngay thông báo mất kết nối và quay về dấu nhắc chính.
   - Sau 10 giây không nhận tín hiệu UDP, máy Quân & Minh tự động báo `[*] Huy đã ngoại tuyến.` và xóa Huy khỏi `/list`.
3. **Thoát sạch bằng `/leave` và `/quit`:** Quân gõ `/leave` (Minh thấy thông báo Quân đã rời cuộc trò chuyện), sau đó gõ `/quit` (kiểm tra máy Minh báo Quân rời mạng tức thì nhờ gói `GOODBYE` và thư mục `downloads/` không còn sót tệp tạm `.part`).
4. **Kiểm chứng chống chiếm trùng cổng trên Windows (nếu còn thời gian):** Mở thử một cửa sổ thứ 2 trên cùng máy không truyền `--port` để giảng viên thấy ứng dụng tự phát hiện cổng `5000` đang bận (`SO_EXCLUSIVEADDRUSE`) và tự chuyển sang cổng `5001`.

### Phút 08:30 – 10:00 | Tóm tắt Wireshark & Trả lời câu hỏi giảng viên
- Trình chiếu 3 ảnh Wireshark thực tế (UDP broadcast cổng `9999` chu kỳ 3s, TCP 3-way handshake `SYN / SYN-ACK / ACK`, và `Follow TCP Stream` đóng khung `IDENT` / `MSG`) cùng bộ ảnh chạy thử Console trong báo cáo (`docs/images/`).
- Sẵn sàng trả lời vấn đáp.

---

## 4. Bộ câu hỏi vấn đáp thường gặp & Gợi ý trả lời ngắn gọn

1. **Tại sao không dùng TCP cho phần phát hiện máy ngang hàng, hoặc không dùng UDP cho truyền tệp?**
   > *Trả lời:* TCP chỉ kết nối điểm-tới-điểm (unicast), muốn kết nối phải biết trước IP nên không thể quảng bá tìm máy mới trong LAN. Ngược lại, UDP không đảm bảo gói tin tới đủ và đúng thứ tự nên gửi tệp sẽ bị hỏng dữ liệu; vì vậy dùng UDP broadcast cho phát hiện peer (mất 1 gói 3s sau gửi lại) và TCP cho chat/tệp.

2. **Tại sao cần đóng khung (`MSG|<length>|<text>`) trong khi TCP đã truyền đủ dữ liệu?**
   > *Trả lời:* TCP truyền dữ liệu dưới dạng luồng byte liên tục không có ranh giới gói tin. Một tin nhắn có thể bị cắt làm nhiều lần `recv()` (*partial read*) hoặc 2 tin nhắn dính vào nhau trong 1 lần `recv()`. Nhờ phần header ghi rõ độ dài byte UTF-8, lớp `StreamReader` (`tcp.py`) luôn lặp `recv()` đúng bằng số byte đó để tách chính xác từng tin nhắn.

3. **Làm sao gửi tệp lớn mà vẫn chat được bình thường?**
   > *Trả lời:* Mỗi lệnh `/send` tạo một luồng `File sender` riêng mở một **kết nối TCP riêng biệt** tới cổng lắng nghe của đối tác; phía nhận tạo luồng `TCP receiver` riêng để ghi tệp theo từng khối `64 KB`. Kết nối TCP dùng cho chat hoàn toàn độc lập nên không bị chặn.

4. **Chương trình tránh xung đột đa luồng (race condition) bằng cách nào?**
   > *Trả lời:* Toàn bộ dữ liệu dùng chung (`peers`, tin chưa đọc, nhóm chat, bảng socket) được gói trong lớp `SharedState` (`console.py`) và bảo vệ bởi `threading.RLock`. Ngoài ra có khóa gửi riêng cho từng socket (`send_lock`) để tránh hai luồng ghi xen byte và khóa `print_lock` kết hợp `prompt_toolkit.patch_stdout()` để xuất màn hình không bị chồng dòng.

5. **Nếu truyền tệp bị rớt mạng giữa chừng thì tệp trên máy nhận ra sao?**
   > *Trả lời:* Bên nhận luôn ghi dữ liệu vào tệp tạm `.part`. Nếu `stream_exact()` gặp EOF hoặc timeout trước khi đủ `size_in_bytes`, khối `except` sẽ đóng và **xóa ngay tệp `.part`** rồi thông báo lỗi. Tệp chỉ được đổi tên thành tệp đích trong `downloads/` khi đã nhận đủ 100% byte.

6. **Vì sao phải đặt `SO_REUSEADDR` trước khi `bind()` cổng UDP `9999`?**
   > *Trả lời:* Để cho phép nhiều phiên bản chương trình trên cùng một máy tính cùng lắng nghe trên cổng UDP `9999` và cùng nhận được gói quảng bá (tránh lỗi `Address already in use`), đồng thời giúp khởi động lại ứng dụng ngay mà không phải chờ trạng thái `TIME_WAIT`.
