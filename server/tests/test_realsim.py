"""The real-TT simulator (drone_harness.realsim): the drone as our TT's logs show it, behind djitellopy's calls.
It runs 20-50 times faster than real time here; the profile is the fitted one that ships with the package."""
import copy
import math
import random
import threading
import time

import pytest

from drone_harness.drone import TelloDriver
from drone_harness.realsim import check, fit, logs, measure
from drone_harness.realsim.tello import RealTello, TelloException

FAST = 0.02  # a simulated second in real time


def tello(**options) -> RealTello:
    drone = RealTello(seed=options.pop("seed", 7), time_scale=options.pop("time_scale", FAST),
                      failures=options.pop("failures", 0.0), **options)
    assert drone.send_command_with_return("command") == "ok"
    return drone


def takeoff(drone: RealTello):
    assert drone.send_command_with_return("takeoff", timeout=20) == "ok"


def wait_sim(drone: RealTello, seconds: float):
    end = drone.sim_time + seconds
    while drone.sim_time < end:
        drone.get_current_state()
        time.sleep(0.002)


def test_the_bundled_profile_says_what_it_rests_on():
    profile = fit.load_profile()
    assert profile["about"]["sessions"] > 0 and profile["about"]["packets"] > 0
    for section in ("takeoff", "turn", "move", "land"):
        assert {"k", "n", "p"} <= profile[section]["lost_command"].keys()
    assert profile["takeoff"]["reply_s"]["n"] == len(profile["takeoff"]["reply_s"]["samples"])


def test_a_takeoff_answers_late_overshoots_and_settles():
    drone = tello()
    peaks = []
    stop = threading.Event()

    def watch():
        while not stop.is_set():
            peaks.append(drone.get_current_state()["tof"])
            time.sleep(0.001)

    watcher = threading.Thread(target=watch)
    watcher.start()
    takeoff(drone)
    stop.set()
    watcher.join()
    state = drone.get_current_state()
    profile = drone.profile["takeoff"]
    assert drone.sim_time >= profile["reply_s"]["min"] * 0.8           # 4-9 s, not at once
    assert max(peaks) > state["tof"]                                  # it climbed past its hover height
    assert 50 <= state["tof"] <= 110
    assert state["h"] % 10 == 0 and state["h"] < state["tof"]         # `h` in 10 cm steps, below the ToF
    assert state["time"] >= 4                                          # the motors' clock ran


def test_a_lost_takeoff_leaves_it_on_the_ground_with_its_motor_clock_still():
    drone = tello(failures=1e6)
    reply = drone.send_command_with_return("takeoff", timeout=3)
    assert "Did not receive a response" in reply
    state = drone.get_current_state()
    assert state["tof"] == 10 and state["time"] == 0 and not drone.is_flying
    assert any("lost command: takeoff" in text for _, text in drone.log)


def test_djitellopy_words_for_a_failed_command():
    drone = tello()
    with pytest.raises(TelloException, match=r"unsuccessful for 2 tries.*error Motor stop"):
        drone.send_control_command("forward 50")


def test_turns_stop_a_few_degrees_short():
    drone = tello()
    takeoff(drone)
    before = drone.truth()["yaw"]
    assert drone.send_command_with_return("cw 90", timeout=10) == "ok"
    turned = drone.truth()["yaw"] - before
    low, high = drone.profile["turn"]["undershoot_deg"]["min"], drone.profile["turn"]["undershoot_deg"]["max"]
    assert 90 - high - 2 <= turned <= 90 - low + 2
    assert turned != 90


