# LAN Chat

Đồ án lập trình socket bằng Python. Hai người dùng trên cùng mạng LAN có thể tìm nhau, nhắn tin và gửi tệp trực tiếp. Chương trình chạy trong terminal và dùng thư viện chuẩn của Python.

## Chạy trên hai máy

Cài Python 3.8 trở lên. Đặt `lanchat.py` trên hai máy cùng mạng LAN hoặc Wi-Fi và mở terminal trong thư mục chứa file. Trên Windows có thể dùng `py` thay cho `python`.

Máy thứ nhất:

```powershell
python lanchat.py --name An --port 5001
```

Máy thứ hai:

```powershell
python lanchat.py --name Binh --port 5002
```

Đặt tên khác nhau cho mỗi phiên. Nếu Windows hỏi quyền tường lửa, cho phép Python giao tiếp trên mạng riêng đang dùng. Hai bên dùng cùng cổng UDP (mặc định 9999). Nếu mạng yêu cầu địa chỉ broadcast riêng, truyền `--bcast <địa chỉ broadcast>`.

## Các lệnh trong terminal

| Cú pháp | Tác dụng |
| --- | --- |
| `/list` | Xem người đang trực tuyến |
| `/chat Binh` hoặc `/chat 1` | Chọn người trò chuyện theo tên hoặc số từ `/list` |
| `Xin chào!` | Gửi tin nhắn đến đối tác đang chọn |
| `/send "C:\Tai lieu\slide.pdf"` | Đề nghị gửi tệp cho đối tác |
| `y` | Đồng ý tải khi thấy câu hỏi `Tải về? [y/N]` |
| `n` hoặc Enter khi để trống | Từ chối lời mời tải |
| `/status away` hoặc `/status online` | Đổi trạng thái |
| `/leave` | Rời cuộc trò chuyện |
| `/help` | Xem lại danh sách lệnh |
| `/quit` | Thoát |

Lời mời hiển thị tên và dung lượng tệp trước. Nội dung chỉ được gửi sau khi người nhận trả lời `y`. Lời mời hết hạn sau 45 giây. Tệp đã nhận nằm trong thư mục `downloads/` bên dưới thư mục đang chạy chương trình. Tệp trùng tên được thêm hậu tố như `_1`. Hai bên cần cùng dùng phiên bản có xác nhận để gửi tệp.

## Cách hoạt động

- **UDP** phát gói `HELLO` mỗi 3 giây để chia sẻ tên, cổng TCP và trạng thái. Một người sẽ biến mất khỏi danh sách sau khoảng 10 giây không nhận được thông báo.
- **TCP** truyền tin nhắn UTF-8. Header `MSG` mang số byte để phía nhận đọc đủ một tin.
- **Gửi tệp** dùng một kết nối TCP riêng. Bên gửi gửi `OFFER` và chờ `YES`, nên hai người vẫn có thể chat trong lúc chờ xác nhận hoặc truyền tệp.

## Kiểm thử trên một máy

Để kiểm tra qua loopback mà không cần Wi-Fi thứ hai, đặt cả `lanchat.py` và `test_lanchat.py` trong cùng thư mục rồi chạy:

```powershell
python test_lanchat.py
```

Bộ kiểm thử bao gồm phát hiện người dùng, trò chuyện hai chiều, tin chưa đọc, xác nhận và từ chối tệp, xử lý tên trùng và dọn tệp nhận dở.
