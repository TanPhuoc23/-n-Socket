# HƯỚNG DẪN CHẠY THỬ CHƯƠNG TRÌNH VÀ CHỤP ẢNH KẾT QUẢ
*(Phục vụ Mục 8 – Báo cáo đồ án: Các bước chạy chương trình, kết quả thu được và đánh giá mức độ hoàn thành)*

Tài liệu này hướng dẫn từng bước để chạy thực tế ứng dụng `lanchat.py` trên **2–3 máy tính thật trong cùng mạng LAN/Wi-Fi**, chụp đúng **6 ảnh màn hình Console** gọn đẹp (giữ báo cáo trong chuẩn **5–10 trang**), lưu vào `docs/images/` để đưa vào Mục 8 của [BAO_CAO_DO_AN.md](BAO_CAO_DO_AN.md).

---

## 1. Chuẩn bị trước khi chạy thử & chụp ảnh

1. **Kết nối mạng LAN/Wi-Fi:** Kết nối 2–3 laptop vào cùng một mạng Wi-Fi (hoặc bật **Mobile Hotspot** trên Máy 1 cho Máy 2, Máy 3 kết nối vào để đảm bảo UDP broadcast thông suốt 100%).
2. **Mở tường lửa Windows:** Nếu Windows hiện *Windows Security Alert*, tích chọn **Private/Public networks** → **Allow access**.
3. **Đồng nhất tên hiển thị:** Các bước dưới dùng tên **`Phong`** (Máy 1), **`Phuoc`** (Máy 2) và **`Minh`** (Máy 3) để khớp luôn với 3 ảnh Wireshark ở Mục 7 *(bạn có thể đổi sang tên thật của 3 thành viên trong nhóm)*.
   - *Mẹo nếu hôm chụp chỉ có sẵn **2 máy tính**:* ở Kịch bản 3 và 4 cần người thứ 3 (`Minh`), trên Máy 2 mở thêm một cửa sổ PowerShell thứ hai chạy:
     ```powershell
     py code/lanchat.py --name Minh --port 5001 --downloads-dir downloads_minh
     ```
4. **Cài đặt giao diện terminal cho ảnh đẹp:**
   - Mở PowerShell / Windows Terminal tại thư mục `D:\Python`, chỉnh cỡ chữ khoảng `13–15pt` để khi chèn vào Word/PDF chữ vẫn sắc nét.
   - Dọn trống thư mục `downloads/` trên Máy 2 trước khi chạy Kịch bản 5.
5. **Chuẩn bị sẵn 1 tệp ~20–30 MB trên Máy 1 (`Phong`)** để thấy rõ thanh tiến độ khi truyền qua Wi-Fi (dùng 1 file `.pdf`/`.zip`/`.mp4` thật hoặc tạo nhanh bằng PowerShell):
   ```powershell
   fsutil file createnew tailieu_demo.bin 31457280
   ```

### Danh sách 6 tệp ảnh cần lưu vào `docs/images/`

| STT | Tên tệp lưu trong `docs/images/` | Nội dung chứng minh trong báo cáo |
|---|---|---|
| 1 | `demo_1_udp_list_status.png` | Khởi động, tự động phát hiện UDP, xem `/list` và đổi trạng thái `/status away` |
| 2 | `demo_2_chat_nonblocking.png` | Trò chuyện TCP 1-1 (`/chat`) và **nhập liệu không bị gián đoạn** khi có tin nhắn đến |
| 3 | `demo_3_multi_partner_unread.png` | Trò chuyện đa đối tác (3 người), thông báo **tin chưa đọc** và chuyển đối tác `/chat` |
| 4 | `demo_4_group_chat.png` | Trò chuyện nhóm P2P (`/group`, nhắn tin nhóm, đồng bộ thành viên và `/leave`) |
| 5 | `demo_5_file_transfer.png` | Truyền tệp song song (`/send` có thanh tiến độ %, vẫn chat bình thường + `downloads/`) |
| 6 | `demo_6_error_handling_quit.png` | Xử lý lỗi (lệnh sai, tệp thiếu, mất kết nối đột ngột / timeout 10s) và thoát sạch (`/quit`) |