def test_velocity_reads_in_the_frame_of_the_reported_heading_with_both_signs_reversed():
    profile = copy.deepcopy(fit.load_profile())
    profile["move"].update(cruise_cm_s=28, cruise_cv=0.0, errors=[[1.5, 1.0, 0.0, 0.0, "x"]], groups={})
    drone = tello(profile=profile)
    takeoff(drone)
    seen = []
    mover = threading.Thread(target=lambda: drone.send_command_with_return("forward 150", timeout=20))
    mover.start()
    while mover.is_alive():
        state = drone.get_current_state()
        if abs(state["vgx"]) + abs(state["vgy"]) >= 2:
            seen.append(state)
        time.sleep(0.002)
    mover.join()
    assert seen
    state = seen[len(seen) // 2]
    heading = math.radians(state["yaw"])
    # Reversed velocity points the way the drone faces, in the frame where the reported yaw is measured.
    along = -state["vgx"] * math.cos(heading) - state["vgy"] * math.sin(heading)
    assert along > 0.8 * math.hypot(state["vgx"], state["vgy"])


def test_speeds_read_in_whole_dm_s_cut_down_not_rounded():
    profile = copy.deepcopy(fit.load_profile())
    profile["move"].update(cruise_cm_s=28, cruise_cv=0.0, errors=[[1.5, 1.0, 0.0, 0.0, "x"]], groups={})
    drone = tello(profile=profile)
    drone._yaw0 = 0   # the reported heading's frame turned to the drone's: the speed shows on one axis
    takeoff(drone)
    seen = set()
    mover = threading.Thread(target=lambda: drone.send_command_with_return("forward 150", timeout=20))
    mover.start()
    while mover.is_alive():
        state = drone.get_current_state()
        seen.add(max(abs(state["vgx"]), abs(state["vgy"])))
        time.sleep(0.002)
    mover.join()
    assert max(seen) == 2   # 28 cm/s reads 2, as on the TT (rounded it would read 3)


def test_a_short_move_reports_the_speed_the_tt_believes_and_drift_adds_no_speed():
    profile = copy.deepcopy(fit.load_profile())
    profile["move"].update(cruise_cm_s=28, cruise_cv=0.0, errors=[[1.0, 0.5, 0.0, 0.0, "x"]], groups={})
    profile["hover"]["drift_cm2_s"] = 1.0
    drone = tello(profile=profile)
    drone._yaw0 = 0
    takeoff(drone)
    start = drone.truth()
    seen = []
    mover = threading.Thread(target=lambda: drone.send_command_with_return("forward 100", timeout=20))
    mover.start()
    while mover.is_alive():
        state = drone.get_current_state()
        seen.append(max(abs(state["vgx"]), abs(state["vgy"])))
        time.sleep(0.002)
    mover.join()
    end = drone.truth()
    # It flew half the distance, but reads the 28 cm/s it flies by (the 14 cm/s it covers would read 1),
    # and the drift, which it can't sense, never shows as speed.
    assert math.dist((start["x"], start["y"]), (end["x"], end["y"])) < 0.75
    assert max(seen) == 2 and seen.count(2) > 10


def test_stop_ends_the_wait_of_the_command_it_interrupts_with_its_own_ok():
    drone = tello()
    takeoff(drone)
    result = {}
    mover = threading.Thread(target=lambda: result.update(ok=drone.send_control_command("forward 300", timeout=30)))
    mover.start()
    wait_sim(drone, 3)
    drone.send_command_without_return("stop")
    mover.join(timeout=5)
    assert result.get("ok") is True     # it popped stop's "ok", as djitellopy does on the TT
    x = drone.truth()["x"]
    wait_sim(drone, 2)
    assert abs(drone.truth()["x"] - x) < 0.2   # it hovers where it was stopped (give or take its wobble)


def test_it_lands_itself_after_15_seconds_without_a_command():
    drone = tello()
    takeoff(drone)
    wait_sim(drone, 10)
    assert drone.truth()["flying"]
    wait_sim(drone, 10)
    truth = drone.truth()
    assert not truth["flying"] and not truth["motors"]
    state = drone.get_current_state()
    clock = state["time"]
    wait_sim(drone, 2)
    assert drone.get_current_state()["time"] == clock   # the motors' clock stopped: what the driver checks


def test_a_lost_pad_keeps_its_last_reading_for_a_while():
    drone = tello(seed=3)
    drone.lay_pads(0.7)
    drone.send_command_with_return("mon")
    takeoff(drone)
    wait_sim(drone, 1)
    assert drone.get_current_state()["mid"] == 1
    drone.send_command_with_return("forward 40", timeout=10)    # off pad 1, short of pad 2
    wait_sim(drone, 0.5)
    stale = drone.get_current_state()
    hold = drone.profile["pads"]["hold_s"]
    if math.dist((drone.truth()["x"], drone.truth()["y"]), (0, 0)) * 100 > drone._pad_radius(80) + 10:
        assert stale["mid"] == 1                  # still reported, though out of view
        wait_sim(drone, hold["max"] + 1)
        assert drone.get_current_state()["mid"] == -1


def test_the_driver_flies_it_on_the_real_drone_path():
    drone = RealTello(seed=5, time_scale=0.05, failures=0.0)
    driver = TelloDriver(drone, kind="tt", speed_cm_s=30, time_scale=0.05)
    driver.connect()
    try:
        driver.takeoff()
        assert driver.flying and 0.5 < driver.heights().best < 1.1
        driver.rotate(90)
        driver.move("forward", 0.5)
        driver.land()
        assert not driver.flying and not drone.truth()["flying"]
    finally:
        driver.close()


def test_failures_scale_the_measured_rates():
    profile = fit.load_profile()
    none = RealTello(profile, failures=0.0)
    once = RealTello(profile, failures=1.0)
    twice = RealTello(profile, failures=2.0)
    assert none._rate("takeoff", "lost_command") == 0
    assert twice._rate("takeoff", "lost_command") == pytest.approx(2 * once._rate("takeoff", "lost_command"))
    # Outside a bad spell of the link the rate is a little under the measured average, inside it higher.
    calm = once._rate("takeoff", "lost_command")
    assert calm < profile["takeoff"]["lost_command"]["p"]
    once._spell_until = once.sim_time + 5
    assert once._rate("takeoff", "lost_command") == pytest.approx(calm * profile["link"]["loss_ratio_bad"])


# ---- fitting ----------------------------------------------------------------------------------------
def test_rates_stay_above_zero_for_what_was_never_seen():
    assert fit.rate(0, 50)["p"] == pytest.approx(0.5 / 51, abs=1e-4)
    assert fit.rate(5, 47)["p"] == pytest.approx(5.5 / 48, abs=1e-4)


def test_move_timing_fit_recovers_a_known_speed_and_acceleration():
    pairs = [(d / 100, fit._threshold_time(d, 30, 50, 10.0)) for d in (20, 50, 70, 100, 150) for _ in range(3)]
    found = fit.fit_move_timing(pairs)
    assert found["cruise_cm_s"] == 30 and found["accel_cm_s2"] == 50
    assert found["cruise_cv"] == 0   # every move of a length took the same time


def test_drift_fit_recovers_a_wobble():
    rng = random.Random(1)
    tracks = []
    for _ in range(40):
        x = y = 0.0
        track = []
        for i in range(30):
            k = math.exp(-0.4 / 1.5)
            x = x * k + rng.gauss(0, 5 * math.sqrt(1 - k * k))
            y = y * k + rng.gauss(0, 5 * math.sqrt(1 - k * k))
            track.append((i * 0.4, x + rng.gauss(0, 1), y + rng.gauss(0, 1)))
        tracks.append(track)
    found = measure.fit_drift(tracks)
    assert 3.5 < found["wobble_cm"] < 6.5 and found["tau_s"] < 4


def test_turn_episodes_split_a_yaw_trace():
    rows = []
    yaw = 0.0
    for i in range(60):
        if 5 <= i < 20:
            yaw += 6        # 60 °/s for 1.5 s
        elif 35 <= i < 42:
            yaw += 3
        rows.append(logs.Row(i * 0.1, "1", "tcw(90);", {"yaw": yaw}))
    episodes = measure.turn_episodes(rows)
    assert [round(e["change"]) for e in episodes] == [90, 21]
    assert episodes[0]["rate"] == pytest.approx(60, rel=0.05)


def test_ks_distance():
    assert check.ks_distance([1, 2, 3], [1, 2, 3]) == 0
    assert check.ks_distance([1, 2, 3], [10, 11, 12]) == 1
    assert check.ks_distance([1, 2, 3, 4], [3, 4, 5, 6]) == pytest.approx(0.5)


def test_simulated_sessions_are_never_read_as_real_flights(tmp_path):
    for name, simulated in (("20261225_100000", False), ("20261225_110000", True)):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "state.csv").write_text("clock,run,step,flying,tof,h,yaw\n10:00:00.000,1,tk(1);,0,10,0,0\n")
        if simulated:
            (folder / logs.SIMULATED_MARK).write_text("")
    assert [s.name for s in logs.real_sessions(tmp_path)] == ["20261225_100000"]
    assert [s.name for s in logs.real_sessions(tmp_path, simulated=True)] == ["20261225_110000"]


