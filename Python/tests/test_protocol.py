"""Kiểm thử đơn vị cho giao thức UDP hiện diện và đóng khung TCP."""

from __future__ import annotations

import socket
import threading
import unittest

from lanchat_pkg.protocol import (
    BufferedSocketReader,
    IncompleteReadError,
    ProtocolError,
    decode_udp_packet,
    encode_bye,
    encode_file_ack,
    encode_file_header,
    encode_goodbye,
    encode_group_msg,
    encode_hello,
    encode_ident,
    encode_msg,
    format_size,
    render_progress_bar,
    sanitize_filename,
    sanitize_group_name,
)


class FakeFragmentedSocket:
    """Socket giả lập chia nhỏ dữ liệu theo kích thước bất kỳ (1 byte/lần recv)."""

    def __init__(self, payload: bytes, step: int = 1) -> None:
        self._payload = payload
        self._pos = 0
        self._step = step

    def recv(self, max_bytes: int) -> bytes:
        if self._pos >= len(self._payload):
            return b""
        n = min(self._step, max_bytes, len(self._payload) - self._pos)
        chunk = self._payload[self._pos : self._pos + n]
        self._pos += n
        return chunk


class TestProtocol(unittest.TestCase):
    def test_udp_hello_and_goodbye_roundtrip(self) -> None:
        raw = encode_hello("Quân Nguyễn", 5000, "online")
        pkt = decode_udp_packet(raw)
        self.assertIsNotNone(pkt)
        assert pkt is not None
        self.assertEqual(pkt.kind, "HELLO")
        self.assertEqual(pkt.name, "Quân Nguyễn")
        self.assertEqual(pkt.tcp_port, 5000)
        self.assertEqual(pkt.status, "online")

        raw_away = encode_hello("Minh|Test\n", 5001, "away")
        pkt_away = decode_udp_packet(raw_away)
        self.assertIsNotNone(pkt_away)
        assert pkt_away is not None
        self.assertEqual(pkt_away.name, "Minh_Test")
        self.assertEqual(pkt_away.status, "away")

        raw_bye = encode_goodbye("Lan", 5002)
        pkt_bye = decode_udp_packet(raw_bye)
        self.assertIsNotNone(pkt_bye)
        assert pkt_bye is not None
        self.assertEqual(pkt_bye.kind, "GOODBYE")
        self.assertEqual(pkt_bye.name, "Lan")
        self.assertEqual(pkt_bye.tcp_port, 5002)

        # Kiểm tra HELLO mở rộng kèm danh sách nhóm và tương thích ngược
        self.assertEqual(pkt.groups, ())
        raw_grp = encode_hello("Quan", 5000, "online", groups=["#Nhom1", "demo", "nhom1"])
        pkt_grp = decode_udp_packet(raw_grp)
        self.assertIsNotNone(pkt_grp)
        assert pkt_grp is not None
        self.assertEqual(pkt_grp.groups, ("demo", "nhom1"))
        self.assertEqual(sanitize_group_name(" #Nhóm Đồ Án|1,2 "), "nhóm_đồ_án_1_2")

    def test_udp_invalid_packets_return_none(self) -> None:
        for bad in (
            b"",
            b"INVALID|packet",
            b"HELLO|Quan|notaport|online",
            b"HELLO|Quan|99999|online",
            b"HELLO|Quan|5000|busy",
            b"HELLO||5000|online",
            b"\xff\xfe\xfd",
        ):
            self.assertIsNone(decode_udp_packet(bad))

    def test_sanitize_filename_prevents_path_traversal(self) -> None:
        self.assertEqual(sanitize_filename("../../etc/passwd"), "passwd")
        self.assertEqual(sanitize_filename(r"C:\Users\Admin\Desktop\slides.pdf"), "slides.pdf")
        self.assertEqual(sanitize_filename(".."), "received_file")
        self.assertEqual(sanitize_filename("   "), "received_file")
        self.assertEqual(sanitize_filename('bad<>:"|?*.txt'), "bad_______.txt")

    def test_tcp_framing_extreme_fragmentation_and_coalescing(self) -> None:
        """Kiểm tra đóng khung TCP khi gói bị tách 1 byte/lần VÀ khi nhiều khung dính liền nhau."""
        vietnamese_msg = "Xin chào Minh! Tiếng Việt có dấu & ký tự | phân tách."
        group_msg = "Chào cả nhóm đồ án mạng máy tính!"
        file_bytes = bytes(range(256)) * 4
        stream = (
            encode_ident("Quân", 5000)
            + encode_msg(vietnamese_msg)
            + encode_group_msg("#nhom1", group_msg)
            + b"\r\n"  # Tương thích netcat khi người dùng bấm Enter
            + encode_file_header("report.bin", len(file_bytes))
            + file_bytes
            + encode_file_ack("OK")
            + encode_bye()
        )

        # Kiểm thử với cả kích thước tách 1 byte và gộp trọn luồng
        for step in (1, 3, 7, len(stream)):
            fake_sock = FakeFragmentedSocket(stream, step=step)
            reader = BufferedSocketReader(fake_sock)  # type: ignore[arg-type]

            self.assertEqual(reader.read_frame_type(), "IDENT")
            self.assertEqual(reader.read_until(b"|").decode("utf-8"), "Quân")
            self.assertEqual(int(reader.read_until(b"|")), 5000)

            self.assertEqual(reader.read_frame_type(), "MSG")
            msg_len = int(reader.read_until(b"|"))
            self.assertEqual(msg_len, len(vietnamese_msg.encode("utf-8")))
            self.assertEqual(reader.read_exact(msg_len).decode("utf-8"), vietnamese_msg)

            self.assertEqual(reader.read_frame_type(), "GMSG")
            self.assertEqual(reader.read_until(b"|").decode("utf-8"), "nhom1")
            gmsg_len = int(reader.read_until(b"|"))
            self.assertEqual(gmsg_len, len(group_msg.encode("utf-8")))
            self.assertEqual(reader.read_exact(gmsg_len).decode("utf-8"), group_msg)

            self.assertEqual(reader.read_frame_type(), "FILE")
            self.assertEqual(reader.read_until(b"|").decode("utf-8"), "report.bin")
            f_len = int(reader.read_until(b"|"))
            self.assertEqual(f_len, len(file_bytes))
            collected = bytearray()
            reader.stream_exact(f_len, collected.extend)
            self.assertEqual(bytes(collected), file_bytes)

            self.assertEqual(reader.read_frame_type(), "FILE_ACK")
            self.assertEqual(reader.read_until(b"|").decode("utf-8"), "OK")

            self.assertEqual(reader.read_frame_type(), "BYE")
            self.assertIsNone(reader.read_frame_type())

    def test_incomplete_read_raises(self) -> None:
        truncated = b"MSG|20|only_short"
        reader = BufferedSocketReader(FakeFragmentedSocket(truncated, step=4))  # type: ignore[arg-type]
        self.assertEqual(reader.read_frame_type(), "MSG")
        length = int(reader.read_until(b"|"))
        with self.assertRaises(IncompleteReadError):
            reader.read_exact(length)

    def test_real_loopback_socket_reader_with_stop_event(self) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]

        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.connect(("127.0.0.1", port))
        conn, _ = server.accept()
        conn.settimeout(0.1)

        stop_event = threading.Event()
        reader = BufferedSocketReader(conn, stop_event=stop_event)

        def trigger_stop() -> None:
            threading.Event().wait(0.15)
            stop_event.set()

        t = threading.Thread(target=trigger_stop)
        t.start()
        self.assertIsNone(reader.read_frame_type())
        t.join()

        client.close()
        conn.close()
        server.close()

    def test_helpers(self) -> None:
        self.assertEqual(format_size(500), "500 B")
        self.assertEqual(format_size(2048), "2.0 KB")
        self.assertIn("100%", render_progress_bar(0, 0))
        self.assertIn(" 50%", render_progress_bar(50, 100))
        with self.assertRaises(ProtocolError):
            encode_file_header("a.bin", -1)


if __name__ == "__main__":
    unittest.main()
