"""Verify a direct Linux Wi-Fi connection to a grounded RoboMaster TT."""

import argparse
import sys

from drone_harness.drone.connection import ConnectionCheckError, DRONE_IP, check_drone


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("interface", help="Linux Wi-Fi interface already joined to the aircraft")
    args = parser.parse_args()
    try:
        result = check_drone(args.interface)
    except (ConnectionCheckError, OSError) as exc:
        print(f"Connection check failed: {exc}", file=sys.stderr)
        return 1
    print(f"Direct route from {result.address} to {DRONE_IP} via {result.interface}.")
    print(f"SDK mode acknowledged. Battery query returned {result.battery}%.")
    print(f"Received two state packets. Latest height {result.height} cm, yaw {result.yaw}°.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
