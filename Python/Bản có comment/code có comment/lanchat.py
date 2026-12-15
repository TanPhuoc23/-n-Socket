"""[THÀNH VIÊN 3 - ĐIỂM KHỞI CHẠY] Phân tích tham số dòng lệnh và chạy `LanChatCLI`.

Ví dụ chạy:
    py lanchat.py --name Quan
    py lanchat.py --name Minh --port 5001 --downloads-dir downloads_minh

[LƯU Ý WINDOWS]: Không đặt dòng `#!/usr/bin/env python3` ở đầu tệp để tránh `py.exe`
gọi nhầm alias Microsoft Store bị khóa trên Windows.
"""

import argparse
import getpass
import sys

from console import LanChatCLI
from udp import UDP_PORT


def main():
    parser = argparse.ArgumentParser(description="Ứng dụng trò chuyện & chia sẻ tệp mạng LAN (TCP/UDP).")
    parser.add_argument("--name", "-n", default=None, help="Tên hiển thị trong mạng LAN")
    parser.add_argument("--port", "-p", type=int, default=None, help="Cổng TCP lắng nghe (mặc định: 5000)")
    parser.add_argument("--udp-port", type=int, default=UDP_PORT, help="Cổng UDP quảng bá (mặc định: 9999)")
    parser.add_argument("--downloads-dir", default="downloads", help="Thư mục lưu tệp nhận")
    parser.add_argument("--broadcast-addr", default=None, help="Ghi đè địa chỉ quảng bá UDP")
    args = parser.parse_args()

    # Nếu không truyền --name thì hỏi trực tiếp trên màn hình (hoặc lấy tên tài khoản máy)
    name = args.name or (input("Nhập tên của bạn: ").strip() if sys.stdin.isatty() else "") or getpass.getuser()
    tcp_port = 5000 if args.port is None else args.port
    if not (1 <= tcp_port <= 65535 and 1 <= args.udp_port <= 65535):
        print("[!] Cổng TCP/UDP phải trong khoảng 1..65535.", file=sys.stderr)
        return 2

    # Nếu người dùng không ép --port, bật auto_port=True để tự nhảy sang 5001, 5002... nếu 5000 đang bận
    app = LanChatCLI(
        name=name,
        tcp_port=tcp_port,
        udp_port=args.udp_port,
        downloads_dir=args.downloads_dir,
        broadcast_addr=args.broadcast_addr,
        auto_port=(args.port is None),
    )
    try:
        app.run()
    except OSError as exc:
        print(f"[!] Không thể khởi động: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
