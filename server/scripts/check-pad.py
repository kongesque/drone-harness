"""Check mission-pad detection on a grounded RoboMaster TT held by hand over a pad.

Nothing flies: it sends only `command`, `battery?`, `mon`, `mdirection 0` and `moff`, and
prints the pad fields from the state packets twice a second. Stop the flight server first,
since it holds the same UDP ports. Restart the TT if it stops answering: it replies only to
the port that first woke it, and this script always uses 8889.
"""

import argparse
import signal
import socket
import sys
import time

DRONE = ("192.168.10.1", 8889)
NOT_SEEN = {"-1", "-2"}  # -1: no pad in view, -2: detection off


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=90, help="how long to read (default 90)")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # still turns detection off

    try:
        command = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        command.bind(("0.0.0.0", 8889))
        state = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        state.bind(("0.0.0.0", 8890))
    except OSError as exc:
        print(f"Cannot open the drone's ports ({exc}). Stop the flight server first.", file=sys.stderr)
        return 1
    command.settimeout(4)

    def ask(text: str) -> str:
        command.sendto(text.encode(), DRONE)
        try:
            return command.recv(1024).decode(errors="replace").strip()
        except socket.timeout:
            return "no reply"

    def latest() -> dict | None:
        """The newest state packet; older ones are dropped."""
        packet = None
        state.setblocking(False)
        try:
            while True:
                packet = state.recv(2048).decode(errors="replace").strip()
        except BlockingIOError:
            pass
        if packet is None:
            return None
        return dict(part.split(":", 1) for part in packet.split(";") if ":" in part)

    if ask("command") != "ok":
        print("The drone did not answer. Restart it, rejoin its Wi-Fi, and try again.", file=sys.stderr)
        return 1
    print(f"Battery {ask('battery?')}%.")
    for text in ("mon", "mdirection 0"):
        reply = ask(text)
        if reply != "ok":
            print(f"{text} -> {reply}", file=sys.stderr)
            ask("moff")
            return 1
    print("Detection on. Hold the drone level, camera down, 30-120 cm over the pad.", flush=True)

    readings, seen = 0, {}
    start = keepalive = time.monotonic()
    try:
        while time.monotonic() - start < args.seconds:
            s = latest()
            if s:
                readings += 1
                pad = s.get("mid", "-2")
                if pad not in NOT_SEEN:
                    seen[pad] = seen.get(pad, 0) + 1
                print(f"{time.monotonic() - start:5.1f}s  pad {pad:>2}  x {s.get('x'):>4}  y {s.get('y'):>4}  "
                      f"z {s.get('z'):>4}  mpry {s.get('mpry')}  tof {s.get('tof')}", flush=True)
            if time.monotonic() - keepalive > 5:
                ask("battery?")
                keepalive = time.monotonic()
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        print(f"moff -> {ask('moff')}")
    found = ", ".join(f"pad {pad} in {count}" for pad, count in sorted(seen.items())) or "no pad"
    print(f"{readings} readings: {found}.")
    return 0 if seen else 2


if __name__ == "__main__":
    raise SystemExit(main())
