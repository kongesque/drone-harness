"""Check mission-pad detection on a grounded RoboMaster TT held by hand over a pad.

Nothing flies: it sends only `command`, `battery?`, `mon`, `mdirection 0` and `moff`, and
prints the pad fields from the state packets twice a second. Stop the flight server first,
since it holds the same UDP ports. Restart the TT if it stops answering: it replies only to
the port that first woke it, and this script always uses 8889.

Turn the drone by hand over the pad, a quarter turn or more, and the summary says which way
the pad yaw counts against the drone's own yaw, which counts clockwise. On our TT the pad yaw is
`mpry`'s second value; the third stays near 180 (server/src/drone_harness/drone/pads.py).

`--guided` walks through six holds instead (press Enter at each) and works out the pad's frame:
which pad axes forward and right are with the nose the way the rocket's tip points, and which
`mpry` values follow a turn. On December 21, 2026 it showed forward +x, right -y, and the second
value following turns, counterclockwise (docs/hardware-context.md).
"""

import argparse
import math
import signal
import socket
import statistics
import sys
import threading
import time

DRONE = ("192.168.10.1", 8889)
NOT_SEEN = {"-1", "-2"}  # -1: no pad in view, -2: detection off


def wrap(deg: float) -> float:
    return (deg + 180) % 360 - 180


def yaw_direction(pairs: list[tuple[float, float]]) -> str:
    """Which way the pad yaw counts, from (drone yaw, pad yaw) pairs read over one pad."""
    turned = agree = 0.0
    for (yaw0, pad0), (yaw1, pad1) in zip(pairs, pairs[1:]):
        step, pad_step = wrap(yaw1 - yaw0), wrap(pad1 - pad0)
        if abs(step) < 2 or abs(step) > 60:  # noise, or readings too far apart to pair up
            continue
        turned += abs(step)
        agree += step * pad_step
    if turned < 45:
        return "Pad yaw: turn the drone a quarter turn or more over the pad to see which way it counts."
    way = "clockwise, like" if agree > 0 else "counterclockwise, against"
    return f"Pad yaw counts {way} the drone's own yaw ({turned:.0f}° of turning seen)."


STEPS = (
    ("centre", "Hold the drone level about 70 cm above the centre of the pad, its nose pointing the "
               "same way as the rocket's tip."),
    ("forward", "Move it straight forward 30 cm, the way its nose points, without turning it."),
    ("right", "Move it back over the centre, then 30 cm to its right, without turning it."),
    ("turned", "Move it back over the centre and turn it 45 degrees clockwise, seen from above."),
    ("away", "Keep turning it clockwise until its nose points opposite to the rocket's tip, still over "
             "the centre."),
    ("away turned", "Turn it 45 degrees more clockwise, seen from above."),
)


def mean_angle(values: list[float]) -> float:
    return math.degrees(math.atan2(sum(math.sin(math.radians(v)) for v in values),
                                   sum(math.cos(math.radians(v)) for v in values)))


def hold(latest, seconds: float = 3.0) -> dict | None:
    """The pad reading while the drone is held still: medians of the fresh readings in `seconds`.
    The TT repeats its last pad reading between detections (and for seconds after losing the pad),
    so only a reading that differs from the one before counts, and the one in hand at the start
    does not."""
    readings, last = [], None
    first = latest()
    if first:
        last = tuple(first.get(k) for k in ("mid", "x", "y", "z", "mpry"))
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(0.1)
        s = latest()
        if not s or s.get("mid", "-2") in NOT_SEEN:
            continue
        key = tuple(s.get(k) for k in ("mid", "x", "y", "z", "mpry"))
        if key == last:
            continue
        last = key
        try:
            m = [float(v) for v in s["mpry"].split(",")]
            readings.append({"pad": s["mid"], "x": float(s["x"]), "y": float(s["y"]), "z": float(s["z"]),
                             "m": m, "yaw": float(s["yaw"])})
        except (KeyError, ValueError):
            pass
    if len(readings) < 3:
        return None
    return {"n": len(readings), "pad": readings[-1]["pad"],
            **{k: statistics.median(r[k] for r in readings) for k in ("x", "y", "z")},
            "m": [mean_angle([r["m"][i] for r in readings]) for i in range(3)],
            "sum": mean_angle([r["m"][1] + r["m"][2] for r in readings]),
            "yaw": mean_angle([r["yaw"] for r in readings])}


