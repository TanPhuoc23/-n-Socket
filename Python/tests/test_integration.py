"""Kiểm thử tích hợp đa phiên bản: UDP discovery, TCP chat đa đối tác, tin chưa đọc,
chat nhóm P2P, truyền tệp song song, xóa tệp nhận dở và chạy 2 tiến trình CLI thật.
"""

import hashlib
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from console import LanChatCLI


def get_free_port(kind):
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_until(predicate, timeout=6.0, interval=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


class TestIntegration(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.udp_port = get_free_port(socket.SOCK_DGRAM)
        self.apps = []

    def tearDown(self):
        for app, _ in reversed(self.apps):
            app.stop()
        self._tmpdir.cleanup()

    def _create_node(self, name, port=0, auto_port=False):
        logs = []
        app = LanChatCLI(
            name=name,
            tcp_port=port or get_free_port(socket.SOCK_STREAM),
            auto_port=auto_port,
            udp_port=self.udp_port,
            downloads_dir=os.path.join(self._tmpdir.name, f"downloads_{name}"),
            broadcast_addr="127.255.255.255",
            output_fn=logs.append,
        )
        app.udp.interval = 0.2
        app.udp.timeout = 3.0
        app.start()
        self.apps.append((app, logs))
        return app, logs

    def test_auto_port_and_explicit_conflict(self):
        """Hai phiên thử cùng cổng. Chỉ phiên bật tự chọn cổng được phép đổi cổng."""
        an, _ = self._create_node("An")
        port = an.state.my_tcp_port
        with self.assertRaises(OSError):
            self._create_node("Chi", port)
        binh, _ = self._create_node("Binh", port, auto_port=True)
        self.assertNotEqual(port, binh.state.my_tcp_port)
        self.assertTrue(wait_until(lambda: an.state.peers and binh.state.peers))
        an.handle_line("/chat Binh")
        self.assertEqual(an.state.partner, an.state.peer_key("127.0.0.1", binh.state.my_tcp_port))

    def test_chat_index_uses_only_last_list(self):
        """Đổi danh sách online giữa hai lần /list không được đổi người mang số 1."""
        app = LanChatCLI("An", output_fn=lambda msg: None)
        state = app.state
        state.peers["b"] = dict(key="b", name="Binh", ip="127.0.0.1", port=5001, status="online")
        self.assertIsNone(state.resolve_peer("1")[0])  # Chưa gõ /list
        binh = state.peers.pop("b")
        app.handle_line("/list")
        state.peers["b"] = binh
        self.assertIsNone(state.resolve_peer("1")[0])  # Lần /list vừa rồi trống
        self.assertEqual(state.resolve_peer("Binh")[0], binh)
        app.handle_line("/list")
        state.peers["a"] = dict(binh, key="a", name="Anh", port=5002)
        self.assertEqual(state.resolve_peer("1")[0], binh)
        del state.peers["b"]
        self.assertIn("ngoại tuyến", state.resolve_peer("1")[1])

    def test_group_index_uses_only_last_group_list(self):
        """Chỉ cho chọn nhóm bằng số sau khi đã gõ /group, không tự đoán nhóm mới."""
        app = LanChatCLI("An", output_fn=lambda msg: None)
        state = app.state
        state.peers["b"] = dict(key="b", name="Binh", ip="127.0.0.1", port=5001, status="online", groups=("nhom2",))
        self.assertIsNone(state.resolve_group("1")[0])  # Chưa gõ /group
        state.peers["b"]["groups"] = ()
        app.handle_line("/group")
        state.peers["b"]["groups"] = ("nhom2",)
        self.assertIsNone(state.resolve_group("1")[0])  # Lần /group gần nhất trống
        app.handle_line("/group")
        state.peers["a"] = dict(key="a", name="Anh", ip="127.0.0.1", port=5002, status="online", groups=("nhom1",))
        self.assertEqual(state.resolve_group("1")[0], "nhom2")

    def test_failed_save_does_not_report_success(self):
        """Bên nhận không thể đổi tên tệp tạm thì bên gửi phải báo lỗi."""
        an, logs = self._create_node("An")
        binh, _ = self._create_node("Binh")
        self.assertTrue(wait_until(lambda: an.state.peers))
        an.handle_line("/chat Binh")
        src = Path(self._tmpdir.name) / "bao cao.txt"
        src.write_bytes(b"abc")
        with patch("tcp.os.replace", side_effect=PermissionError("Khong the luu")):
            an.handle_line(f'/send "{src}"')
            self.assertTrue(wait_until(lambda: any("thất bại" in m or "Hoàn tất" in m for m in logs)))
        self.assertTrue(any("thất bại" in m for m in logs), logs)
        self.assertFalse(any("Hoàn tất" in m for m in logs))
        self.assertEqual(os.listdir(binh.tcp.downloads_dir), [])

    def test_quit_during_receive_deletes_partial_file(self):
        """Giữ kết nối bên gửi mở đến sau khi tiến trình bên nhận thoát."""
        dest = Path(self._tmpdir.name) / "recv"
        port = get_free_port(socket.SOCK_STREAM)
        args = [sys.executable, "lanchat.py", "--name", "An", "--port", str(port),
                "--udp-port", str(self.udp_port), "--broadcast-addr", "127.255.255.255",
                "--downloads-dir", str(dest)]
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, encoding="utf-8") as proc:
            try:
                # Chờ socket lắng nghe sẵn sàng, thay vì đoán thời gian khởi động.
                deadline = time.monotonic() + 5
                while True:
                    try:
                        sender = socket.create_connection(("127.0.0.1", port), timeout=0.4)
                        break
                    except OSError:
                        if proc.poll() is not None or time.monotonic() >= deadline:
                            raise
                        time.sleep(0.05)
                with sender:
                    sender.sendall(b"IDENT|Binh|5001|FILE|demo.txt|12345|abc")
                    self.assertTrue(wait_until(lambda: any(dest.glob("*.part"))))
                    _, err = proc.communicate("/quit\n", timeout=6)
                    self.assertEqual(proc.returncode, 0, err)
                    self.assertEqual(os.listdir(dest), [])
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_multi_partner_chat_and_unread_notifications(self):
        """Tái hiện kịch bản Quan - Minh - Huy trong mục 4.2 của đề bài."""
        quan, qlog = self._create_node("Quan")
        minh, mlog = self._create_node("Minh")
        huy, hlog = self._create_node("Huy")

        self.assertTrue(
            wait_until(lambda: len(quan.state.peers) == 2 and len(minh.state.peers) == 2 and len(huy.state.peers) == 2)
        )

        minh.handle_line("/list")
        minh.handle_line("/chat Huy")
        minh.handle_line("Được, gửi ảnh chụp màn hình cho mình.")
        self.assertTrue(wait_until(lambda: any("Tin nhắn mới từ Minh (1 tin chưa đọc)" in l for l in hlog)))

        quan.handle_line("/chat Minh")
        quan.handle_line("Minh, bạn nhận được slide chưa?")
        quan.handle_line("Cần kiểm tra trước 3 giờ chiều.")

        self.assertTrue(
            wait_until(
                lambda: any("Tin nhắn mới từ Quan (1 tin chưa đọc)" in l for l in mlog)
                and any("Tin nhắn mới từ Quan (2 tin chưa đọc)" in l for l in mlog)
            )
        )

        minh.handle_line("/chat Quan")
        joined_minh = "\n".join(mlog)
        self.assertIn("Đã chuyển sang Quan – 2 tin chưa đọc:", joined_minh)
        self.assertIn("[Quan] Minh, bạn nhận được slide chưa?", joined_minh)
        self.assertIn("[Quan] Cần kiểm tra trước 3 giờ chiều.", joined_minh)

        minh.handle_line("Rồi, mình đang kiểm tra.")
        self.assertTrue(wait_until(lambda: "[Minh] Rồi, mình đang kiểm tra." in qlog))

        quan.handle_line("/leave")
        self.assertIsNone(quan.state.partner)
        self.assertTrue(
            wait_until(
                lambda: minh.state.partner is None
                and any("Quan đã rời khỏi cuộc trò chuyện" in l for l in mlog)
            )
        )

    def test_concurrent_file_transfer_and_chat_plus_collision_and_empty_file(self):
        """Kiểm thử gửi tệp 2 MB song song chat, tệp trùng tên và tệp 0 byte."""
        quan, qlog = self._create_node("Quan")
        minh, mlog = self._create_node("Minh")
        self.assertTrue(wait_until(lambda: len(quan.state.peers) == 1 and len(minh.state.peers) == 1))

        src_file = os.path.join(self._tmpdir.name, "slides.bin")
        payload = os.urandom(2 * 1024 * 1024)
        with open(src_file, "wb") as fp:
            fp.write(payload)
        expected_hash = hashlib.sha256(payload).hexdigest()

        empty_file = os.path.join(self._tmpdir.name, "empty.txt")
        with open(empty_file, "wb"):
            pass

        quan.handle_line("/chat Minh")
        minh.handle_line("/chat Quan")

        quan.handle_line(f"/send {src_file}")
        for idx in range(5):
            quan.handle_line(f"Tin nhắn trong lúc truyền tệp #{idx}")

        self.assertTrue(
            wait_until(lambda: all(f"[Quan] Tin nhắn trong lúc truyền tệp #{i}" in mlog for i in range(5)))
        )

        received_path = os.path.join(minh.tcp.downloads_dir, "slides.bin")
        self.assertTrue(
            wait_until(lambda: os.path.exists(received_path) and os.path.getsize(received_path) == len(payload), timeout=15.0)
        )
        with open(received_path, "rb") as fp:
            self.assertEqual(hashlib.sha256(fp.read()).hexdigest(), expected_hash)

        # Gửi lại cùng tệp -> tự đổi tên slides (1).bin
        quan.handle_line(f"/send {src_file}")
        second_path = os.path.join(minh.tcp.downloads_dir, "slides (1).bin")
        self.assertTrue(
            wait_until(lambda: os.path.exists(second_path) and os.path.getsize(second_path) == len(payload), timeout=15.0)
        )

        # Gửi tệp 0 byte
        quan.handle_line(f"/send {empty_file}")
        empty_received = os.path.join(minh.tcp.downloads_dir, "empty.txt")
        self.assertTrue(wait_until(lambda: os.path.exists(empty_received), timeout=5.0))
        self.assertEqual(os.path.getsize(empty_received), 0)
        self.assertTrue(wait_until(lambda: any("empty.txt" in m and "Hoàn tất" in m for m in qlog)))

    def test_interrupted_file_transfer_deletes_partial_file(self):
        """Kiểm thử mục 5.3: ngắt truyền tệp giữa chừng phải báo lỗi và xóa tệp nhận dở."""
        minh, mlog = self._create_node("Minh")

        raw_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        raw_sock.connect(("127.0.0.1", minh.state.my_tcp_port))
        raw_sock.sendall(b"IDENT|Ghost|6000|FILE|interrupted.bin|100000|" + b"x" * 4096)
        raw_sock.close()

        self.assertTrue(wait_until(lambda: any("Đã xóa tệp nhận dở" in l for l in mlog), timeout=5.0))
        self.assertEqual(os.listdir(minh.tcp.downloads_dir), [])

    def test_error_handling_commands_and_unexpected_disconnect(self):
        """Kiểm thử các tình huống lỗi trong mục 5.3."""
        quan, qlog = self._create_node("Quan")
        minh, mlog = self._create_node("Minh")
        self.assertTrue(wait_until(lambda: len(quan.state.peers) == 1 and len(minh.state.peers) == 1))

        quan.handle_line("/khongtontai")
        self.assertTrue(any("Lệnh không hợp lệ" in l for l in qlog))

        quan.handle_line("/chat NguoiLa")
        self.assertTrue(any("Không tìm thấy người dùng" in l for l in qlog))

        quan.handle_line("/chat Minh")
        quan.handle_line("/send tep_khong_ton_tai_12345.pdf")
        self.assertTrue(any("Không tìm thấy tệp" in l for l in qlog))

        quan.handle_line("/status busy")
        self.assertTrue(any("Cú pháp: /status" in l for l in qlog))

        quan.handle_line("ping")
        self.assertTrue(wait_until(lambda: any("Tin nhắn mới từ Quan" in l for l in mlog)))
        pk = minh.state.peer_key("127.0.0.1", quan.state.my_tcp_port)
        minh_sock = minh.state.chat_socks.get(pk)
        self.assertIsNotNone(minh_sock)
        minh_sock.close()

        self.assertTrue(
            wait_until(
                lambda: quan.state.partner is None and any("Mất kết nối với Minh" in l for l in qlog),
                timeout=4.0,
            )
        )

    def test_chat_by_index_and_raw_netcat_client(self):
        """Kiểm thử /chat <số thứ tự> sau /list và tương thích client thô kiểu netcat."""
        quan, qlog = self._create_node("Quan")
        minh, mlog = self._create_node("Minh")
        self.assertTrue(wait_until(lambda: len(quan.state.peers) == 1 and len(minh.state.peers) == 1))

        quan.handle_line("/list")
        quan.handle_line("/chat 1")
        quan.handle_line("Mở chat bằng số thứ tự!")
        self.assertTrue(wait_until(lambda: any("Tin nhắn mới từ Quan (1 tin chưa đọc)" in l for l in mlog)))

        nc_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        nc_sock.connect(("127.0.0.1", quan.state.my_tcp_port))
        nc_sock.sendall(b"MSG|11|hello_nc_ok\r\nBYE|\r\n")
        nc_sock.close()

        self.assertTrue(wait_until(lambda: "[Minh] hello_nc_ok" in qlog))

    def test_group_chat_discovery_unread_file_transfer_and_leave(self):
        """Kiểm thử chat nhóm P2P: /group, /group <tên|số>, tin chưa đọc, gửi tệp nhóm, /leave."""
        quan, qlog = self._create_node("Quan")
        minh, mlog = self._create_node("Minh")
        huy, hlog = self._create_node("Huy")

        self.assertTrue(
            wait_until(lambda: len(quan.state.peers) == 2 and len(minh.state.peers) == 2 and len(huy.state.peers) == 2)
        )

        quan.handle_line("/group nhom1")
        minh.handle_line("/group nhom1")
        self.assertTrue(wait_until(lambda: len(huy.state.list_groups(snapshot=False)) == 1))
        huy.handle_line("/group")
        huy.handle_line("/group 1")

        self.assertTrue(
            wait_until(
                lambda: len(quan.state.group_members("nhom1")) == 2
                and len(minh.state.group_members("nhom1")) == 2
                and len(huy.state.group_members("nhom1")) == 2
            )
        )

        quan.handle_line("/group")
        joined_q = "\n".join(qlog)
        self.assertIn("#nhom1 (3 thành viên:", joined_q)
        self.assertIn("Minh", joined_q)
        self.assertIn("Huy", joined_q)

        quan.handle_line("Chào cả nhóm #nhom1!")
        self.assertTrue(
            wait_until(lambda: "[#nhom1 | Quan] Chào cả nhóm #nhom1!" in mlog and "[#nhom1 | Quan] Chào cả nhóm #nhom1!" in hlog)
        )

        huy.handle_line("/chat Quan")
        minh.handle_line("Mọi người kiểm tra slide chưa?")
        minh.handle_line("Tối nay 9h họp nhóm nhé!")

        self.assertTrue(
            wait_until(
                lambda: "[#nhom1 | Minh] Tối nay 9h họp nhóm nhé!" in qlog
                and any("Tin nhắn mới trong nhóm #nhom1 từ Minh (2 tin chưa đọc)" in l for l in hlog)
            )
        )

        huy.handle_line("/group 1")
        huy_text = "\n".join(hlog)
        self.assertIn("2 tin chưa đọc:", huy_text)
        self.assertIn("[#nhom1 | Minh] Mọi người kiểm tra slide chưa?", huy_text)
        self.assertIn("[#nhom1 | Minh] Tối nay 9h họp nhóm nhé!", huy_text)

        # Gửi tệp cho cả nhóm #nhom1 -> Minh và Huy đều nhận đúng SHA-256
        grp_file = os.path.join(self._tmpdir.name, "group_slides.bin")
        grp_payload = os.urandom(256 * 1024)
        with open(grp_file, "wb") as fp:
            fp.write(grp_payload)
        expected_hash = hashlib.sha256(grp_payload).hexdigest()

        quan.handle_line(f"/send {grp_file}")
        for peer_app in (minh, huy):
            dst = os.path.join(peer_app.tcp.downloads_dir, "group_slides.bin")
            self.assertTrue(
                wait_until(lambda p=dst: os.path.exists(p) and os.path.getsize(p) == len(grp_payload), timeout=10.0)
            )
            with open(dst, "rb") as fp:
                self.assertEqual(hashlib.sha256(fp.read()).hexdigest(), expected_hash)

        # Rời nhóm bằng /leave
        huy.handle_line("/leave")
        self.assertTrue(
            wait_until(
                lambda: len(quan.state.group_members("nhom1")) == 1
                and any("Huy đã rời khỏi nhóm #nhom1" in l for l in qlog)
            )
        )
        quan.handle_line("Tin riêng sau khi Huy đã rời nhóm")
        self.assertTrue(wait_until(lambda: "[#nhom1 | Quan] Tin riêng sau khi Huy đã rời nhóm" in mlog))
        time.sleep(0.3)
        self.assertFalse(any("Tin riêng sau khi Huy đã rời nhóm" in l for l in hlog))

    def test_cli_subprocesses_end_to_end(self):
        """Chạy 2 tiến trình lanchat.py thật song song qua CLI."""
        udp_port = get_free_port(socket.SOCK_DGRAM)
        port_a = get_free_port(socket.SOCK_STREAM)
        port_b = get_free_port(socket.SOCK_STREAM)
        dl_a = os.path.join(self._tmpdir.name, "sub_dl_a")
        dl_b = os.path.join(self._tmpdir.name, "sub_dl_b")
        script = os.path.abspath("lanchat.py")

        proc_a = subprocess.Popen(
            [sys.executable, script, "--name", "Alice", "--port", str(port_a), "--udp-port", str(udp_port), "--downloads-dir", dl_a, "--broadcast-addr", "127.255.255.255"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        )
        proc_b = subprocess.Popen(
            [sys.executable, script, "--name", "Bob", "--port", str(port_b), "--udp-port", str(udp_port), "--downloads-dir", dl_b, "--broadcast-addr", "127.255.255.255"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        )
        try:
            time.sleep(1.5)
            proc_a.stdin.write("/list\n/chat Bob\nChào Bob từ tiến trình thật!\n")
            proc_a.stdin.flush()
            time.sleep(1.0)
            proc_b.stdin.write("/chat Alice\nChào Alice!\n/quit\n")
            proc_b.stdin.flush()
            time.sleep(0.8)
            proc_a.stdin.write("/quit\n")
            proc_a.stdin.flush()

            out_a, err_a = proc_a.communicate(timeout=8)
            out_b, err_b = proc_b.communicate(timeout=8)

            self.assertEqual(proc_a.returncode, 0, f"stderr A: {err_a}")
            self.assertEqual(proc_b.returncode, 0, f"stderr B: {err_b}")
            self.assertIn("Bob", out_a)
            self.assertIn("[Bob] Chào Alice!", out_a)
            self.assertIn("[Alice] Chào Bob từ tiến trình thật!", out_b)
        finally:
            for p in (proc_a, proc_b):
                if p.poll() is None:
                    p.kill()
                    p.wait()


if __name__ == "__main__":
    unittest.main()
