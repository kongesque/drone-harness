import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call

import pytest

from drone_harness.drone import connection


@pytest.mark.parametrize("route", [
    {"dev": "wlan0", "prefsrc": "192.168.50.3", "gateway": "192.168.50.1"},
    {"dev": "wlan0", "prefsrc": "169.254.8.10"},
    {"dev": "eth0", "prefsrc": "192.168.10.2"},
])
def test_connection_check_does_not_send_before_confirming_a_direct_route(monkeypatch, route):
    result = SimpleNamespace(stdout=json.dumps([route]))
    monkeypatch.setattr(connection.subprocess, "run", Mock(return_value=result))
    sockets = Mock()
    monkeypatch.setattr(connection.socket, "socket", sockets)
    with pytest.raises(connection.ConnectionCheckError, match="Join the aircraft"):
        connection.check_drone("wlan0")
    sockets.assert_not_called()


def test_connection_check_accepts_replies_and_two_state_packets_from_the_aircraft(monkeypatch):
    route = SimpleNamespace(stdout='[{"dev":"wlan0","prefsrc":"192.168.10.2"}]')
    monkeypatch.setattr(connection.subprocess, "run", Mock(return_value=route))
    client, receiver = MagicMock(), MagicMock()
    client.__enter__.return_value = client
    receiver.__enter__.return_value = receiver
    client.recv.side_effect = [b"ok", b"76"]
    packet = b"bat:76;h:0;yaw:-5;"
    receiver.recvfrom.side_effect = [
        (packet, ("192.168.10.3", 8890)),
        (packet, ("192.168.10.1", 8890)),
        (packet, ("192.168.10.1", 8890)),
    ]
    monkeypatch.setattr(connection.socket, "socket", Mock(side_effect=[client, receiver]))
    assert connection.check_drone() == connection.ConnectionReading("wlan0", "192.168.10.2", 76, 0, -5)
    assert client.send.call_args_list == [call(b"command"), call(b"battery?")]
    assert receiver.recvfrom.call_count == 3
    client.__exit__.assert_called_once()
    receiver.__exit__.assert_called_once()