# ---- what the review added: pad stalls, packet timing, bad spells, scenes -------------------------------
from drone_harness.realsim import scenes  # noqa: E402


def test_every_scene_preset_loads_and_flies():
    names = scenes.scene_names()
    assert {"demo-square", "demo-square-video", "dec25", "bad-link"} <= set(names)
    for name in names:
        scene = scenes.load_scene(name)
        drone = RealTello(scene=scene, seed=1, time_scale=FAST)
        assert drone.get_current_state()["tof"] == 10
        assert scene.describe().startswith(f"scene {name!r}")


def test_a_scene_with_an_unknown_knob_is_refused(tmp_path):
    path = tmp_path / "mine.json"
    path.write_text('{"pads": true, "wind": 3}')
    with pytest.raises(ValueError, match="unknown knob"):
        scenes.load_scene(str(path))


def test_video_picks_the_worst_measured_day_for_pad_stalls_and_no_video_the_best():
    days = fit.load_profile()["pads"]["stall_by_day"]
    on = RealTello(scene=scenes.Scene(video=True))
    off = RealTello(scene=scenes.Scene(video=False))
    assert on._stall_p == pytest.approx(max(days.values()))
    assert off._stall_p == pytest.approx(min(days.values()))
    assert RealTello(scene=scenes.Scene(pad_stalls=0))._stall_p == 0