---

## 2. Ảnh chụp 1: Khởi động, Phát hiện UDP, `/list` và `/status`

- **Tên tệp lưu:** `docs/images/demo_1_udp_list_status.png`
- **Cú pháp lệnh kiểm chứng:** `py code/lanchat.py --name <tên>`, `/list`, `/status <online|away>`

### Bước thực hiện
1. Trên **Máy 1 (`Phong`)**, chạy:
   ```powershell
   py code/lanchat.py --name Phong
   ```
2. Trên **Máy 2 (`Phuoc`)**, chạy:
   ```powershell
   py code/lanchat.py --name Phuoc
   ```
3. Đợi ~1–3 giây cho Máy 1 hiện thông báo `[*] Phuoc (<IP>:5000) đã trực tuyến [online]`.
4. Trên **Máy 1**, gõ:
   ```text
   /list
   ```
5. Trên **Máy 2**, gõ:
   ```text
   /status away
   ```
   *(Máy 1 sẽ lập tức hiện `[*] Phuoc đã đổi trạng thái: online -> away`.)*
6. Trên **Máy 1**, gõ lại `/list` một lần nữa để thấy trạng thái của `Phuoc` đã đổi thành `away`.
7. **Chụp màn hình cửa sổ Máy 1** (có thể dùng khung đỏ đánh dấu 3 điểm: thông báo tự phát hiện, trạng thái `online -> away`, và bảng `/list` cập nhật).
8. *(Sau khi chụp xong, trên Máy 2 gõ `/status online` để quay lại bình thường.)*

---

## 3. Ảnh chụp 2: Trò chuyện TCP 1-1 & Nhập liệu không gián đoạn

- **Tên tệp lưu:** `docs/images/demo_2_chat_nonblocking.png`
- **Cú pháp lệnh kiểm chứng:** `/chat <tên|số>` và `<văn bản bất kỳ>`

### Bước thực hiện
1. Trên **Máy 1 (`Phong`)**, gõ `/chat Phuoc` (hoặc `/chat 1`).
2. Trên **Máy 2 (`Phuoc`)**, gõ `/chat Phong`.
3. Trên **Máy 1**, gõ một câu tiếng Việt **dở dang và TUYỆT ĐỐI KHÔNG NHẤN ENTER**, ví dụ:
   ```text
   > Dang go do tin nhan nay va chua nhan En
   ```
4. Trong lúc Máy 1 đang giữ nguyên con trỏ ở dòng trên, **Máy 2 (`Phuoc`)** gửi liên tiếp 2 tin nhắn có dấu tiếng Việt:
   ```text
   Chào Phong, tin nhắn 1 đến khi bạn đang gõ nè!
   Tin nhắn 2: kiểm tra dòng đang gõ không bị vỡ!
   ```
5. **Chụp ngay màn hình cửa sổ Máy 1 lúc này!**
   - Ảnh phải thấy rõ: 2 tin `[Phuoc] ...` hiển thị gọn phía trên, trong khi dòng `> Dang go do tin nhan nay va chua nhan En` ở dấu nhắc phía dưới **vẫn còn nguyên vẹn** (và thanh trạng thái cuối màn hình vẫn hiển thị rõ `Đối tác: Phuoc`).
6. *(Chụp xong, Máy 1 có thể gõ tiếp rồi Enter gửi đi.)*

---

## 4. Ảnh chụp 3: Trò chuyện đa đối tác & Thông báo tin chưa đọc

- **Tên tệp lưu:** `docs/images/demo_3_multi_partner_unread.png`
- **Cú pháp lệnh kiểm chứng:** `/list`, `/chat <tên|số>`

