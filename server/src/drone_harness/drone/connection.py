"""Check a grounded aircraft's direct Wi-Fi, SDK replies, and telemetry."""

from dataclasses import dataclass
from ipaddress import ip_address, ip_network
import json
import socket
import subprocess
import time


DRONE_IP = "192.168.10.1"
DRONE_NETWORK = ip_network("192.168.10.0/24")
COMMAND_PORT = 8889
STATE_PORT = 8890
TIMEOUT_S = 5


class ConnectionCheckError(RuntimeError):
    pass


@dataclass(frozen=True)
class ConnectionReading:
    interface: str
    address: str
    battery: int
    height: int
    yaw: int


def _direct_route(interface: str | None) -> tuple[str, str]:
    try:
        result = subprocess.run(
            ["ip", "-j", "-4", "route", "get", DRONE_IP],
            check=True, capture_output=True, text=True, timeout=2,
        )
    except FileNotFoundError as exc:
        raise ConnectionCheckError("Start the real backend to test the drone on this computer.") from exc
    except subprocess.SubprocessError as exc:
        raise ConnectionCheckError("Join the aircraft's Wi-Fi and test again.") from exc
    routes = json.loads(result.stdout)
    route = routes[0] if routes else {}
    source = ip_address(route.get("prefsrc", "0.0.0.0"))
    device = route.get("dev")
    if (not device or (interface is not None and device != interface)
            or "gateway" in route or source not in DRONE_NETWORK or str(source) == DRONE_IP):
        raise ConnectionCheckError("Join the aircraft's Wi-Fi (TELLO- or RMTT-) and test again.")
    return device, str(source)


def _exchange(client: socket.socket, request: bytes) -> bytes:
    try:
        client.send(request)
        return client.recv(1024).strip()
    except TimeoutError as exc:
        raise ConnectionCheckError(f"Timed out waiting for {request.decode('ascii')!r} on UDP {COMMAND_PORT}.") from exc
    except OSError as exc:
        raise ConnectionCheckError(f"SDK {request.decode('ascii')!r} failed on UDP {COMMAND_PORT}: {exc.strerror}.") from exc


def battery_reply(reply: str) -> int:
    if not reply.isascii() or not reply.isdecimal() or not 0 <= int(reply) <= 100:
        raise ConnectionCheckError("The aircraft did not return a valid battery reading.")
    return int(reply)


def _wait_for_state(receiver: socket.socket) -> tuple[int, int]:
    deadline = time.monotonic() + TIMEOUT_S
    received = 0
    while (remaining := deadline - time.monotonic()) > 0:
        receiver.settimeout(remaining)
        try:
            packet, address = receiver.recvfrom(1024)
        except TimeoutError:
            break
        if address[0] != DRONE_IP:
            continue
        fields = dict(
            field.split(":", 1)
            for field in packet.decode("ascii", errors="replace").split(";")
            if ":" in field
        )
        try:
            _, height, yaw = (int(fields[key]) for key in ("bat", "h", "yaw"))
        except (KeyError, ValueError):
            continue
        received += 1
        if received == 2:
            return height, yaw
    raise ConnectionCheckError(f"Received {received} valid state packets on UDP {STATE_PORT}. Expected at least two.")


def check_drone(interface: str | None = None) -> ConnectionReading:
    """Probe a direct link before the flight backend takes ownership of the SDK ports."""
    device, address = _direct_route(interface)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        for sock, port in ((client, COMMAND_PORT), (receiver, STATE_PORT)):
            try:
                sock.bind(("", port))
            except OSError as exc:
                raise ConnectionCheckError(f"Could not bind local UDP {port}: {exc.strerror}.") from exc
        client.settimeout(TIMEOUT_S)
        client.connect((DRONE_IP, COMMAND_PORT))
        reply = _exchange(client, b"command")
        if reply.lower() != b"ok":
            raise ConnectionCheckError(f"The aircraft rejected SDK mode with reply {reply!r}.")
        time.sleep(0.1)
        battery = battery_reply(_exchange(client, b"battery?").decode("ascii", errors="replace"))
        height, yaw = _wait_for_state(receiver)
        return ConnectionReading(device, address, battery, height, yaw)
