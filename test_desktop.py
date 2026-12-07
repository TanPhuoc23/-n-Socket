"""Nghiệm thu GUI bằng phím Enter, ba peer TCP loopback và presence UDP."""
import os
import queue
import socket
import tempfile
import time
import tkinter as tk
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from unittest.mock import patch

import lanchat
from lanchat import Chat, background, fields
from lanchat_desktop import Desktop


def main():
    with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
        previous = Path.cwd()
        os.chdir(temp)
        stack.callback(os.chdir, previous)
        events = queue.Queue()
        a,b,c = Chat("Toàn",events.put), Chat("An",print), Chat("Minh",print)
        addresses = {}
        for peer in (a,b,c):
            peer.enable_history(Path(temp)/"history.sqlite3")
            listener = stack.enter_context(socket.socket())
            listener.bind(("127.0.0.1",0))
            listener.listen()
            addresses[peer.name] = listener.getsockname()
            background(peer.accept,listener)
            stack.callback(peer.stopped.set)
        udp = stack.enter_context(socket.socket(type=socket.SOCK_DGRAM))
        udp.bind(("127.0.0.1",0))
        udp.settimeout(.2)
        background(a.discover,udp)
        root = tk.Tk()
        stack.callback(root.destroy)
        app = Desktop(root,a,None,events)
        app.tick()

        def wait(check):
            end = time.monotonic()+6
            while time.monotonic()<end:
                root.update()
                if check():
                    return
                time.sleep(.01)
            raise AssertionError(str(check.__code__.co_firstlineno))

        def enter(line):
            app.entry.delete(0,"end")
            app.entry.insert(0,line)
            app.entry.event_generate("<Return>")

        def contents(widget):
            parts = [widget.get("1.0","end-1c")]
            for path in widget.window_names():
                tile = root.nametowidget(path)
                parts.extend(tile.itemcget(item,"text") for item in tile.find_all()
                             if tile.type(item)=="text")
            return "\n".join(parts)

        for peer in (b,c):
            peer.peers[a.name] = (addresses[a.name],"online",time.monotonic())
            udp.sendto(f"HELLO|{peer.name}|{addresses[peer.name][1]}|online".encode(),udp.getsockname())
        wait(lambda: len(a.peers)==2 and root.focus_get()==app.entry)
        assert contents(app.people)=="" and app.empty.winfo_ismapped()
        enter("/chat 1")
        wait(lambda: "Số thứ tự" in contents(app.notice))
        enter("/list")
        wait(lambda: "2. Minh" in contents(app.people))
        assert "127.0.0.1" in contents(app.people)
        enter("/chat 1")
        wait(lambda: app.room==["dm","An"])
        app.entry.insert(0,"đang gõ dở")
        app.entry.icursor(3)
        b.command("/chat Toàn")
        b.command("Chào Toàn")
        wait(lambda: "Chào Toàn" in contents(app.history))
        def bubble_x(message):
            for path in app.history.window_names():
                tile = root.nametowidget(path)
                text_items = [i for i in tile.find_all() if tile.type(i) == "text"]
                if any(tile.itemcget(i, "text") == message for i in text_items):
                    assert any(tile.type(i) == "polygon" for i in tile.find_all())
                    return tile.winfo_x()
            raise AssertionError(f"Tin nhắn chưa được đóng khung: {message}")
        received_x = bubble_x("Chào Toàn")
        assert app.entry.get()=="đang gõ dở" and app.entry.index("insert")==3
        enter("Tin gửi có khung")
        wait(lambda: "Tin gửi có khung" in contents(app.history))
        root.update_idletasks()
        assert bubble_x("Tin gửi có khung") > received_x
        c.command("/chat Toàn")
        c.command("Một")
        c.command("Hai")
        wait(lambda: "2 tin chưa đọc" in contents(app.notice))
        assert "Một" not in contents(app.history)
        enter("/chat Minh")
        wait(lambda: "Một" in contents(app.history) and "Hai" in contents(app.history))
        assert not a.unread.get(c.name)

        # Dừng sau khối đầu để chứng minh tin nhắn đến trước khi tệp hoàn tất.
        started, resume = Event(),Event()
        original = lanchat.transfer
        def slow(reader,write,size,progress=None):
            def send(block):
                write(block)
                if getattr(reader,"name",None)=="bản thử.bin":
                    started.set()
                    assert resume.wait(5)
            original(reader,send,size,progress)
        source = Path("bản thử.bin")
        source.write_bytes(bytes(range(256))*1024)
        with patch("lanchat.transfer",slow):
            enter('/send "bản thử.bin"')
            wait(started.is_set)
            enter("Tin trong lúc gửi")
            wait(lambda: any(r["body"]=="Tin trong lúc gửi" for r in c.history(["dm",a.name])))
            resume.set()
            wait(lambda: any(tile.itemcget(item,"text")=="Đã gửi tệp"
                             for tile,item in app.cards.values()))
        assert (Path("downloads")/source).read_bytes()==source.read_bytes()
        with socket.create_connection(addresses[a.name]) as sock:
            payload="Từng byte".encode()
            for byte in fields("INTRO","Minh","MSG",len(payload))+payload:
                sock.sendall(bytes([byte]))
            wait(lambda: "Từng byte" in contents(app.history))
        enter('/send "không có.bin"')
        wait(lambda: "Không tìm thấy tệp" in contents(app.notice))
        enter("/status invalid")
        wait(lambda: "Lệnh hoặc đối số" in contents(app.notice))
        enter("/leave")
        wait(lambda: app.room is None)
        with a.lock:
            del a.peers[b.name]
        enter("/chat 1")
        wait(lambda: "An chưa trực tuyến" in contents(app.notice))
        assert a.partner is None and "1. An" in contents(app.people)
        enter("/list")
        wait(lambda: "1. Minh" in contents(app.people))
        enter("/help")
        wait(lambda: "/status" in contents(app.history))
        enter("/quit")
        wait(a.stopped.is_set)
        app.close()
        for peer in (a,b,c):
            for name in list(peer.chats):
                peer.drop(name)
    print("PASS: GUI bàn phím, snapshot /list, 3 peer, con trỏ, tin chưa đọc, framing, vừa gửi tệp vừa chat.")


if __name__=="__main__":
    main()
