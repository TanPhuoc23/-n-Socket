"""Điểm vào chính của ứng dụng LAN Chat & File Sharing.

Ví dụ chạy:
    python lanchat.py --name Quan
    python lanchat.py --name Minh --port 5001
    python lanchat.py --name Huy --port 5002 --downloads-dir downloads_huy
"""

from __future__ import annotations

import argparse
import getpass
import sys

from lanchat_pkg.cli import LanChatApp, configure_console_utf8
from lanchat_pkg.config import DEFAULT_DOWNLOADS_DIR, DEFAULT_TCP_PORT, DEFAULT_UDP_PORT


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="lanchat.py",
        description="Ứng dụng trò chuyện và chia sẻ tệp ngang hàng (P2P) trong mạng LAN.",
    )
    parser.add_argument(
        "--name",
        "-n",
        type=str,
        default=None,
        help="Tên hiển thị của bạn trong mạng LAN (ví dụ: Quan).",
    )
    parser.add_argument(
        "--port",
        "-p",
        type=int,
        default=None,
        help=f"Cổng TCP để lắng nghe trò chuyện và nhận tệp (mặc định: {DEFAULT_TCP_PORT}).",
    )
    parser.add_argument(
        "--udp-port",
        type=int,
        default=DEFAULT_UDP_PORT,
        help=f"Cổng UDP quảng bá hiện diện (mặc định: {DEFAULT_UDP_PORT}).",
    )
    parser.add_argument(
        "--downloads-dir",
        type=str,
        default=DEFAULT_DOWNLOADS_DIR,
        help=f"Thư mục lưu tệp nhận được (mặc định: {DEFAULT_DOWNLOADS_DIR}).",
    )
    parser.add_argument(
        "--bind-host",
        type=str,
        default="",
        help="Địa chỉ IP để bind socket TCP (mặc định: '' - mọi giao diện mạng).",
    )
    parser.add_argument(
        "--broadcast-addr",
        type=str,
        default=None,
        help="Ghi đè địa chỉ quảng bá UDP (ví dụ: 127.255.255.255 hoặc 192.168.1.255).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_console_utf8()
    args = parse_args(argv)

    name = args.name
    if not name:
        if sys.stdin.isatty():
            try:
                entered = input("Nhập tên hiển thị của bạn: ").strip()
            except (EOFError, KeyboardInterrupt):
                return 0
            name = entered or getpass.getuser()
        else:
            name = getpass.getuser()

    if args.port is not None:
        if not (1 <= args.port <= 65535):
            print("[!] Cổng TCP phải nằm trong khoảng 1..65535.", file=sys.stderr)
            return 2
        tcp_port = args.port
        auto_port_fallback = False
    else:
        tcp_port = DEFAULT_TCP_PORT
        auto_port_fallback = True

    if not (1 <= args.udp_port <= 65535):
        print("[!] Cổng UDP phải nằm trong khoảng 1..65535.", file=sys.stderr)
        return 2

    app = LanChatApp(
        name=name,
        tcp_port=tcp_port,
        udp_port=args.udp_port,
        downloads_dir=args.downloads_dir,
        bind_host=args.bind_host,
        broadcast_addr=args.broadcast_addr,
        auto_port_fallback=auto_port_fallback,
    )

    try:
        app.run_interactive()
    except OSError as exc:
        print(f"[!] Không thể khởi động ứng dụng: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
