# LAN Chat

Ứng dụng desktop ngang hàng dùng Python, Tkinter và Socket API. Mỗi máy tự tìm người dùng qua UDP và trò chuyện trực tiếp qua TCP.

## Chạy trên Windows

Trong PowerShell, mở thư mục dự án. Lệnh sau mở ba cửa sổ với tên khác nhau và cổng TCP tự chọn.

```powershell
Set-Location 'E:\hcmus năm 2\LANChat_refactor'
.\dist\LANChat-Desktop-Fixed.exe --name Toan
.\dist\LANChat-Desktop-Fixed.exe --name An
.\dist\LANChat-Desktop-Fixed.exe --name Minh
```

Có thể mở EXE trực tiếp, gõ tên rồi nhấn Enter. Để chạy mã nguồn, dùng Python có Tkinter (đã thử với Python 3.12 trên Windows). Chạy mỗi lệnh trong một cửa sổ PowerShell riêng.

```powershell
py lanchat.py --ui --name Toan
py lanchat.py --ui --name An
py lanchat.py --ui --name Minh
```

Để dùng terminal, chạy `py lanchat.py --name Toan --port 5001`. Khi chạy nhiều phiên terminal trên một máy, dùng cổng TCP khác nhau hoặc thêm `--port 0`. Trên hai máy cùng LAN, dùng hai tên khác nhau, cùng cổng UDP (mặc định 9999), cho phép ứng dụng qua Windows Firewall trên mạng riêng. Tùy chọn `--bcast` nhận địa chỉ broadcast của mạng.

## Bàn phím

Gõ vào ô dưới cùng và nhấn **Enter**. Cột trái giữ kết quả lần gọi `/list` gần nhất. Thông báo vào/ra xuất hiện bên phải. Page Up/Down cuộn hội thoại, Ctrl + Page Up/Down cuộn danh sách, Shift + Page Up/Down cuộn thông báo.

| Nhập | Tác dụng |
|---|---|
| `/list` | Hiện số thứ tự, tên, IP và trạng thái. Gõ lại để làm mới. |
| `/chat 1` hoặc `/chat An` | Mở TCP hoặc chuyển về hội thoại đã có. Số lấy từ danh sách vừa hiển thị. |
| `Chào An!` | Gửi văn bản tới người hoặc nhóm đang chọn. |
| `/send "C:\Tai lieu\bao cao.docx"` | Truyền tệp trên kết nối riêng. Bên nhận tự lưu vào `downloads\` trong thư mục làm việc. Tên trùng được thêm hậu tố. |
| `/status away`, `/status online` | Phát trạng thái qua UDP. |
| `/leave` | Đóng phiên chat hoặc rời nhóm hiện tại. |
| `/help`, `/quit` | Xem danh sách lệnh hoặc thoát. |
| `/group An,Minh`, `/group all` | Tính năng trò chuyện nhóm của đồ án. |

Với tệp do bản cũ đăng, dùng `/download <số>` theo thông báo hoặc lịch sử. Với lời mời kiểu cũ, trả lời `y` hoặc `n`. Dùng bản mới ở cả hai đầu khi thử `/send`.

## Phần mạng

- **Hiện diện**. Mỗi 3 giây, mỗi peer gửi một datagram `HELLO|tên|cổng TCP|trạng thái`. Listener ghi IP nguồn và thời điểm nhận bằng đồng hồ monotonic. Sau 10 giây im lặng, lần quét tiếp theo loại peer. Mỗi tên hiển thị cần duy nhất trong LAN.
- **Tin nhắn**. Sau `INTRO|tên|`, khung `MSG|số byte|nội dung UTF-8` đi qua kết nối TCP của hội thoại. Bộ đọc có đệm chờ đủ số byte hoặc phát hiện EOF. Lịch sử SQLite tại `%USERPROFILE%\.lanchat\history.sqlite3` phân theo tên người dùng và hội thoại.
- **Tệp**. Một luồng gửi mở TCP riêng, gửi `INTRO|tên|FILE|tên tệp|kích thước|` rồi truyền dữ liệu theo khối. Bên nhận báo `DONE|` sau khi ghi đủ. Thẻ tệp trên GUI hiển thị trạng thái bằng chữ. Bên nhận xóa tệp dở khi mất kết nối.
- **GUI**. Tk xử lý bàn phím trên luồng chính. Lệnh chạy tuần tự ở luồng nền. GUI đọc sự kiện từ hàng đợi, cập nhật hội thoại và thông báo độc lập với ô nhập. Phần socket dùng khóa khi thay đổi peer, phiên chat và tin chưa đọc.

## Kiểm thử

Trong thư mục dự án, chạy cả hai lệnh. Bài GUI cần phiên Windows có màn hình.

```powershell
py test_lanchat.py
py test_desktop.py
```

Bài socket đo khoảng cách giữa hai gói hiện diện và thời gian hết hạn, kiểm tra đổi trạng thái, lịch sử, tên tệp trùng, chat trong lúc nhận, ngắt giữa chừng và dọn tệp. Bài desktop tạo ba peer loopback cùng một cửa sổ Tk thật, gửi phím Enter, kiểm tra danh sách, chọn đúng người, bản nháp và con trỏ, số chưa đọc, khung TCP gửi từng byte, truyền tệp song song với chat và các lệnh lỗi.

Để demo, mở Toan, An và Minh. Ở Toan, chờ thông báo An vào mạng, gõ `/list` rồi `/chat An`. Ở An và Minh chọn `/chat Toan`. Gõ dở một câu bên Toan, dùng An gửi tin rồi dùng Minh gửi hai tin. Kiểm tra bản nháp, số chưa đọc và chuyển bằng `/chat Minh`. Thử gửi một tệp lớn bằng `/send`, nhắn tiếp khi đang truyền, đối chiếu nội dung trong `downloads\`. Để thử gián đoạn, đóng bên gửi khi đang truyền và kiểm tra thư mục bên nhận.

Để đóng gói lại trên Windows, cài PyInstaller và chạy trong thư mục dự án.

```powershell
py -m pip install pyinstaller
py -m PyInstaller --onefile --windowed --name LANChat-Desktop-Fixed --icon assets/LANChat.ico --add-data "assets;assets" lanchat.py
```