### Bước thực hiện
1. Khởi chạy thêm **Máy 3 (`Minh`)**:
   ```powershell
   py code/lanchat.py --name Minh
   ```
   *(Hoặc chạy cửa sổ phụ `--port 5001` trên Máy 2 như ghi chú ở Mục 1.)*
2. Đảm bảo **Máy 1 (`Phong`)** vẫn đang mở cuộc trò chuyện với **`Phuoc`**.
3. Trên **Máy 3 (`Minh`)**, gõ `/chat Phong` và gửi 2 tin nhắn liên tiếp:
   ```text
   Phong ơi, bạn kiểm tra xong mục Wireshark chưa?
   Nhớ gửi bản báo cáo cho nhóm xem nhé!
   ```
4. Quan sát **Máy 1 (`Phong`)** hiện 2 dòng thông báo:
   - `[*] Tin nhắn mới từ Minh (1 tin chưa đọc)`
   - `[*] Tin nhắn mới từ Minh (2 tin chưa đọc)`
5. Trên **Máy 1**, gõ `/list` (thấy mục `Minh` có nhãn `[2 tin chưa đọc]`), sau đó gõ:
   ```text
   /chat Minh
   ```
   *(Chương trình tự động xả lại đủ 2 tin chưa đọc của Minh kèm thông báo `[*] Đã chuyển sang Minh – 2 tin chưa đọc:`.)*
6. Máy 1 nhắn trả lời 1 câu (ví dụ `Ok Minh, mình vừa kiểm tra xong!`), rồi **chụp màn hình cửa sổ Máy 1**.

---

## 5. Ảnh chụp 4: Trò chuyện nhóm ngang hàng P2P (`/group` & `/leave`)

- **Tên tệp lưu:** `docs/images/demo_4_group_chat.png`
- **Cú pháp lệnh kiểm chứng:** `/group [tên|số]`, `/leave`

### Bước thực hiện
1. Trên **Máy 1 (`Phong`)**, tạo và vào nhóm mới:
   ```text
   /group nhom_doan
   ```
2. Trên **Máy 2 (`Phuoc`)** và **Máy 3 (`Minh`)**, đợi 1–3 giây rồi gõ `/group` để thấy nhóm `#nhom_doan` tự động xuất hiện qua UDP, sau đó gõ `/group 1` (hoặc `/group nhom_doan`) để tham gia.
3. Trên **Máy 1**, gõ `/group` để hiển thị danh sách nhóm có đủ 3 thành viên `(3 thành viên: Phong (bạn), Minh, Phuoc) [đang mở]`.
4. Cả 3 máy gửi lần lượt 1 tin nhắn trong nhóm (ví dụ: Phong `"Chào cả nhóm, tối nay 9h tổng duyệt demo nhé!"`, Phuoc `"Ok Phong, mình chuẩn bị xong phần TCP!"`, Minh `"Mình xong phần giao diện rồi!"`).
5. Trên **Máy 2 (`Phuoc`)**, gõ `/leave` để rời nhóm *(Máy 1 hiện thông báo `[*] Phuoc đã rời nhóm #nhom_doan.`)*.
6. Trên **Máy 1**, gõ `/leave` để rời khỏi nhóm, rồi **chụp màn hình cửa sổ Máy 1**.

---

## 6. Ảnh chụp 5: Truyền tệp song song không chặn chat (`/send`) & Thư mục `downloads/`

- **Tên tệp lưu:** `docs/images/demo_5_file_transfer.png`
- **Cú pháp lệnh kiểm chứng:** `/send <đường_dẫn_tệp>`

### Bước thực hiện
1. Trên **Máy 1 (`Phong`)**, gõ `/chat Phuoc`. Trên **Máy 2 (`Phuoc`)**, gõ `/chat Phong`.
2. Trên **Máy 1**, gửi tệp đã chuẩn bị ở Mục 1:
   ```text
   /send tailieu_demo.bin
   ```