def test_a_pad_stall_holds_the_last_reading_while_the_pad_is_in_view():
    profile = copy.deepcopy(fit.load_profile())
    profile["pads"].update(stall_p=0.0)
    drone = tello(profile=profile, seed=3)
    drone.lay_pads(0.7)
    drone.send_command_with_return("mon")
    takeoff(drone)
    wait_sim(drone, 1)
    assert drone.get_current_state()["mid"] == 1
    # From the next reading on, every reading is followed by a 3 s stall.
    drone.profile["pads"].update(stall_s={"times": [3.0], "survival": [0.0]})
    drone._stall_p = 1.0
    seen = []
    end = drone.sim_time + 10
    while drone.sim_time < end:
        state = drone.get_current_state()
        reading = (state["mid"], state["x"], state["y"], state["z"])
        if not seen or seen[-1][1] != reading:
            seen.append((drone.sim_time, reading))
        time.sleep(0.002)
    gaps = [b[0] - a[0] for a, b in zip(seen, seen[1:])]
    assert seen[-1][1][0] == 1                     # still over pad 1, still read
    assert len(gaps) >= 3 and min(gaps[2:]) >= 2.5  # but a new reading only every 3 s (after one in hand)
    assert any("pad stall" in text for _, text in drone.log)


def test_state_packets_come_every_tenth_of_a_second_some_late():
    drone = tello()
    takeoff(drone)
    rows = []
    turning = threading.Thread(target=lambda: drone.send_command_with_return("cw 360", timeout=30))
    turning.start()
    wait_sim(drone, 1.5)
    tick = drone.sim_time
    while len(rows) < 30:                            # a 0.1 s logger during the steady part of the turn
        state = drone.get_current_state()
        if drone.sim_time >= tick:
            rows.append(state["yaw"])
            tick += 0.1
    turning.join()
    steps = [abs((b - a + 180) % 360 - 180) for a, b in zip(rows, rows[1:])]
    repeats = sum(1 for s in steps if s == 0) / len(steps)
    doubles = sum(1 for s in steps if s >= 10) / len(steps)
    assert sorted(steps)[len(steps) // 2] in (5, 6, 7)   # 60 °/s: 6° a packet, as the real TT reads
    assert repeats < 0.45 and doubles < 0.45


def test_the_tof_reads_a_box_under_the_drone_but_h_does_not():
    box = scenes.Scene(floor=[{"x": 0.0, "y": 0.0, "w": 1.0, "d": 1.0, "h": 0.4}])   # under the takeoff point
    profile = copy.deepcopy(fit.load_profile())
    profile["move"].update(errors=[[1.0, 1.0, 0.0, 0.0, "x"]])
    drone = RealTello(profile, seed=11, time_scale=FAST, failures=0.0, scene=box)
    assert drone.send_command_with_return("command") == "ok"
    takeoff(drone)
    over = drone.get_current_state()
    assert drone.send_command_with_return("forward 100", timeout=20) == "ok"
    wait_sim(drone, 1)
    off = drone.get_current_state()
    assert off["tof"] - over["tof"] > 25      # 40 cm more clearance off the box, give or take the wander
    assert abs(off["h"] - over["h"]) <= 10    # `h` follows the barometer, not the box


def test_a_bad_spell_stops_the_state_packets_for_a_measured_gap():
    profile = copy.deepcopy(fit.load_profile())
    profile["link"].update(spell_per_s=1000.0, spells_s={"samples": [1.5], "min": 1.5, "max": 1.5, "sd": 0},
                           gaps_s={"samples": [1.2], "min": 1.2, "max": 1.2, "sd": 0})
    drone = tello(profile=profile, failures=1.0)
    drone._link_scale = 1.0
    drone._rate = lambda kind, what: 0.0     # no lost commands: only the packets
    takeoff(drone)
    longest, last, since = 0.0, None, drone.sim_time
    end = drone.sim_time + 6
    while drone.sim_time < end:
        state = drone.get_current_state()
        if state is not last:
            longest = max(longest, drone.sim_time - since)
            last, since = state, drone.sim_time
        time.sleep(0.002)
    assert 1.0 <= longest <= 1.9    # the 1.2 s gap, plus a late or lost packet after it


def test_a_tired_battery_refuses_with_low_voltage_land():
    drone = RealTello(seed=2, time_scale=FAST, failures=0.0, battery=98.6,
                      scene=scenes.Scene(low_voltage_pct=98))
    drone._drain = 0.1
    assert drone.send_command_with_return("command") == "ok"
    takeoff(drone)
    while drone.truth()["battery"] >= 98:
        wait_sim(drone, 0.5)
    assert drone.send_command_with_return("forward 50") == "error Low voltage land"
    wait_sim(drone, 6)
    assert not drone.truth()["flying"]


def test_moves_at_30_cm_s_take_as_long_as_the_measured_ones():
    drone = RealTello(seed=4)
    times = drone.profile["move"]["groups"]["30"]["motion_s"]["0.7"]
    accel = drone.profile["move"]["groups"]["30"]["accel_cm_s2"]
    for _ in range(30):
        cruise = drone._cruise(70, 30)
        took = fit._threshold_time(70, cruise, accel, 10.0)
        assert min(times) - 0.4 <= took <= max(times) + 0.4


# ---- measuring --------------------------------------------------------------------------------------
def _pad_rows(frozen_from: float, frozen_s: float) -> list:
    rows, t, x = [], 0.0, 0
    while t < 12:
        if not frozen_from <= t < frozen_from + frozen_s and round(t * 10) % 4 == 0:
            x = 3 - x                      # a new reading every 0.4 s
        rows.append(logs.Row(t, "1", "hv(10);", {"mid": 1, "x": x, "y": 2, "z": 80, "mpry": "0,0,180",
                                                  "flying": 1, "tof": 80, "vgx": 0, "vgy": 0}))
        t = round(t + 0.1, 1)
    return rows


def test_pad_stalls_are_found_in_a_log():
    session = logs.Session(logs.Path("20261225_120000"), _pad_rows(4.0, 3.0))
    found = measure.pad_stalls([session])
    assert len(found["stalls"]) == 1 and found["censored"] == [False]
    assert 3.0 <= found["stalls"][0] <= 3.6
    assert found["readings"] >= 20 and found["unseen"] == 0


def test_a_wait_cut_short_before_a_stall_could_show_is_not_a_chance_for_one():
    rows = _pad_rows(20.0, 0.0)
    for r in rows[61:]:   # at 6.1 s the drone flies off, out of view, and lands
        r.values.update(mid=-1, vgx=3 if r.t < 7 else 0, flying=1 if r.t < 7 else 0)
    found = measure.pad_stalls([logs.Session(logs.Path("20261225_120000"), rows)])
    assert found["stalls"] == [] and found["unseen"] == 1


def test_kaplan_meier_counts_censored_stalls_as_at_least_so_long():
    curve = fit.kaplan_meier([1.0, 2.0, 3.0, 4.0], [False, True, False, True])
    assert curve["times"] == [1.0, 3.0]
    assert curve["survival"] == pytest.approx([0.75, 0.375])


def test_pass_rate_intervals_and_fisher():
    low, high = check.wilson(0, 5)
    assert low == 0 and 0.4 < high < 0.5            # 0 of 5 still allows a 43% pass rate
    assert check.fisher_p(5, 5, 5, 5) == pytest.approx(1.0)
    assert check.fisher_p(0, 5, 10, 10) < 0.01
    assert check.fisher_p(0, 5, 5, 10) == pytest.approx(0.1, abs=0.02)


def test_fit_can_keep_some_days_out(tmp_path):
    for name in ("20261221_100000", "20261225_100000"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "state.csv").write_text("clock,run,step,flying,tof,h,yaw\n10:00:00.000,1,tk(1);,0,10,0,0\n")
    assert [s.name for s in logs.real_sessions(tmp_path, days=["20261225"])] == ["20261225_100000"]
