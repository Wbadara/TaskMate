import socket
import threading
import time
import unittest

from client.network_client import NetworkClient, NetworkClientError
from server.server import TaskMateServer


class SocketServerTests(unittest.TestCase):
    def setUp(self):
        self.server = TaskMateServer("127.0.0.1", 0)
        self.host, self.port = self.server.start()
        self.clients = []

    def tearDown(self):
        for client in self.clients:
            client.disconnect()
        self.server.stop()

    def make_client(self):
        client = NetworkClient()
        client.connect(self.host, self.port)
        self.clients.append(client)
        return client

    def test_ping_and_echo(self):
        client = self.make_client()
        ping = client.send_request("PING")
        echo = client.send_request("ECHO", {"value": 42, "name": "TaskMate"})
        self.assertEqual(ping["data"]["reply"], "PONG")
        self.assertEqual(echo["data"]["echo"], {"value": 42, "name": "TaskMate"})

    def test_two_clients_can_connect_and_request_at_same_time(self):
        first = self.make_client()
        second = self.make_client()
        results = {}

        def ping(label, client):
            results[label] = client.send_request("PING", timeout=3)

        threads = [
            threading.Thread(target=ping, args=("first", first)),
            threading.Thread(target=ping, args=("second", second)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=4)

        self.assertEqual(results["first"]["status"], "OK")
        self.assertEqual(results["second"]["status"], "OK")

    def test_server_can_broadcast_event_to_clients(self):
        first = self.make_client()
        second = self.make_client()
        deadline = time.time() + 2
        while self.server.registry.count() < 2 and time.time() < deadline:
            time.sleep(0.01)

        sent = self.server.broadcast_event("TEST_NOTICE", {"message": "hello clients"})
        self.assertEqual(sent, 2)
        self.assertEqual(first.get_event(timeout=2)["event"], "TEST_NOTICE")
        self.assertEqual(second.get_event(timeout=2)["data"]["message"], "hello clients")

    def test_disconnected_client_is_removed_from_registry(self):
        client = self.make_client()
        deadline = time.time() + 2
        while self.server.registry.count() < 1 and time.time() < deadline:
            time.sleep(0.01)

        client.disconnect()
        deadline = time.time() + 2
        while self.server.registry.count() != 0 and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.server.registry.count(), 0)

    def test_unknown_action_returns_error_response(self):
        client = self.make_client()
        response = client.send_request("NOT_A_REAL_ACTION")
        self.assertEqual(response["status"], "ERROR")
        self.assertIn("Unknown action", response["message"])

    def test_connection_refused_when_server_is_unavailable(self):
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        unused_host, unused_port = probe.getsockname()
        probe.close()

        client = NetworkClient()
        with self.assertRaises(NetworkClientError):
            client.connect(unused_host, unused_port, timeout=0.5)

    def test_malformed_json_is_rejected_without_crashing_server(self):
        raw_client = socket.create_connection((self.host, self.port), timeout=2)
        raw_client.sendall(b"{not-json}\n")
        response = raw_client.makefile("rb").readline()
        self.assertIn(b'"code":"PROTOCOL_ERROR"', response)
        raw_client.close()

        # The listener remains available after one malformed client is removed.
        client = self.make_client()
        self.assertEqual(client.send_request("PING")["status"], "OK")

    def test_client_reports_server_shutdown(self):
        client = self.make_client()
        self.server.stop()
        deadline = time.time() + 2
        while client.connected and time.time() < deadline:
            time.sleep(0.01)
        self.assertFalse(client.connected)
        with self.assertRaises(NetworkClientError):
            client.send_request("PING")


if __name__ == "__main__":
    unittest.main()
