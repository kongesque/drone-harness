"""Check a grounded aircraft's direct Wi-Fi, SDK replies, and telemetry."""

from _thread import LockType
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from ipaddress import ip_address, ip_network
import json
from pathlib import Path
from select import select
import shutil
import socket
import subprocess
import time

from .camera import CameraUnavailable, TelloCamera


DRONE_IP = "192.168.10.1"
DRONE_NETWORK = ip_network("192.168.10.0/24")
COMMAND_PORT = 8889
STATE_PORT = 8890
VIDEO_PORT = 11111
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


def _wireless_interface(device: str) -> bool:
    interface = Path("/sys/class/net") / device
    return (interface / "phy80211").exists() or (interface / "wireless").is_dir()


def _direct_route(interface: str | None) -> tuple[str, str]:
    try:
        result = subprocess.run(
            ["ip", "-j", "-4", "route", "get", DRONE_IP],
            check=True, capture_output=True, text=True, timeout=2,
        )
        routes = json.loads(result.stdout)
        route = routes[0] if routes else {}
        source = ip_address(route.get("prefsrc", "0.0.0.0"))
    except FileNotFoundError as exc:
        raise ConnectionCheckError("Start the real backend to test the drone on this computer.") from exc
    except (subprocess.SubprocessError, ValueError) as exc:
        raise ConnectionCheckError("Join the aircraft's Wi-Fi and test again.") from exc
    device = route.get("dev")
    if (not device or (interface is not None and device != interface)
            or "gateway" in route or source not in DRONE_NETWORK or str(source) == DRONE_IP
            or not _wireless_interface(device)):
        raise ConnectionCheckError("Join the aircraft's Wi-Fi (TELLO- or RMTT-) and test again.")
    return device, str(source)


def on_drone_wifi() -> bool:
    """Whether this computer looks joined to the aircraft's own Wi-Fi. Instant and sends nothing, so
    a missing drone is known at once. True where that cannot be told (no `ip` command)."""
    if shutil.which("ip") is None:
        return True
    try:
        _direct_route(None)
    except ConnectionCheckError:
        return False
    return True


def _exchange(client: socket.socket, request: bytes) -> bytes:
    try:
        # Late replies on UDP 8889 can arrive after the next client has bound the same port.
        for _ in range(8):
            if not select([client], [], [], 0)[0]:
                break
            client.recv(1024)
        client.send(request)
        return client.recv(1024).strip()
    except TimeoutError as exc:
        raise ConnectionCheckError(f"Timed out waiting for {request.decode('ascii')!r} on UDP {COMMAND_PORT}.") from exc
    except OSError as exc:
        raise ConnectionCheckError(f"SDK {request.decode('ascii')!r} failed on UDP {COMMAND_PORT}: {exc.strerror}.") from exc


@contextmanager
def _bound_udp(address: str, port: int):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.bind((address, port))
        except OSError as exc:
            raise ConnectionCheckError(f"Could not bind local UDP {port}: {exc.strerror}.") from exc
        yield sock


@contextmanager
def _sdk_client(address: str, timeout: float):
    with _bound_udp(address, COMMAND_PORT) as client:
        client.settimeout(timeout)
        client.connect((DRONE_IP, COMMAND_PORT))
        yield client


def _enter_sdk(client: socket.socket):
    reply = _exchange(client, b"command")
    if reply.lower() != b"ok":
        raise ConnectionCheckError(f"The aircraft rejected SDK mode with reply {reply!r}.")
    time.sleep(0.1)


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
    with _sdk_client(address, TIMEOUT_S) as client, _bound_udp("", STATE_PORT) as receiver:
        _enter_sdk(client)
        battery = battery_reply(_exchange(client, b"battery?").decode("ascii", errors="replace"))
        height, yaw = _wait_for_state(receiver)
        return ConnectionReading(device, address, battery, height, yaw)


def direct_camera(sdk_lock: LockType, tested_route: Callable[[], tuple[str, str] | None]) -> TelloCamera:
    """Open a video-only SDK connection while the simulator backend is running."""
    stream_route: tuple[str, str] | None = None

    def stream_command(command: str, *, timeout: float) -> str:
        nonlocal stream_route
        try:
            if command in ("streamon", "downvision 0"):  # only the front camera is previewed here
                if not sdk_lock.acquire(blocking=False):
                    raise CameraUnavailable("The aircraft SDK is busy.")
                try:
                    route = tested_route()
                    if route is None or _direct_route(route[0]) != route:
                        raise CameraUnavailable("Test the aircraft connection before previewing its camera.")
                    with _sdk_client(route[1], timeout) as client:
                        _enter_sdk(client)
                        if command == "streamon":
                            # Attempt streamoff even if the streamon acknowledgement is lost.
                            stream_route = route
                        return _exchange(client, command.encode("ascii")).decode("ascii", errors="replace")
                finally:
                    sdk_lock.release()
            if command == "streamoff":
                route, stream_route = stream_route, None
                if route is None:
                    return "ok"
                with sdk_lock:
                    if _direct_route(route[0]) == route:
                        with _sdk_client(route[1], timeout) as client:
                            for attempt in range(2):
                                try:
                                    reply = _exchange(client, b"streamoff").decode("ascii", errors="replace")
                                    if reply.lower() == "ok" or attempt:
                                        return reply
                                except ConnectionCheckError:
                                    if attempt:
                                        raise
                                time.sleep(0.1)
                return "ok"
            raise ValueError("The camera only accepts video streaming commands.")
        except (ConnectionCheckError, OSError) as exc:
            raise CameraUnavailable(str(exc)) from exc

    def video_address() -> str:
        if stream_route is None:
            raise CameraUnavailable("The camera stream has not started.")
        address = stream_route[1]
        return f"udp://@{address}:{VIDEO_PORT}?localaddr={address}&sources={DRONE_IP}"

    return TelloCamera(stream_command, video_address)
