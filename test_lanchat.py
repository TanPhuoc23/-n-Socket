"""Kiểm thử hai peer qua socket loopback, không cần hai máy."""
import os
import socket
import tempfile
import time
from pathlib import Path

from lanchat import Chat, background, fields, read_field


def wait(check):
    end = time.monotonic() + 5
    while not check():
        assert time.monotonic() < end, "Hết thời gian chờ"
        time.sleep(.02)


def main():
    events = []
    a, b = (Chat(n, events.append) for n in ("An", "Bình"))
    with socket.socket() as listener, socket.socket(type=socket.SOCK_DGRAM) as udp:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        address = listener.getsockname()
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(.2)
        background(a.discover, udp)
        background(b.accept, listener)
        background(b.broadcast, udp, udp.getsockname(), address[1])
        wait(lambda: b.name in a.peers)
        b.command("/status away")
        wait(lambda: a.peers[b.name][1] == "away")
        a.command("/list")
        a.command("/chat 1")
        a.command("Xin chào")
        wait(lambda: b.unread[a.name] == ["Xin chào"])
        b.peers[a.name] = (("127.0.0.1", 1), "online", time.monotonic())
        b.command("/chat An")
        b.command("Mình nghe rõ")
        wait(lambda: "[Bình] Mình nghe rõ" in events)
        with tempfile.TemporaryDirectory() as tmp:
            previous = Path.cwd()
            os.chdir(tmp)
            try:
                source = Path("dữ liệu.bin")
                source.write_bytes(bytes(range(256)) * 1024)
                for reply in ("", "n"):
                    events.clear()
                    a.command('/send "dữ liệu.bin"')
                    wait(lambda: any("Tải về? [y/N]" in line for line in events))
                    assert not Path("downloads").exists()
                    a.command("Chờ trả lời")
                    wait(lambda: "[An] Chờ trả lời" in events)
                    b.command(reply)
                    wait(lambda: any("Người nhận không tải" in line for line in events))
                    assert not Path("downloads").exists()
                for filename in ("dữ liệu.bin", "dữ liệu_1.bin"):
                    events.clear()
                    a.command('/send "dữ liệu.bin"')
                    wait(lambda: any("Tải về? [y/N]" in line for line in events))
                    dest = Path("downloads", filename)
                    assert not dest.exists()
                    b.command("y")
                    wait(lambda: dest.exists() and dest.read_bytes() == source.read_bytes())
                    wait(lambda: any("100%" in line for line in events))
                events.clear()
                with socket.create_connection(address, timeout=5) as partial, partial.makefile("rb") as reader:
                    partial.sendall(fields("INTRO", "An", "OFFER", "broken", 10))
                    wait(lambda: any("Tải về? [y/N]" in line for line in events))
                    b.command("y")
                    assert read_field(reader) == "YES"
                    partial.sendall(b"x")
                    wait(lambda: Path("downloads/broken").exists())
                    a.command("Đang truyền")
                    wait(lambda: "[An] Đang truyền" in events)
                wait(lambda: not Path("downloads/broken").exists())
            finally:
                os.chdir(previous)
        a.command("/leave")
        wait(lambda: b.partner is None)
        for peer in (a, b):
            peer.command("/quit")
            peer.changed.set()
    print("PASS: UDP, status, chat hai chiều, tin chưa đọc, gửi tệp, trùng tên, ngắt tệp và rời chat.")


if __name__ == "__main__":
    main()