3. **Ngay trong lúc thanh tiến độ `[#####-----]` đang chạy** (chưa tới 100%), Máy 1 và Máy 2 nhắn ngay qua lại 1–2 tin nhắn:
   - Máy 1: `Đang gửi tệp 30MB, bạn vẫn nhận được tin chat chứ?`
   - Máy 2: `Vẫn nhận và nhắn lại bình thường nhé!`
4. Đợi thanh tiến độ lên `100% Hoàn tất.` (Máy 2 hiện `[*] Đã nhận tệp từ Phong: tailieu_demo.bin (...) -> downloads\tailieu_demo.bin`).
5. **Chụp ảnh kết quả:**
   - **Cách đẹp nhất:** Trên **Máy 2 (`Phuoc`)** (hoặc chụp ghép 2 cửa sổ cạnh nhau), mở cửa sổ **File Explorer** vào thư mục `downloads\` đặt ngay bên cạnh cửa sổ terminal đang hiện tiến độ/thông báo nhận tệp + tin nhắn chat xen giữa, rồi chụp chung 1 ảnh (`demo_5_file_transfer.png`) để chứng minh cả 2 ý: **không chặn chat** và **lưu đúng tệp, đúng dung lượng**.

---

## 7. Ảnh chụp 6: Xử lý lỗi, Mất kết nối đột ngột / Timeout 10s & Thoát sạch (`/quit`)

- **Tên tệp lưu:** `docs/images/demo_6_error_handling_quit.png`
- **Cú pháp lệnh kiểm chứng:** `/abc` (lệnh sai), `/status busy`, `/send <tệp_không_tồn_tại>`, `/quit`

### Bước thực hiện
1. Trên **Máy 1 (`Phong`)**, mở chat với **Máy 3 (`Minh`)** (`/chat Minh`).
2. Lần lượt gõ 3 lệnh sai để kiểm chứng xử lý lỗi đầu vào:
   ```text
   /abc
   /status busy
   /send khong_ton_tai.pdf
   ```
   *(Chương trình báo lỗi `[!]` rõ ràng kèm cú pháp đúng, không crash.)*
3. **Mô phỏng mất kết nối đột ngột (Crash / Rút mạng):** Bấm nút **X** đóng ngang cửa sổ terminal của **Máy 3 (`Minh`)** (KHÔNG gõ `/quit`).
   - Ngay lập tức, Máy 1 in: `[*] Mất kết nối với Minh. Đã quay lại dấu nhắc chính.`
   - Chờ thêm đúng **~10 giây**, Máy 1 tự động in: `[*] Minh đã ngoại tuyến.` (chứng minh cơ chế timeout 10s của UDP).
4. Cuối cùng, trên **Máy 1**, gõ:
   ```text
   /quit
   ```
   *(Chương trình gửi `GOODBYE` + `BYE|`, in `[*] Đang thoát chương trình...` và thoát sạch về dấu nhắc PowerShell.)*
5. **Chụp màn hình cửa sổ Máy 1** chứa trọn bộ từ lệnh `/abc` đến khi thoát `/quit`.

---

## 8. Sau khi chụp xong 6 ảnh

1. Lưu đủ 6 ảnh vào thư mục `D:\Python\docs\images\` theo đúng tên ở bảng Mục 1 (hoặc gửi trực tiếp 6 ảnh vào cuộc trò chuyện với trợ lý).
2. Nhắn trợ lý cập nhật **Mục 8** trong [BAO_CAO_DO_AN.md](BAO_CAO_DO_AN.md): trợ lý sẽ đọc chính xác từng dòng hiển thị, địa chỉ IP, dung lượng tệp trên 6 ảnh thật của bạn để viết phần **Phân tích kết quả thu được** khớp 100% (giống hệt Mục 7 Wireshark).
