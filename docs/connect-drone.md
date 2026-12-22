# Connect this computer directly to the RoboMaster TT

## Goal

Run Drone Harness on this Linux computer and connect it to the aircraft over
the aircraft’s own Wi-Fi. The browser stays on this computer and talks to the
Python backend through Vite. The Python backend sends SDK traffic directly
from the computer’s Wi-Fi adapter to the aircraft over UDP. The first
hardware test ends with the drone grounded.

## Starting point

- The web UI on `127.0.0.1:5173` and simulator backend on `127.0.0.1:8766`
  are running as user services. Keep them available while checking the
  connection to the aircraft.
- The Wi-Fi interface is `wlp8s0`. The route to `192.168.10.1` currently
  goes through the regular Wi-Fi gateway. Ethernet currently has no carrier.
- With the aircraft powered on, a fresh Wi-Fi scan saw `TELLO-616446`.
  Association and hardware checks are deferred until a local-console session
  or a separate internet uplink is available.
- The existing [real-drone CLI](../server/README.md#flying-the-real-drone) and
  [Tello driver](../server/src/drone_harness/drone/driver.py) already implement the
  SDK connection. Test that path before changing the application.

## 1. Join the aircraft’s Wi-Fi

Power on the grounded aircraft and close any Tello app or SDK client already
connected to it. Select `TELLO-616446` in Linux Wi-Fi settings. The default is
`TELLO-xxxxxx` with the expansion module removed or `RMTT-xxxxxx` with the
factory expansion module attached in Direct Connection Mode. If the goal is
to run with the expansion controller physically removed, use the
`TELLO-xxxxxx` configuration. [RoboMaster TT user manual, pp. 15, 19](https://dl.djicdn.com/downloads/RoboMaster%20TT/RoboMaster_TT_Tello_Talent_User_Manual_en.pdf)

Switching the only active Wi-Fi adapter may interrupt remote access and
DeepSeek. You can power on the aircraft and scan for its SSID while staying on
the current network. When ready to join it, use the local console and note the
current Wi-Fi network so you can reconnect afterward. For uninterrupted
remote access, first establish a separate internet uplink over Ethernet or a
second Wi-Fi adapter. Verify that the uplink provides the internet route while
the drone interface reaches the aircraft. The localhost UI and the SDK check
work without internet.

With a separate uplink, set `ipv4.never-default yes` and
`ipv4.ignore-auto-dns yes` on the saved aircraft NetworkManager profile
before activating it. Check that `ip -4 route get 1.1.1.1` uses the uplink.

```sh
nmcli -t -f DEVICE,TYPE,STATE device status
nmcli -t -f SSID,SIGNAL,SECURITY device wifi list ifname wlp8s0 --rescan yes
ip -4 route get 192.168.10.1
```

Pass when the computer is associated with the verified aircraft SSID and
`192.168.10.1` routes directly over that adapter with a source address on
the same subnet, without a `via` gateway.

## 2. Verify the SDK link with the drone grounded

With the simulator backend still running, open **New mission**, choose
**Drone**, and click **Test connection** below the composer. It reports whether the aircraft
replied and sent telemetry. After it passes, click **Preview camera** in
the same panel to check the live feed while the aircraft is grounded. The
preview uses the direct link while the flight backend stays in simulator
mode. Close the panel or click **Stop preview** before switching backends.

You can also run the
[grounded SDK check](../server/scripts/check-drone.py) from the repository root.
Both connection checks verify the route, then send `command` and `battery?` to
`192.168.10.1:8889/udp`. The probe waits for two valid state datagrams with `bat`,
`h`, and `yaw` on local UDP port `8890`. The probe releases its sockets when
it finishes. [Tello SDK 3.0 guide, pp. 2, 6, 9](https://dl.djicdn.com/downloads/RoboMaster%20TT/Tello_SDK_3.0_User_Guide_en.pdf)

```sh
server/.venv/bin/python server/scripts/check-drone.py wlp8s0
```

| Symptom | Check next |
| --- | --- |
| Aircraft SSID is missing | Check power, the expansion module’s switch if attached, and whether the SSID was renamed. |
| Associated but route still goes through a gateway | Check the interface’s IPv4 address and look for an overlapping subnet or VPN route. |
| SDK handshake times out | Verify the route and that a single client owns local UDP ports `8889` and `8890` with `ss -lunp`. |
| SDK returns `unactive` | Check aircraft activation using the manufacturer’s Tello app instructions. |
| Commands reply but state is missing | Check port ownership with `ss -lunp 'sport = :8889 or sport = :8890'` and look for inbound UDP `8890` drops on the aircraft interface. |

## 3. Verify the existing web UI against the real backend

After the SDK check passes, stop the simulator backend to free port `8766`.
Keep the web service running so its existing proxy can connect to the real
backend. Start the real backend from the repository root with approval
required. The driver sets SDK speed and may set an expansion LED during startup.

```sh
systemctl --user stop drone-harness-backend.service
cd server
.venv/bin/python -m drone_harness --drone --host 192.168.10.1 --port 8766 --approve
```

- Check that startup reports the aircraft’s battery. Open
  [the web UI](http://127.0.0.1:5173/) and check that
  [the proxied event API](http://127.0.0.1:5173/api/ui/events) shows
  `session.started` with `mode: "real"`, `requiresApproval: true`, and a
  healthy `pi_drone` link. The UI’s run telemetry is emitted during a run,
  so use the SDK state check to verify telemetry while idle. The composer’s
  **Drone** selector chooses the target for the next request and defaults
  to **Simulator** on a new page load.
- Run **Test connection** again while grounded. With the real backend active,
  it checks a battery reply and recent telemetry through the existing SDK session.
- With the real backend running, **Preview camera** in **Test connection**
  and the live session panel share the onboard feed (with mission pads on, the
  camera chosen under the live panel's picture). If SDK replies and
  telemetry work but the preview does not, check for inbound video on UDP
  `11111`.
- Validate `/kill` with the simulator before using the real backend.
  Hold Enter for one second to send the motor-cut
  command. Reopen the backend after an emergency stop before starting
  another mission.
- Confirm the event stream reconnects after a clean backend restart using
  connection and status checks alone. Reload a tab that first opened while
  the backend was down. Verify DeepSeek separately if an uplink is available.
- If the raw SDK check passes and the backend fails, capture the failing
  stage and fix it in the existing driver or CLI. Exercise the fix with
  offline simulator or stub-based tests, then repeat the grounded check.

The connection is proven when the SDK replies, multiple state packets arrive,
the backend starts in real mode, and the web UI receives its live session and
camera frames.
To return to simulation, stop the foreground backend with Ctrl+C. From the
same `server/` directory, recreate the user service on port `8766`.

```sh
systemd-run --user --unit=drone-harness-backend --collect \
  --working-directory="$PWD" "$PWD/.venv/bin/python" -m drone_harness
```
