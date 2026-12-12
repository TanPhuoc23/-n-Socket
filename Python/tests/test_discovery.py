"""Kiểm thử dịch vụ phát hiện máy ngang hàng qua UDP broadcast (`udp.py`)."""

import socket
import time
import unittest

from console import SharedState
from udp import UdpService


def get_free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("", 0))
        return s.getsockname()[1]


def wait_until(predicate, timeout=5.0, interval=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


class TestUdpDiscovery(unittest.TestCase):
    def test_two_local_peers_discover_status_and_timeout(self):
        udp_port = get_free_udp_port()
        logs_a, logs_b = [], []

        state_a = SharedState("Quan", 5101, output_fn=logs_a.append)
        state_b = SharedState("Minh", 5102, output_fn=logs_b.append)

        disc_a = UdpService(state_a, udp_port=udp_port, broadcast_addr="127.255.255.255", interval=0.2, timeout=0.8)
        disc_b = UdpService(state_b, udp_port=udp_port, broadcast_addr="127.255.255.255", interval=0.2, timeout=0.8)

        disc_a.start()
        disc_b.start()
        try:
            self.assertTrue(
                wait_until(lambda: len(state_a.peers) == 1 and len(state_b.peers) == 1, timeout=3.0),
                f"Không phát hiện được nhau. A={state_a.peers}, B={state_b.peers}",
            )

            peers_a = state_a.list_peers()
            self.assertEqual(len(peers_a), 1)
            self.assertEqual(peers_a[0][0]["name"], "Minh")
            self.assertEqual(peers_a[0][0]["status"], "online")

            # Đổi trạng thái của Minh sang away và quảng bá ngay lập tức
            with state_b.lock:
                state_b.my_status = "away"
            disc_b.trigger()
            self.assertTrue(wait_until(lambda: state_a.list_peers()[0][0]["status"] == "away", timeout=2.0))
            self.assertTrue(any("online -> away" in line for line in logs_a))

            # Mô phỏng Minh bị crash (đóng socket mà không gửi GOODBYE) -> timeout xóa sau 0.8s
            state_b.stop_event.set()
            disc_b._wake.set()
            if disc_b._recv_sock:
                disc_b._recv_sock.close()
            for sock, _ in disc_b._send_socks:
                sock.close()

            self.assertTrue(wait_until(lambda: len(state_a.peers) == 0, timeout=3.5))
            self.assertTrue(any("ngoại tuyến" in line for line in logs_a))
        finally:
            state_a.stop_event.set()
            state_b.stop_event.set()
            disc_a.stop()
            disc_b.stop()

    def test_default_multinic_broadcast_deduplicates_local_peers(self):
        """Chế độ mặc định (broadcast_addr=None) phát trên nhiều card mạng nhưng không tạo peer trùng."""
        udp_port = get_free_udp_port()
        state_a = SharedState("Quan", 5201, output_fn=lambda _m: None)
        state_b = SharedState("Minh", 5202, output_fn=lambda _m: None)

        disc_a = UdpService(state_a, udp_port=udp_port, broadcast_addr=None, interval=0.3, timeout=2.0)
        disc_b = UdpService(state_b, udp_port=udp_port, broadcast_addr=None, interval=0.3, timeout=2.0)
        disc_a.start()
        disc_b.start()
        try:
            self.assertTrue(
                wait_until(lambda: len(state_a.peers) == 1 and len(state_b.peers) == 1, timeout=3.0)
            )
            time.sleep(0.7)
            self.assertEqual(len(state_a.peers), 1)
            self.assertEqual(len(state_b.peers), 1)
        finally:
            state_a.stop_event.set()
            state_b.stop_event.set()
            disc_a.stop()
            disc_b.stop()


if __name__ == "__main__":
    unittest.main()
