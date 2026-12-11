"""Kiểm thử dịch vụ phát hiện máy ngang hàng qua UDP broadcast."""

from __future__ import annotations

import socket
import time
import unittest

from lanchat_pkg.discovery import UdpDiscoveryService
from lanchat_pkg.state import AppState


def get_free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("", 0))
        return s.getsockname()[1]


def wait_until(predicate, timeout: float = 5.0, interval: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


class TestUdpDiscovery(unittest.TestCase):
    def test_two_local_peers_discover_status_and_timeout(self) -> None:
        udp_port = get_free_udp_port()
        logs_a: list[str] = []
        logs_b: list[str] = []

        state_a = AppState(my_name="Quan", my_tcp_port=5101)
        state_b = AppState(my_name="Minh", my_tcp_port=5102)

        disc_a = UdpDiscoveryService(
            state=state_a,
            udp_port=udp_port,
            output=logs_a.append,
            broadcast_addr="127.255.255.255",
            broadcast_interval=0.2,
            peer_timeout=0.8,
        )
        disc_b = UdpDiscoveryService(
            state=state_b,
            udp_port=udp_port,
            output=logs_b.append,
            broadcast_addr="127.255.255.255",
            broadcast_interval=0.2,
            peer_timeout=0.8,
        )

        disc_a.start()
        disc_b.start()
        try:
            # Cả hai phát hiện lẫn nhau và không tự thêm chính mình
            self.assertTrue(
                wait_until(
                    lambda: state_a.online_count() == 1 and state_b.online_count() == 1,
                    timeout=3.0,
                ),
                f"Không phát hiện được nhau. A={state_a.list_online_peers()}, B={state_b.list_online_peers()}",
            )

            peers_a = state_a.list_online_peers()
            self.assertEqual(len(peers_a), 1)
            self.assertEqual(peers_a[0][0].name, "Minh")
            self.assertEqual(peers_a[0][0].status, "online")

            # Đổi trạng thái của Minh sang away và quảng bá ngay lập tức
            state_b.set_my_status("away")
            disc_b.trigger_broadcast()
            self.assertTrue(
                wait_until(
                    lambda: state_a.list_online_peers()[0][0].status == "away",
                    timeout=2.0,
                )
            )
            self.assertTrue(any("online -> away" in line for line in logs_a))

            # Mô phỏng Minh bị crash (đóng socket mà không gửi GOODBYE) -> timeout xóa sau 0.8s
            disc_b._stop_event.set()
            disc_b._wake_event.set()
            if disc_b._recv_sock:
                disc_b._recv_sock.close()
            for sock, _ in disc_b._send_socks:
                sock.close()

            self.assertTrue(
                wait_until(lambda: state_a.online_count() == 0, timeout=3.5),
                "Không xóa peer sau khi quá thời gian timeout.",
            )
            self.assertTrue(any("ngoại tuyến" in line for line in logs_a))
        finally:
            disc_a.stop()
            disc_b.stop()

    def test_default_multinic_broadcast_deduplicates_local_peers(self) -> None:
        """Chế độ mặc định (broadcast_addr=None) phát trên nhiều card mạng nhưng không tạo peer trùng."""
        udp_port = get_free_udp_port()
        state_a = AppState(my_name="Quan", my_tcp_port=5201)
        state_b = AppState(my_name="Minh", my_tcp_port=5202)

        disc_a = UdpDiscoveryService(
            state=state_a,
            udp_port=udp_port,
            output=lambda _m: None,
            broadcast_addr=None,
            broadcast_interval=0.3,
            peer_timeout=2.0,
        )
        disc_b = UdpDiscoveryService(
            state=state_b,
            udp_port=udp_port,
            output=lambda _m: None,
            broadcast_addr=None,
            broadcast_interval=0.3,
            peer_timeout=2.0,
        )
        disc_a.start()
        disc_b.start()
        try:
            self.assertTrue(
                wait_until(
                    lambda: state_a.online_count() == 1 and state_b.online_count() == 1,
                    timeout=3.0,
                )
            )
            # Chờ thêm 2 chu kỳ broadcast để chắc chắn không bao giờ bị trùng thành 2 peer
            time.sleep(0.7)
            self.assertEqual(state_a.online_count(), 1)
            self.assertEqual(state_b.online_count(), 1)
        finally:
            disc_a.stop()
            disc_b.stop()


if __name__ == "__main__":
    unittest.main()
