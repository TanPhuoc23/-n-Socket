"""Kiểm thử hai peer qua socket loopback, không cần hai máy."""
import os
import socket
import tempfile
import time
from pathlib import Path

from lanchat import Chat, background, fields


def wait(check):
    end = time.monotonic() + 5
    while not check():
        assert time.monotonic() < end, "Hết thời gian chờ"
        time.sleep(.02)


def presence_timing():
    peer = Chat("Đo UDP", lambda _: None)
    with socket.socket(type=socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(4)
        background(peer.broadcast, udp, udp.getsockname(), 5001)
        first = udp.recv(512)
        start = time.monotonic()
        assert udp.recv(512) == first
        elapsed = time.monotonic() - start
        assert 2.5 < elapsed < 3.7
        peer.stopped.set()
        peer.changed.set()
    observer = Chat("Quan sát", lambda _: None)
    with socket.socket(type=socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(.1)
        background(observer.discover, udp)
        udp.sendto(first, udp.getsockname())
        wait(lambda: peer.name in observer.peers)
        start = observer.peers[peer.name][2]
        while peer.name in observer.peers:
            assert time.monotonic() - start < 11.5
            time.sleep(.02)
        lifetime = time.monotonic() - start
        assert lifetime >= 10
        observer.stopped.set()
    print(f"Presence UDP: {elapsed:.2f} s; loại peer sau {lifetime:.2f} s.")


def main():
    presence_timing()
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
                for filename in ("dữ liệu.bin", "dữ liệu_1.bin"):
                    events.clear()
                    a.command('/send "dữ liệu.bin"')
                    dest = Path("downloads", filename)
                    wait(lambda: any("Gửi dữ liệu.bin · Bình · 100%" in line for line in events))
                    assert dest.read_bytes() == source.read_bytes()
                events.clear()
                with socket.create_connection(address, timeout=5) as partial:
                    partial.sendall(fields("INTRO", "An", "FILE", "broken", 10))
                    partial.sendall(b"x")
                    wait(lambda: Path("downloads/broken").exists())
                    a.command("Đang truyền")
                    wait(lambda: "[An] Đang truyền" in events)
                wait(lambda: not Path("downloads/broken").exists())
            finally:
                os.chdir(previous)
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "messages.sqlite3"
            for peer in (a, b):
                peer.enable_history(db)
            a.command("Tin cần lưu")
            wait(lambda: bool(b.history(["dm", "An"])))
            a.command("/group Bình")
            a.command("Tin nhóm")
            group = ["group", "An", "Bình"]
            wait(lambda: bool(b.history(group)))
            reopened = Chat("An", events.append)
            reopened.enable_history(db)
            assert reopened.history(["dm", "Bình"])[0]["body"] == "Tin cần lưu"
            assert reopened.history(group)[0]["sender"] == "An"
            assert reopened.history(["dm", "An"]) == []
        a.command("/leave")
        wait(lambda: b.partner is None)
        for peer in (a, b):
            peer.command("/quit")
            peer.changed.set()
    print("PASS: UDP, status, chat hai chiều, tin chưa đọc, gửi tệp, trùng tên, ngắt tệp và rời chat.")


if __name__ == "__main__":
    main()
