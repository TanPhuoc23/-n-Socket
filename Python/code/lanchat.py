"""Điểm khởi chạy ứng dụng LAN Chat & File Sharing (Bản rút gọn 3 file cho 3 thành viên).

Ví dụ chạy:
    py lanchat.py --name Quan
    py lanchat.py --name Minh --port 5001 --downloads-dir downloads_minh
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

    name = args.name or (input("Nhập tên của bạn: ").strip() if sys.stdin.isatty() else "") or getpass.getuser()
    tcp_port = 5000 if args.port is None else args.port
    if not (1 <= tcp_port <= 65535 and 1 <= args.udp_port <= 65535):
        print("[!] Cổng TCP/UDP phải trong khoảng 1..65535.", file=sys.stderr)
        return 2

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
