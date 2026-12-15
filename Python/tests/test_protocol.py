"""Kiểm thử đơn vị cho giao thức UDP hiện diện và đóng khung TCP (`udp.py`, `tcp.py`)."""

import socket
import threading
import unittest

from console import SharedState
from tcp import StreamReader, fmt_size, progress_bar, safe_filename, wait_file_ack
from udp import decode_udp, encode_hello


class FakeFragmentedSocket:
    """Socket giả lập chia nhỏ dữ liệu theo từng kích thước bất kỳ (1 byte/lần recv)."""

    def __init__(self, payload, step=1):
        self._payload = payload
        self._pos = 0
        self._step = step

    def settimeout(self, timeout):
        self.timeout = timeout

    def recv(self, max_bytes):
        if self._pos >= len(self._payload):
            return b""
        n = min(self._step, max_bytes, len(self._payload) - self._pos)
        chunk = self._payload[self._pos : self._pos + n]
        self._pos += n
        return chunk


class TestProtocol(unittest.TestCase):
    def test_udp_hello_and_goodbye_roundtrip(self):
        raw = encode_hello("Quân Nguyễn", 5000, "online")
        pkt = decode_udp(raw)
        self.assertEqual(pkt, ("HELLO", "Quân Nguyễn", 5000, "online", ()))

        raw_away = encode_hello("Minh|Test\n", 5001, "away")
        pkt_away = decode_udp(raw_away)
        self.assertEqual(pkt_away, ("HELLO", "Minh_Test", 5001, "away", ()))

        pkt_bye = decode_udp(b"GOODBYE|Lan|5002")
        self.assertEqual(pkt_bye, ("GOODBYE", "Lan", 5002, "offline", ()))

        # Kiểm tra HELLO mở rộng kèm danh sách nhóm và chuẩn hóa tên nhóm
        raw_grp = encode_hello("Quan", 5000, "online", groups=["nhom1", "demo", "nhom1"])
        pkt_grp = decode_udp(raw_grp)
        self.assertEqual(pkt_grp, ("HELLO", "Quan", 5000, "online", ("demo", "nhom1")))
        self.assertEqual(SharedState.clean_group(" #Nhóm Đồ Án|1,2 "), "nhóm_đồ_án_1_2")

    def test_udp_invalid_packets_return_none(self):
        for bad in (
            b"",
            b"INVALID|packet",
            b"HELLO|Quan|notaport|online",
            b"HELLO|Quan|99999|online",
            b"HELLO|Quan|5000|busy",
            b"HELLO||5000|online",
            b"\xff\xfe\xfd",
        ):
            self.assertIsNone(decode_udp(bad))

    def test_sanitize_filename_prevents_path_traversal(self):
        self.assertEqual(safe_filename("../../etc/passwd"), "passwd")
        self.assertEqual(safe_filename(r"C:\Users\Admin\Desktop\slides.pdf"), "slides.pdf")
        self.assertEqual(safe_filename(".."), "received_file")
        self.assertEqual(safe_filename("///"), "received_file")
        self.assertEqual(safe_filename('bad<>:"|?*.txt'), "bad_______.txt")

    def test_tcp_framing_extreme_fragmentation_and_coalescing(self):
        """Kiểm tra đóng khung TCP khi tách từng 1 byte VÀ khi gộp nhiều khung liền nhau."""
        vn_msg = "Xin chào Minh! Tiếng Việt có dấu & ký tự | phân tách.".encode("utf-8")
        grp_msg = "Chào cả nhóm đồ án mạng máy tính!".encode("utf-8")
        file_bytes = bytes(range(256)) * 4
        stream = (
            b"IDENT|Qu\xc3\xa2n|5000|"
            + f"MSG|{len(vn_msg)}|".encode("utf-8")
            + vn_msg
            + f"GMSG|nhom1|{len(grp_msg)}|".encode("utf-8")
            + grp_msg
            + b"\r\n"
            + f"FILE|report.bin|{len(file_bytes)}|".encode("utf-8")
            + file_bytes
            + b"FILE_ACK|OK|"
            + b"BYE|"
        )
        stop_evt = threading.Event()

        for step in (1, 3, 7, len(stream)):
            reader = StreamReader(FakeFragmentedSocket(stream, step=step), stop_evt)

            self.assertEqual(reader.read_type(), "IDENT")
            self.assertEqual(reader.read_field().decode("utf-8"), "Quân")
            self.assertEqual(int(reader.read_field()), 5000)

            self.assertEqual(reader.read_type(), "MSG")
            self.assertEqual(reader.read_exact(int(reader.read_field())), vn_msg)

            self.assertEqual(reader.read_type(), "GMSG")
            self.assertEqual(reader.read_field().decode("utf-8"), "nhom1")
            self.assertEqual(reader.read_exact(int(reader.read_field())), grp_msg)

            self.assertEqual(reader.read_type(), "FILE")
            self.assertEqual(reader.read_field().decode("utf-8"), "report.bin")
            collected = bytearray()
            reader.stream_exact(int(reader.read_field()), collected.extend)
            self.assertEqual(bytes(collected), file_bytes)

            self.assertEqual(reader.read_type(), "FILE_ACK")
            self.assertEqual(reader.read_field().decode("utf-8"), "OK")

            self.assertEqual(reader.read_type(), "BYE")
            self.assertIsNone(reader.read_type())

    def test_incomplete_read_raises(self):
        truncated = b"MSG|20|only_short"
        reader = StreamReader(FakeFragmentedSocket(truncated, step=4), threading.Event())
        self.assertEqual(reader.read_type(), "MSG")
        length = int(reader.read_field())
        with self.assertRaises(EOFError):
            reader.read_exact(length)

    def test_real_loopback_socket_reader_with_stop_event(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]

        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.connect(("127.0.0.1", port))
        conn, _ = server.accept()
        conn.settimeout(0.1)

        stop_event = threading.Event()
        reader = StreamReader(conn, stop_event)

        def trigger_stop():
            threading.Event().wait(0.15)
            stop_event.set()

        t = threading.Thread(target=trigger_stop)
        t.start()
        self.assertIsNone(reader.read_type())
        t.join()

        client.close()
        conn.close()
        server.close()

    def test_file_ack_requires_complete_ok(self):
        """Xác nhận có thể tách thành từng byte, nhưng phải đủ cả loại và trạng thái."""
        wait_file_ack(FakeFragmentedSocket(b"FILE_ACK|OK|"))
        for reply in (b"", b"FILE_ACK|OK", b"FILE_ACK|ERROR|", b"BYE|"):
            with self.subTest(reply=reply), self.assertRaises((EOFError, ValueError)):
                wait_file_ack(FakeFragmentedSocket(reply))

    def test_file_ack_timeout(self):
        sender, receiver = socket.socketpair()
        with sender, receiver:
            receiver.sendall(b"FILE_ACK|")
            with self.assertRaises(TimeoutError):
                wait_file_ack(sender, timeout=0.1)

    def test_helpers(self):
        self.assertEqual(fmt_size(500), "500 B")
        self.assertEqual(fmt_size(2048), "2.0 KB")
        self.assertIn("100%", progress_bar(0, 0))
        self.assertIn(" 50%", progress_bar(50, 100))


if __name__ == "__main__":
    unittest.main()