def shown(h: dict) -> str:
    m = h["m"]
    return (f"{h['n']} readings of pad {h['pad']}: x {h['x']:+.0f}, y {h['y']:+.0f}, z {h['z']:.0f} cm; "
            f"mpry {m[0]:+.0f}, {m[1]:+.0f}, {m[2]:+.0f} (2nd+3rd {h['sum']:+.0f}); drone yaw {h['yaw']:+.0f}")


def frame_report(h: dict[str, dict]) -> list[str]:
    """What the holds show: the pad axes of forward and right, and which mpry values follow turns."""
    lines = []
    c = h["centre"]
    axes = (("+x", 0.0), ("+y", 90.0), ("-x", 180.0), ("-y", -90.0))
    for name, expected in (("forward", "+x"), ("right", "-y")):
        dx, dy = h[name]["x"] - c["x"], h[name]["y"] - c["y"]
        angle = math.degrees(math.atan2(dy, dx))
        axis = min(axes, key=lambda a: abs(wrap(angle - a[1])))
        verdict = "as the server assumes" if axis[0] == expected else f"the server assumes {expected}"
        lines.append(f"{name.capitalize()} {math.hypot(dx, dy):.0f} cm: along pad {axis[0]}, "
                     f"{wrap(angle - axis[1]):+.0f} degrees off it ({verdict}).")
    turns = (("centre", "turned"), ("centre", "away"), ("away", "away turned"))
    for name, value in (("3rd", lambda r: r["m"][2]), ("2nd", lambda r: r["m"][1]), ("2nd+3rd", lambda r: r["sum"])):
        misses = {way: [abs(wrap(sign * wrap(value(h[b]) - value(h[a])) - wrap(h[b]["yaw"] - h[a]["yaw"])))
                        for a, b in turns] for way, sign in (("clockwise", 1), ("counterclockwise", -1))}
        way, miss = min(misses.items(), key=lambda item: max(item[1]))
        lines.append(f"mpry {name}: counted {way} it misses the drone's turns by "
                     + ", ".join(f"{m:.0f}" for m in miss) + " degrees")
    lines.append("The server reads the 2nd value, counted counterclockwise. With the nose the way of the "
                 f"rocket's tip it read {h['centre']['m'][1]:+.0f} (the server takes 0); turned opposite, "
                 f"{h['away']['m'][1]:+.0f} (it takes 180).")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=90, help="how long to read (default 90)")
    parser.add_argument("--guided", action="store_true", help="hold the drone in six set ways and work out the pad frame")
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

    talking = threading.Lock()

    def ask(text: str) -> str:
        with talking:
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

    if args.guided:
        return guided(ask, latest)

    readings, seen, pairs = 0, {}, []
    start = keepalive = time.monotonic()
    try:
        while time.monotonic() - start < args.seconds:
            s = latest()
            if s:
                readings += 1
                pad = s.get("mid", "-2")
                if pad not in NOT_SEEN:
                    seen[pad] = seen.get(pad, 0) + 1
                    try:
                        pairs.append((float(s["yaw"]), float(s["mpry"].split(",")[1])))
                    except (KeyError, IndexError, ValueError):
                        pass
                print(f"{time.monotonic() - start:5.1f}s  pad {pad:>2}  x {s.get('x'):>4}  y {s.get('y'):>4}  "
                      f"z {s.get('z'):>4}  mpry {s.get('mpry')}  yaw {s.get('yaw'):>4}  tof {s.get('tof')}",
                      flush=True)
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
    if seen:
        print(yaw_direction(pairs))
    return 0 if seen else 2


def guided(ask, latest) -> int:
    """Six holds, Enter at each, then what they show about the pad frame."""
    stop = threading.Event()

    def keepalive():
        while not stop.wait(5):
            ask("battery?")

    threading.Thread(target=keepalive, daemon=True).start()
    holds: dict[str, dict] = {}
    try:
        for number, (name, text) in enumerate(STEPS, 1):
            while True:
                input(f"\nStep {number} of {len(STEPS)}: {text}\nHold it still and press Enter. ")
                print("Reading for 3 s, keep still...", flush=True)
                reading = hold(latest)
                if reading is not None:
                    break
                print("Too few fresh pad readings. Hold it level over the pad, 30-100 cm up, and press Enter again.")
            holds[name] = reading
            print("  " + shown(reading), flush=True)
    except (KeyboardInterrupt, EOFError):
        print()
        return 1
    finally:
        stop.set()
        print(f"moff -> {ask('moff')}")
    print("\nResults (copy all of this, from Step 1 down):")
    for name, _ in STEPS:
        print(f"  {name:12} {shown(holds[name])}")
    for line in frame_report(holds):
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
