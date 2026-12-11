"""Kiểm thử tích hợp đa phiên bản: UDP discovery, TCP chat đa đối tác,
tin nhắn chưa đọc, truyền tệp đồng thời khi chat, xóa tệp nhận dở và CLI subprocess.
"""

from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from lanchat_pkg.cli import LanChatApp
from lanchat_pkg.protocol import encode_file_header, encode_ident


def get_free_port(kind: int) -> int:
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_until(predicate, timeout: float = 6.0, interval: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


class CapturingLanChatApp(LanChatApp):
    """Biến thể LanChatApp lưu toàn bộ đầu ra vào danh sách để kiểm chứng tự động."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.logs: list[str] = []

    def output(self, message: str) -> None:
        with self._print_lock:
            self.logs.append(message)


class TestIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.udp_port = get_free_port(socket.SOCK_DGRAM)
        self.apps: list[CapturingLanChatApp] = []

    def tearDown(self) -> None:
        for app in reversed(self.apps):
            app.stop()
        self._tmpdir.cleanup()

    def _create_node(self, name: str) -> CapturingLanChatApp:
        tcp_port = get_free_port(socket.SOCK_STREAM)
        dl_dir = os.path.join(self._tmpdir.name, f"downloads_{name}")
        app = CapturingLanChatApp(
            name=name,
            tcp_port=tcp_port,
            udp_port=self.udp_port,
            downloads_dir=dl_dir,
            broadcast_addr="127.255.255.255",
        )
        # Giảm chu kỳ broadcast để bộ kiểm thử chạy nhanh hơn
        app.discovery.broadcast_interval = 0.2
        app.discovery.peer_timeout = 3.0
        app.start()
        self.apps.append(app)
        return app

    def test_multi_partner_chat_and_unread_notifications(self) -> None:
        """Tái hiện đúng kịch bản Quan - Minh - Huy trong mục 4.2 của đề bài."""
        quan = self._create_node("Quan")
        minh = self._create_node("Minh")
        huy = self._create_node("Huy")

        self.assertTrue(
            wait_until(
                lambda: (
                    quan.state.online_count() == 2
                    and minh.state.online_count() == 2
                    and huy.state.online_count() == 2
                ),
                timeout=4.0,
            ),
            "3 nút không phát hiện đủ nhau qua UDP broadcast.",
        )

        # Minh đang trò chuyện với Huy
        minh.handle_line("/list")
        minh.handle_line("/chat Huy")
        minh.handle_line("Được, gửi ảnh chụp màn hình cho mình.")
        self.assertTrue(
            wait_until(
                lambda: any("Tin nhắn mới từ Minh (1 tin chưa đọc)" in line for line in huy.logs)
            )
        )

        # Trong lúc Minh đang chat với Huy, Quan mở chat với Minh và gửi 2 tin nhắn
        quan.handle_line("/chat Minh")
        quan.handle_line("Minh, bạn nhận được slide chưa?")
        quan.handle_line("Cần kiểm tra trước 3 giờ chiều.")

        self.assertTrue(
            wait_until(
                lambda: (
                    any("Tin nhắn mới từ Quan (1 tin chưa đọc)" in line for line in minh.logs)
                    and any("Tin nhắn mới từ Quan (2 tin chưa đọc)" in line for line in minh.logs)
                )
            ),
            f"Minh không nhận đủ thông báo chưa đọc: {minh.logs}",
        )

        # Minh chuyển sang Quan -> phải hiển thị cả 2 tin chưa đọc
        minh.handle_line("/chat Quan")
        joined_minh = "\n".join(minh.logs)
        self.assertIn("Đã chuyển sang Quan – 2 tin chưa đọc:", joined_minh)
        self.assertIn("[Quan] Minh, bạn nhận được slide chưa?", joined_minh)
        self.assertIn("[Quan] Cần kiểm tra trước 3 giờ chiều.", joined_minh)

        # Minh trả lời Quan -> Quan nhận ngay lập tức trên kết nối hiện có
        minh.handle_line("Rồi, mình đang kiểm tra.")
        self.assertTrue(
            wait_until(lambda: "[Minh] Rồi, mình đang kiểm tra." in quan.logs),
            f"Quan không nhận được tin phản hồi từ Minh: {quan.logs}",
        )

        # Kiểm thử /leave -> gửi BYE| và đưa cả hai về dấu nhắc chính
        quan.handle_line("/leave")
        self.assertIsNone(quan.state.get_current_partner()[0])
        self.assertTrue(
            wait_until(
                lambda: minh.state.get_current_partner()[0] is None
                and any("Quan đã rời khỏi cuộc trò chuyện" in line for line in minh.logs)
            )
        )

    def test_concurrent_file_transfer_and_chat_plus_collision_and_empty_file(self) -> None:
        """Kiểm thử gửi tệp 2 MB đồng thời với chat, tệp trùng tên và tệp 0 byte."""
        quan = self._create_node("Quan")
        minh = self._create_node("Minh")

        self.assertTrue(
            wait_until(lambda: quan.state.online_count() == 1 and minh.state.online_count() == 1)
        )

        # Tạo tệp nhị phân 2 MB
        src_file = os.path.join(self._tmpdir.name, "slides.bin")
        payload = os.urandom(2 * 1024 * 1024)
        with open(src_file, "wb") as fp:
            fp.write(payload)
        expected_hash = hashlib.sha256(payload).hexdigest()

        # Tạo tệp rỗng 0 byte
        empty_file = os.path.join(self._tmpdir.name, "empty.txt")
        with open(empty_file, "wb"):
            pass

        quan.handle_line("/chat Minh")
        minh.handle_line("/chat Quan")

        # Gửi tệp 2 MB trong luồng nền và đồng thời gửi tin nhắn trò chuyện
        done_event = threading.Event()
        result_box: list[bool] = []
        ok, _ = quan.transport.start_file_send(
            src_file,
            on_done=lambda success, _msg: (result_box.append(success), done_event.set()),
        )
        self.assertTrue(ok)

        # Gửi tin nhắn chat ngay trong khi đang truyền tệp
        for idx in range(5):
            quan.handle_line(f"Tin nhắn trong lúc truyền tệp #{idx}")

        self.assertTrue(done_event.wait(timeout=15.0), "Truyền tệp 2 MB quá thời gian.")
        self.assertEqual(result_box, [True])

        # Kiểm tra toàn bộ 5 tin nhắn đều đã tới Minh
        self.assertTrue(
            wait_until(
                lambda: all(
                    f"[Quan] Tin nhắn trong lúc truyền tệp #{i}" in minh.logs for i in range(5)
                )
            )
        )

        # Xác minh tệp nhận được trong downloads/ khớp SHA-256 tuyệt đối
        received_path = os.path.join(minh.transport.downloads_dir, "slides.bin")
        self.assertTrue(wait_until(lambda: os.path.exists(received_path)))
        with open(received_path, "rb") as fp:
            actual_hash = hashlib.sha256(fp.read()).hexdigest()
        self.assertEqual(actual_hash, expected_hash)

        # Gửi lại cùng tệp -> phải tự động đổi tên thành slides (1).bin, không ghi đè
        done_event2 = threading.Event()
        quan.transport.start_file_send(
            src_file,
            on_done=lambda _ok, _msg: done_event2.set(),
        )
        self.assertTrue(done_event2.wait(timeout=15.0))
        second_path = os.path.join(minh.transport.downloads_dir, "slides (1).bin")
        self.assertTrue(wait_until(lambda: os.path.exists(second_path)))

        # Gửi tệp 0 byte
        done_empty = threading.Event()
        quan.transport.start_file_send(
            empty_file,
            on_done=lambda _ok, _msg: done_empty.set(),
        )
        self.assertTrue(done_empty.wait(timeout=5.0))
        empty_received = os.path.join(minh.transport.downloads_dir, "empty.txt")
        self.assertTrue(wait_until(lambda: os.path.exists(empty_received)))
        self.assertEqual(os.path.getsize(empty_received), 0)

    def test_interrupted_file_transfer_deletes_partial_file(self) -> None:
        """Kiểm thử mục 5.3: truyền tệp bị ngắt giữa chừng phải hiển thị lỗi và xóa tệp nhận dở."""
        minh = self._create_node("Minh")

        raw_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        raw_sock.connect(("127.0.0.1", minh.state.my_tcp_port))
        raw_sock.sendall(encode_ident("Ghost", 6000))
        raw_sock.sendall(encode_file_header("interrupted.bin", 100_000))
        raw_sock.sendall(b"x" * 4096)  # Chỉ gửi 4 KB rồi ngắt đột ngột
        raw_sock.close()

        self.assertTrue(
            wait_until(
                lambda: any("Đã xóa tệp nhận dở" in line for line in minh.logs),
                timeout=5.0,
            ),
            f"Không thấy thông báo xóa tệp nhận dở: {minh.logs}",
        )
        # Thư mục downloads không còn bất kỳ tệp .part hay interrupted.bin nào
        self.assertEqual(os.listdir(minh.transport.downloads_dir), [])

    def test_error_handling_commands_and_unexpected_disconnect(self) -> None:
        """Kiểm thử các tình huống lỗi trong mục 5.3."""
        quan = self._create_node("Quan")
        minh = self._create_node("Minh")
        self.assertTrue(wait_until(lambda: quan.state.online_count() == 1))

        # Lệnh không hợp lệ
        quan.handle_line("/khongtontai")
        self.assertTrue(any("Lệnh không hợp lệ" in line for line in quan.logs))

        # Kết nối tới người dùng không tồn tại / ngoại tuyến
        quan.handle_line("/chat NguoiLa")
        self.assertTrue(any("Không tìm thấy người dùng" in line for line in quan.logs))

        # Gửi tệp không tồn tại
        quan.handle_line("/chat Minh")
        quan.handle_line("/send tep_khong_ton_tai_12345.pdf")
        self.assertTrue(any("Không tìm thấy tệp" in line for line in quan.logs))

        # Trạng thái không hợp lệ
        quan.handle_line("/status busy")
        self.assertTrue(any("Trạng thái không hợp lệ" in line for line in quan.logs))

        # Mô phỏng Minh bị ngắt đột ngột socket TCP mà không gửi BYE
        minh_sock = minh.state.get_chat_socket(minh.state.make_peer_key("127.0.0.1", quan.state.my_tcp_port))
        if minh_sock is None:
            # Gửi 1 tin nhắn để phía Minh đăng ký socket chat
            quan.handle_line("ping")
            self.assertTrue(wait_until(lambda: any("Tin nhắn mới từ Quan" in l for l in minh.logs)))
            minh_sock = minh.state.get_chat_socket(
                minh.state.make_peer_key("127.0.0.1", quan.state.my_tcp_port)
            )
        self.assertIsNotNone(minh_sock)
        assert minh_sock is not None
        minh_sock.close()

        self.assertTrue(
            wait_until(
                lambda: quan.state.get_current_partner()[0] is None
                and any("Mất kết nối với Minh" in line for line in quan.logs),
                timeout=4.0,
            ),
            f"Quan không quay lại dấu nhắc chính sau khi Minh ngắt kết nối: {quan.logs}",
        )

    def test_chat_by_index_and_raw_netcat_client(self) -> None:
        """Kiểm thử /chat <số thứ tự> sau /list và tương thích client thô kiểu netcat (không gửi IDENT)."""
        quan = self._create_node("Quan")
        minh = self._create_node("Minh")
        self.assertTrue(
            wait_until(lambda: quan.state.online_count() == 1 and minh.state.online_count() == 1)
        )

        # Chọn đối tác bằng số thứ tự 1 sau lệnh /list
        quan.handle_line("/list")
        quan.handle_line("/chat 1")
        quan.handle_line("Mở chat bằng số thứ tự!")
        self.assertTrue(
            wait_until(lambda: any("Tin nhắn mới từ Quan (1 tin chưa đọc)" in l for l in minh.logs))
        )

        # Client thô kiểu netcat gửi trực tiếp MSG và BYE không có IDENT
        nc_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        nc_sock.connect(("127.0.0.1", quan.state.my_tcp_port))
        nc_sock.sendall(b"MSG|11|hello_nc_ok\r\nBYE|\r\n")
        nc_sock.close()

        self.assertTrue(
            wait_until(lambda: "[Minh] hello_nc_ok" in quan.logs),
            f"Không nhận được tin nhắn từ client thô kiểu netcat: {quan.logs}",
        )

    def test_group_chat_discovery_unread_file_transfer_and_leave(self) -> None:
        """Kiểm thử chat nhóm P2P: tạo/tham gia nhóm, tin chưa đọc, gửi tệp cho cả nhóm và rời nhóm."""
        quan = self._create_node("Quan")
        minh = self._create_node("Minh")
        huy = self._create_node("Huy")

        self.assertTrue(
            wait_until(
                lambda: (
                    quan.state.online_count() == 2
                    and minh.state.online_count() == 2
                    and huy.state.online_count() == 2
                ),
                timeout=4.0,
            )
        )

        # Quân tạo nhóm bằng /group nhom1, Minh vào bằng tên, Huy xem /group rồi vào bằng số thứ tự 1
        quan.handle_line("/group nhom1")
        minh.handle_line("/group nhom1")
        self.assertTrue(
            wait_until(lambda: len(huy.state.list_all_groups(record_snapshot=False)) == 1, timeout=4.0)
        )
        huy.handle_line("/group")
        huy.handle_line("/group 1")

        # Chờ đồng bộ danh sách thành viên nhóm qua UDP HELLO
        self.assertTrue(
            wait_until(
                lambda: (
                    len(quan.state.get_group_members("nhom1")) == 2
                    and len(minh.state.get_group_members("nhom1")) == 2
                    and len(huy.state.get_group_members("nhom1")) == 2
                ),
                timeout=4.0,
            ),
            "Không đồng bộ đủ 3 thành viên nhóm #nhom1 qua UDP.",
        )

        # Kiểm tra lệnh /group hiển thị danh sách nhóm và đầy đủ tên 3 thành viên
        quan.handle_line("/group")
        joined_quan_logs = "\n".join(quan.logs)
        self.assertIn("#nhom1 (3 thành viên:", joined_quan_logs)
        self.assertIn("Minh", joined_quan_logs)
        self.assertIn("Huy", joined_quan_logs)

        # Quân gửi tin nhắn vào nhóm -> cả Minh và Huy nhận ngay lập tức
        quan.handle_line("Chào cả nhóm #nhom1!")
        self.assertTrue(
            wait_until(
                lambda: (
                    "[#nhom1 | Quan] Chào cả nhóm #nhom1!" in minh.logs
                    and "[#nhom1 | Quan] Chào cả nhóm #nhom1!" in huy.logs
                )
            ),
            f"Minh/Huy không nhận được tin nhóm. Minh={minh.logs}, Huy={huy.logs}",
        )

        # Huy chuyển sang chat 1-1 với Quan, trong khi Minh gửi 2 tin vào nhóm #nhom1
        huy.handle_line("/chat Quan")
        minh.handle_line("Mọi người kiểm tra slide chưa?")
        minh.handle_line("Tối nay 9h họp nhóm nhé!")

        self.assertTrue(
            wait_until(
                lambda: (
                    "[#nhom1 | Minh] Tối nay 9h họp nhóm nhé!" in quan.logs
                    and any(
                        "Tin nhắn mới trong nhóm #nhom1 từ Minh (2 tin chưa đọc)" in l
                        for l in huy.logs
                    )
                )
            ),
            f"Không nhận đủ tin chưa đọc nhóm ở Huy: {huy.logs}",
        )

        # Huy quay lại nhóm #nhom1 bằng /group 1 -> tự động hiển thị 2 tin chưa đọc
        huy.handle_line("/group 1")
        huy_text = "\n".join(huy.logs)
        self.assertIn("2 tin chưa đọc:", huy_text)
        self.assertIn("[#nhom1 | Minh] Mọi người kiểm tra slide chưa?", huy_text)
        self.assertIn("[#nhom1 | Minh] Tối nay 9h họp nhóm nhé!", huy_text)

        # Quân gửi 1 tệp cho CẢ NHÓM #nhom1 -> cả Minh và Huy đều nhận đủ khớp SHA-256
        grp_file = os.path.join(self._tmpdir.name, "group_slides.bin")
        grp_payload = os.urandom(256 * 1024)
        with open(grp_file, "wb") as fp:
            fp.write(grp_payload)
        expected_hash = hashlib.sha256(grp_payload).hexdigest()

        done_evt = threading.Event()
        done_ok: list[bool] = []
        ok, _ = quan.transport.start_file_send(
            grp_file,
            on_done=lambda success, _m: (done_ok.append(success), done_evt.set()),
        )
        self.assertTrue(ok)
        self.assertTrue(done_evt.wait(timeout=10.0), "Gửi tệp cho nhóm bị quá thời gian.")
        self.assertEqual(done_ok, [True])

        for peer_app in (minh, huy):
            dst = os.path.join(peer_app.transport.downloads_dir, "group_slides.bin")
            self.assertTrue(wait_until(lambda p=dst: os.path.exists(p)))
            with open(dst, "rb") as fp:
                self.assertEqual(hashlib.sha256(fp.read()).hexdigest(), expected_hash)

        # Huy rời hẳn nhóm bằng chính lệnh /leave -> Quân & Minh cập nhật danh sách, tin sau đó không gửi tới Huy nữa
        huy.handle_line("/leave")
        self.assertTrue(
            wait_until(
                lambda: (
                    len(quan.state.get_group_members("nhom1")) == 1
                    and any("Huy đã rời khỏi nhóm #nhom1" in l for l in quan.logs)
                ),
                timeout=4.0,
            )
        )
        quan.handle_line("Tin riêng sau khi Huy đã rời nhóm")
        self.assertTrue(
            wait_until(
                lambda: "[#nhom1 | Quan] Tin riêng sau khi Huy đã rời nhóm" in minh.logs
            )
        )
        time.sleep(0.3)
        self.assertFalse(any("Tin riêng sau khi Huy đã rời nhóm" in l for l in huy.logs))

    def test_cli_subprocesses_end_to_end(self) -> None:
        """Chạy 2 tiến trình lanchat.py thật song song qua CLI."""
        udp_port = get_free_port(socket.SOCK_DGRAM)
        port_a = get_free_port(socket.SOCK_STREAM)
        port_b = get_free_port(socket.SOCK_STREAM)
        dl_a = os.path.join(self._tmpdir.name, "sub_dl_a")
        dl_b = os.path.join(self._tmpdir.name, "sub_dl_b")
        script = os.path.abspath("lanchat.py")

        proc_a = subprocess.Popen(
            [
                sys.executable,
                script,
                "--name",
                "Alice",
                "--port",
                str(port_a),
                "--udp-port",
                str(udp_port),
                "--downloads-dir",
                dl_a,
                "--broadcast-addr",
                "127.255.255.255",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        proc_b = subprocess.Popen(
            [
                sys.executable,
                script,
                "--name",
                "Bob",
                "--port",
                str(port_b),
                "--udp-port",
                str(udp_port),
                "--downloads-dir",
                dl_b,
                "--broadcast-addr",
                "127.255.255.255",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )

        try:
            time.sleep(1.5)
            assert proc_a.stdin is not None and proc_b.stdin is not None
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
