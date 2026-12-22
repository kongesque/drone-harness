import json
import threading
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
    monkeypatch.setattr(connection, "_wireless_interface", Mock(return_value=True))
    client, receiver = MagicMock(), MagicMock()
    client.__enter__.return_value = client
    receiver.__enter__.return_value = receiver
    client.recv.side_effect = [b"old reply", b"ok", b"76"]
    monkeypatch.setattr(connection, "select", Mock(side_effect=[([client], [], []), ([], [], []), ([], [], [])]))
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


def test_direct_camera_starts_and_stops_video_without_owning_the_sdk_port(monkeypatch):
    monkeypatch.setattr(connection, "_direct_route", lambda interface: ("wlan0", "192.168.10.2"))
    monkeypatch.setattr(connection, "select", Mock(return_value=([], [], [])))
    start, stop = MagicMock(), MagicMock()
    start.__enter__.return_value = start
    stop.__enter__.return_value = stop
    start.recv.side_effect = [b"ok", b"ok"]
    stop.recv.side_effect = [TimeoutError, b"ok"]
    sockets = Mock(side_effect=[start, stop])
    monkeypatch.setattr(connection.socket, "socket", sockets)
    camera = connection.direct_camera(threading.Lock(), lambda: ("wlan0", "192.168.10.2"))
    assert camera._send("streamon", timeout=2) == "ok"
    assert camera._video_address() == "udp://@192.168.10.2:11111?localaddr=192.168.10.2&sources=192.168.10.1"
    start.__exit__.assert_called_once()
    assert camera._send("streamoff", timeout=2) == "ok"
    assert start.send.call_args_list == [call(b"command"), call(b"streamon")]
    assert stop.send.call_args_list == [call(b"streamoff"), call(b"streamoff")]
    stop.__exit__.assert_called_once()
    with pytest.raises(ValueError, match="only accepts video"):
        camera._send("takeoff", timeout=2)
    assert sockets.call_count == 2


def test_direct_camera_can_put_the_drone_back_on_its_front_camera(monkeypatch):
    monkeypatch.setattr(connection, "_direct_route", lambda interface: ("wlan0", "192.168.10.2"))
    monkeypatch.setattr(connection, "select", Mock(return_value=([], [], [])))
    client = MagicMock()
    client.__enter__.return_value = client
    client.recv.side_effect = [b"ok", b"ok"]
    monkeypatch.setattr(connection.socket, "socket", Mock(return_value=client))
    camera = connection.direct_camera(threading.Lock(), lambda: ("wlan0", "192.168.10.2"))
    assert camera._send("downvision 0", timeout=2) == "ok"
    assert client.send.call_args_list == [call(b"command"), call(b"downvision 0")]
    with pytest.raises(ValueError, match="only accepts video"):
        camera._send("downvision 1", timeout=2)


def test_direct_camera_skips_streamoff_when_the_drone_route_changed(monkeypatch):
    route = Mock(side_effect=[("wlan0", "192.168.10.2"), ("wlan0", "192.168.10.3")])
    monkeypatch.setattr(connection, "_direct_route", route)
    monkeypatch.setattr(connection, "select", Mock(return_value=([], [], [])))
    client = MagicMock()
    client.__enter__.return_value = client
    client.recv.side_effect = [b"ok", b"ok"]
    sockets = Mock(return_value=client)
    monkeypatch.setattr(connection.socket, "socket", sockets)
    camera = connection.direct_camera(threading.Lock(), lambda: ("wlan0", "192.168.10.2"))
    camera._send("streamon", timeout=2)
    camera._send("streamoff", timeout=2)
    assert client.send.call_args_list == [call(b"command"), call(b"streamon")]
    sockets.assert_called_once()


def test_automatic_route_check_rejects_wired_interface_with_the_default_subnet(monkeypatch):
    route = SimpleNamespace(stdout='[{"dev":"eth0","prefsrc":"192.168.10.2"}]')
    monkeypatch.setattr(connection.subprocess, "run", Mock(return_value=route))
    monkeypatch.setattr(connection, "_wireless_interface", Mock(return_value=False))
    sockets = Mock()
    monkeypatch.setattr(connection.socket, "socket", sockets)
    with pytest.raises(connection.ConnectionCheckError, match="Join the aircraft"):
        connection.check_drone()
    sockets.assert_not_called()
