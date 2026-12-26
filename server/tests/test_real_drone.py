"""The real drone's path, checked without the drone: the driver as it flies the TT (`kind="tt"`), over a fake
that has only the calls of the djitellopy library. The simulator answers behind it, at 20 times the speed.
Waiting for the LLM and for the operator, stopping at any moment, and turns cut short on purpose."""
import json
import threading
import time
from types import SimpleNamespace

import openai
import pytest

from conftest import FakeLLM
from test_mission import wait_idle
from drone_harness import cli, mission
from drone_harness.api.bridge import ContractBridge
from drone_harness.drone import DroneError, Fault, SimTello, TelloDriver
from drone_harness.drone.faults import CLIMBS, TURNS, ShortTurns
from drone_harness.flight import Envelope
from drone_harness.mission import FlightSession
from drone_harness.planner import Planner

SPEED = 0.05               # a simulated second in real time
AUTO_LAND_S = SimTello.AUTO_LAND_S * SPEED  # without a command for this long the drone lands itself
REQUEST = "Take off, turn right 90 degrees and land"
PLAN = "Parts: take off: tk(1) | turn right 90 degrees: tcw(90) | land: ld\nPlan: tk(1);tcw(90);ld;"
MOTION = ("takeoff", "land", "up", "down", "forward", "back", "left", "right", "cw", "ccw", "go", "flip")


class FakeTT:
    """What the driver uses of djitellopy's Tello, and no more: the driver cannot find the simulator's extras."""

    def __init__(self, sim: SimTello):
        self._sim, self._udp = sim, {"responses": []}
        for call in ("connect", "end", "send_control_command", "send_command_with_return",
                     "send_command_without_return", "get_current_state", "get_yaw"):
            setattr(self, call, getattr(sim, call))

    def get_own_udp_object(self):
        return self._udp

    def get_udp_video_address(self):
        raise AssertionError("no video was asked for")


class Rig:
    """A flight session on the fake drone, driven as the web page drives it."""

    def __init__(self, *replies, strategy=None, cut=None, folder=None, battery=100, **options):
        self.sim = SimTello(time_scale=SPEED, seed=2, noise=False, battery=battery, expansion=False)
        self.drone = TelloDriver(FakeTT(self.sim), kind="tt", keepalive_s=5 * SPEED)
        self.drone.connect()
        self.drone.short_turns = cut
        self.llm = FakeLLM(*replies)
        self.session = FlightSession(self.drone, planner=Planner(self.llm, model="m"), strategy=strategy,
                                     require_approval=None, runtime_dir=folder,
                                     envelope=Envelope(min_battery_pct=30, land_battery_pct=20), **options)
        self.bridge = ContractBridge(self.session)

    def send(self, type_, **data):
        return self.bridge.handle({"type": type_, **data})

    def events(self, kind):
        return [e for e in self.bridge.events_after(0) if e["type"] == kind]

    def until(self, happened, what="it", timeout=10):
        deadline = time.monotonic() + timeout
        while not happened():
            assert time.monotonic() < deadline, f"{what} did not happen: {self.session.run and self.session.run.to_dict()}"
            time.sleep(0.005)

    def approve(self, n=1):
        """Wait for plan `n` of the run and approve it."""
        plans = lambda: [e for e in self.bridge.events_after(0) if e["type"] in ("plan.created", "plan.revised")]
        self.until(lambda: len(plans()) >= n and self.session.prompt, f"plan {n}")
        plan = plans()[-1]
        assert plan["plan"]["requiresApproval"] is True
        assert self.send("plan.approve", runId=plan["runId"], planId=plan["plan"]["id"]) == (True, None)

    def fly(self, request=REQUEST):
        assert self.send("run.start", instruction=request, mode="real") == (True, None)
        self.approve()

    def moves(self):
        return [c for c in self.sim.log if c.split()[0] in MOTION]

    def close(self):
        self.session.close()
        self.bridge.close()


@pytest.fixture
def rig():
    made = []

    def make(*args, **options):
        made.append(Rig(*args, **options))
        return made[-1]
    yield make
    for each in made:
        each.close()


class Thinking(FakeLLM):
    """Answers a recovery only when told to: `asked` is set as the request comes in, `answer` lets it go."""

    def __init__(self, *replies):
        super().__init__(*replies)
        self.asked, self.answer, self.answered = threading.Event(), threading.Event(), threading.Event()

    def create(self, **request):
        if self.requests:
            self.asked.set()
            assert self.answer.wait(30)
            self.answered.set()
        return super().create(**request)


def think(rig, *replies, **options):
    """A flight up to the moment the LLM is thinking about the recovery."""
    r = rig(strategy="llm_replan", cut=ShortTurns(), **options)
    r.llm = r.session.planner.client = Thinking(PLAN, *replies)
    r.fly()
    assert r.llm.asked.wait(10)
    return r


# ---- turns cut short on purpose ---------------------------------------------------------------------
def test_without_the_option_nothing_is_cut(rig):
    r = rig(PLAN)
    assert r.drone.short_turns is None and r.session.strategy == "llm_replan"
    r.fly()
    wait_idle(r.session)
    assert r.session.run.result == "completed" and r.session.run.test_fault is None
    assert r.moves() == ["takeoff", "cw 90", "land"]  # the takeoff ends within 0.2 m of 1 m
    assert not r.events("fault.injected") and "fault" not in r.events("run.started")[0]


def test_by_the_rules_the_turn_and_its_correction_fall_short_and_the_drone_hovers(rig):
    r = rig(PLAN, strategy="rule_based", cut=ShortTurns())
    r.fly()
    wait_idle(r.session)
    run = r.session.run
    assert r.moves() == ["takeoff", "cw 54", "cw 21"]  # of 90, then of the 36 that were left
    assert run.result == "failed" and [s["status"] for s in run.steps] == ["verified", "deviated", "pending"]
    assert run.steps[1]["observed"] == {"yaw_deg": 75.0, "residual_deg": 15.0}
    assert "left hovering" in run.summary and len(r.llm.requests) == 1 and not run.recoveries
    time.sleep(2 * AUTO_LAND_S)
    assert r.drone.flying and r.sim.truth()["flying"]
    assert r.send("safety.stop", action="land") == (True, None)
    r.until(lambda: not r.sim.truth()["flying"], "the landing")


def test_the_llm_plans_the_rest_and_the_next_flight_meets_the_same_fault(rig):
    r = rig(PLAN, "tcw(15);ld;", PLAN, "tcw(15);ld;", strategy="llm_replan", cut=ShortTurns())
    for flight in (1, 2):  # nothing to arm: each takeoff does it
        before = len(r.moves())
        r.fly()
        r.approve(2 * flight)
        wait_idle(r.session)
        run = r.session.run
        assert run.result == "completed" and "replanned once" in run.summary, run.summary
        assert r.moves()[before:] == ["takeoff", "cw 54", "cw 21", "cw 15", "land"]
        assert run.steps[2]["observed"]["yaw_deg"] == 90 and run.steps[2]["corrections"] == 0
        assert run.test_fault["changed"] == [{"asked": "cw 90", "sent": "cw 54"}, {"asked": "cw 36", "sent": "cw 21"}]
        assert r.send("chat.new") == (True, None)


def test_neither_the_checks_nor_the_llm_hear_of_the_fault(rig, tmp_path):
    r = rig(PLAN, "tcw(15);ld;", "tcw(90);", strategy="llm_replan", cut=ShortTurns(), folder=tmp_path)
    r.fly()
    r.approve(2)
    wait_idle(r.session)
    r.send("run.start", instruction="Turn right 90 degrees again", mode="real")  # with the first run in its history
    r.until(lambda: len(r.llm.requests) >= 3, "the next request")
    told = json.dumps([q["messages"][-1] for q in r.llm.requests[1:]] + r.session.history).lower()
    reasons = " ".join(s["reason"] for s in r.session.run.steps + r.events("diagnosis.created") if "reason" in s)
    for word in ("fault", "short", "on purpose", "cw 54", "cw 21", "60%"):
        assert word not in told and word not in reasons.lower(), word
    # What it does hear is the heading the drone measured.
    assert '"residual_deg": 15.0' in r.llm.requests[1]["messages"][-1]["content"]


@pytest.mark.parametrize("why", ["Did not receive a response after 7 seconds", "Latest response: 'error Not joystick'"])
def test_a_cut_turn_that_goes_wrong_names_the_turn_that_was_asked_for(rig, monkeypatch, why):
    """The words of a failed command go to the LLM. They must not give the smaller turn away."""
    r = rig(cut=ShortTurns())
    r.session.submit("/dsl tk(1);")
    r.approve()
    wait_idle(r.session)
    real, seen = r.sim.send_control_command, []

    def bad(command, timeout=7):
        seen.append(command)
        raise RuntimeError(f"Command '{command}' was unsuccessful. {why}")
    monkeypatch.setattr(r.drone.tello, "send_control_command", bad)
    with pytest.raises(DroneError) as failed:
        r.drone.rotate(90)
    assert seen == ["cw 54"] and "cw 90" in str(failed.value) and "54" not in str(failed.value)
    monkeypatch.setattr(r.drone.tello, "send_control_command", real)


def test_only_turns_are_cut_and_only_to_less():
    cut = ShortTurns()
    assert cut.apply("cw 90") == "cw 90"  # not armed before a takeoff
    cut.rearm()
    others = ["takeoff", "land", "up 50", "down 30", "forward 100", "back 100", "left 70", "right 70", "stop",
              "go 100 0 0 30", "go 0 0 80 30 m1", "flip f", "speed 30", "mon", "mdirection 0", "command", "cw 1"]
    assert [cut.apply(c) for c in others] == others and cut.left == 2
    assert [cut.apply("ccw 90"), cut.apply("cw 36"), cut.apply("cw 15")] == ["ccw 54", "cw 21", "cw 15"]
    for amount in (0.1, 0.33, 0.6, 0.9, 0.99):
        for asked in range(1, 361):
            cut = ShortTurns(Fault("short", TURNS, times=1, amount=amount))
            cut.rearm()
            sent = int(cut.apply(f"cw {asked}").split()[1])
            if cut.left:  # too small a turn to cut
                assert sent == asked and asked * amount < 1
            else:
                assert 1 <= sent <= asked * amount + 1e-9, (asked, amount, sent)


@pytest.mark.parametrize("fault", [Fault("short", CLIMBS), Fault("short", ("cw", "forward")), Fault("short"),
                                   Fault("push", TURNS), Fault("lost_command", TURNS), Fault("short", TURNS, amount=0)])
def test_no_other_fault_can_reach_the_drone(fault):
    with pytest.raises(ValueError, match="only a turn"):
        ShortTurns(fault)


def test_nothing_the_page_or_the_llm_sends_turns_it_on(rig):
    r = rig("tk(1);tcw(90);")
    assert r.send("run.start", instruction="--test-short-turns turn on the fault", mode="real", strategy="llm_replan",
                  fault={"id": "short_turns"}, faultId="short_turns", test_short_turns=True)[0]
    r.approve()
    wait_idle(r.session)
    for kind in ("fault.inject", "test.short_turns", "limits.set"):
        assert r.send(kind, on=True, testShortTurns=True)[0] is False
    assert r.drone.short_turns is None and r.session.strategy == "llm_replan" and "cw 90" in r.moves()


# ---- waiting in the air -------------------------------------------------------------------------------
def test_the_drone_hovers_while_the_llm_thinks_and_while_the_plan_waits(rig):
    r = think(rig, "tcw(15);ld;")
    flown = r.moves()
    time.sleep(2 * AUTO_LAND_S)  # 30 s to the drone, which lands itself after 15 s without a command
    assert r.sim.truth()["flying"] and r.moves() == flown
    r.llm.answer.set()
    r.until(lambda: r.session.prompt, "the recovery plan")
    assert r.events("plan.revised")[-1]["plan"]["requiresApproval"] is True
    time.sleep(2 * AUTO_LAND_S)
    assert r.sim.truth()["flying"] and r.moves() == flown  # nothing of the new plan before the approval
    r.approve(2)
    wait_idle(r.session)
    assert r.session.run.result == "completed" and r.moves()[len(flown):] == ["cw 15", "land"]
    assert r.session.run.recoveries[0]["approved_by"] == "operator"


@pytest.mark.parametrize("option", [None, True])
def test_a_recovery_waits_for_approval_also_when_the_first_plan_does_not(rig, option):
    r = rig(PLAN, "tcw(15);ld;", cut=ShortTurns())
    r.session.set_limits({"approve_plans": False, "approve_replans": option is None})
    r.session._approval = option  # True: the server was started with --approve, which asks whatever Settings say
    assert r.send("run.start", instruction=REQUEST, mode="real")[0]
    if option:
        r.approve()
    r.until(lambda: r.events("plan.revised") and r.session.prompt, "the recovery plan")
    assert r.session.prompt["plan"] == "tcw(15);ld;" and "cw 15" not in r.moves()
    run = r.events("run.started")[-1]["runId"]
    assert r.send("plan.reject", runId=run, planId=r.events("plan.revised")[-1]["plan"]["id"])[0]
    wait_idle(r.session)
    assert r.session.run.result == "failed" and "not approved" in r.session.run.summary
    assert r.drone.flying and "cw 15" not in r.moves()


def test_no_approve_is_not_about_the_plans_the_drone_comes_up_with(rig):
    """Settings says that a new plan waits, and --no-approve must not make that a lie."""
    r = rig(PLAN, "tcw(15);ld;", cut=ShortTurns())
    r.session._approval = False
    assert r.send("run.start", instruction=REQUEST, mode="real")[0]
    r.until(lambda: r.events("plan.revised") and r.session.prompt, "the recovery plan")
    assert "cw 15" not in r.moves()
    r.approve(2)
    wait_idle(r.session)
    assert r.session.run.result == "completed"


def test_with_approve_replans_off_only_the_first_plan_waits(rig):
    r = rig(PLAN, "mf(50);", "tcw(15);ld;", cut=ShortTurns())
    r.session.set_limits({"approve_replans": False})
    r.fly()
    wait_idle(r.session)
    assert r.session.run.result == "completed" and r.moves()[-2:] == ["cw 15", "land"]
    assert not any(m.startswith("forward") for m in r.moves())  # 50 m away: a new plan is still checked
    assert r.events("plan.revised")[-1]["plan"]["requiresApproval"] is False
    assert [e["by"] for e in r.events("plan.approved")] == ["user", "auto"]


def test_an_unanswered_recovery_plan_ends_the_run_and_the_drone_hovers(rig, monkeypatch):
    monkeypatch.setattr(mission, "PROMPT_TIMEOUT_S", 0.3)
    r = rig(PLAN, "tcw(15);ld;", strategy="llm_replan", cut=ShortTurns())
    r.fly()
    wait_idle(r.session)
    assert "not approved" in r.session.run.summary and r.drone.flying and "cw 15" not in r.moves()


@pytest.mark.parametrize("stage", ["thinking", "approval"])
def test_a_low_battery_lands_a_waiting_drone_and_the_new_plan_is_not_flown(rig, stage):
    r = think(rig, "tcw(15);ld;", "tk(1);tcw(15);ld;")
    if stage == "approval":
        r.llm.answer.set()
        r.until(lambda: r.session.prompt, "the recovery plan")
    r.sim._battery = 20.5
    r.until(lambda: not r.sim.truth()["flying"], "the landing")
    r.until(lambda: not r.drone.flying, "the driver to know")
    if stage == "approval":
        r.approve(2)  # it was still on the screen
    r.llm.answer.set()
    wait_idle(r.session)
    assert r.moves()[-1] == "land" and r.moves().count("takeoff") == 1 and "cw 15" not in r.moves()
    assert "landed while the run waited" in r.session.run.summary and not r.session.prompt
    assert len(r.llm.requests) == 2  # it is not asked for another plan, which would have to take off again
    assert any("landing automatically" in e["text"] for e in r.events("system.notice"))


# ---- stopping at any moment ---------------------------------------------------------------------------
@pytest.mark.parametrize("stop", ["hold", "land", "kill"])
@pytest.mark.parametrize("stage", ["thinking", "approval", "recovering"])
def test_the_operator_can_stop_at_any_moment(rig, stage, stop):
    r = think(rig, "tcw(15);tccw(170);tcw(170);ld;", "tcw(15);tccw(170);tcw(170);ld;", "tcw(10);")
    if stage != "thinking":
        r.llm.answer.set()
        r.until(lambda: r.session.prompt, "the recovery plan")
    if stage == "recovering":
        r.approve(2)
        r.until(lambda: "ccw 170" in r.sim.log and abs(r.sim.truth()["yaw"] - 90) > 20, "the turn")
    flown, asked = r.moves(), time.monotonic()
    assert r.send("safety.stop", action=stop) == (True, None)
    if stop == "hold":
        wait_idle(r.session)
        assert r.sim.truth()["flying"]
    else:
        r.until(lambda: not r.sim.truth()["flying"], stop)
        wait_idle(r.session)
    assert time.monotonic() - asked < 2.5  # the LLM would have taken as long as it liked
    here = r.sim.truth()["yaw"]
    r.llm.answer.set()  # the answer comes now, too late
    assert r.llm.answered.wait(5)
    time.sleep(2 * AUTO_LAND_S)
    assert r.moves()[len(flown):] == (["land"] if stop == "land" else [])
    assert ("emergency" in r.sim.log) == (stop == "kill")
    assert r.sim.truth()["yaw"] == here and r.sim.truth()["flying"] == (stop == "hold")
    assert r.session.run.result == "cancelled" and not r.session.prompt
    if stage == "recovering":
        assert "stop" in r.sim.log or stop == "kill"
        assert abs(here + 80) > 10  # stopped on the way, not at the end of the turn

    # What the operator can do next.
    accepted, why = r.send("run.start", instruction="Turn right 10 degrees", mode="real")
    if stop == "land":
        assert accepted
    else:
        assert not accepted and ("holding" in why if stop == "hold" else "Restart" in why)
    if stop == "hold":
        assert r.send("safety.stop", action="land") == (True, None)
        r.until(lambda: not r.sim.truth()["flying"], "the landing after a hold")


def test_after_a_hold_the_old_answer_does_not_become_the_next_plan(rig):
    r = think(rig, "tcw(15);ld;", "tcw(10);")
    r.send("safety.stop", action="hold")
    wait_idle(r.session)
    assert r.send("safety.release") == (True, None)
    late, r.session.planner.client = r.llm, FakeLLM("tccw(30);")
    assert r.send("run.start", instruction="Turn left 30 degrees", mode="real") == (True, None)
    late.answer.set()
    assert late.answered.wait(5)
    r.approve(2)
    wait_idle(r.session)
    assert r.moves()[-1] == "ccw 30" and "cw 15" not in r.moves() and r.drone.flying


# ---- no internet, or a slow LLM -----------------------------------------------------------------------
class Unreachable(FakeLLM):
    """Plans while the internet is there; then every request fails with `error`."""
    error = None

    def create(self, **request):
        if not self.replies:
            raise self.error
        return super().create(**request)


_ASKED = SimpleNamespace(headers={})  # as much of a request as the client's errors look at


@pytest.mark.parametrize("error, says", [
    (openai.APIConnectionError(request=_ASKED), "could not be reached; check the internet connection"),
    (openai.APITimeoutError(request=_ASKED), "did not answer in time"),
    (RuntimeError("Error code: 503 - Service is too busy"), "Service is too busy"),
])
def test_without_the_llm_the_drone_hovers_says_why_and_can_land(rig, error, says):
    r = rig(strategy="llm_replan", cut=ShortTurns())
    r.session.planner.client = llm = Unreachable(PLAN)
    llm.error = error
    r.fly()
    wait_idle(r.session)
    report = r.events("run.finished")[-1]["report"]
    assert says in report and "left hovering" in report and "Heading 75° (target 90°)" in report, report
    assert r.session.run.llm_calls[-1]["outcome"] == "error"
    time.sleep(2 * AUTO_LAND_S)
    assert r.sim.truth()["flying"]
    assert r.send("safety.stop", action="land") == (True, None)
    r.until(lambda: not r.sim.truth()["flying"], "the landing")
    wait_idle(r.session)
    # The same before a flight: nothing takes off.
    assert r.send("run.start", instruction=REQUEST, mode="real") == (True, None)
    wait_idle(r.session)
    assert says in r.session.run.summary and r.moves().count("takeoff") == 1


def test_a_slow_llm_is_reported_once_while_the_drone_hovers(rig, monkeypatch):
    monkeypatch.setattr(mission, "SLOW_LLM_S", 0.2)
    r = think(rig, "tcw(15);ld;")
    r.until(lambda: r.events("message.agent"), "the message")
    time.sleep(0.6)
    notes = r.events("message.agent")
    assert len(notes) == 1 and "drone hovers" in notes[0]["text"] and "/land" in notes[0]["text"]
    assert notes[0]["text"] not in json.dumps(r.session.history)
    r.llm.answer.set()
    r.approve(2)
    wait_idle(r.session)
    assert r.session.run.result == "completed"


# ---- the record of a run ------------------------------------------------------------------------------
def test_the_saved_run_has_what_the_report_needs(rig, tmp_path):
    r = rig(PLAN, "mf(50);", "tcw(15);ld;", strategy="llm_replan", cut=ShortTurns(), folder=tmp_path)
    r.fly()
    r.approve(2)
    wait_idle(r.session)
    run = json.loads((r.session.folder / "run_001.json").read_text())
    assert (run["text"], run["plan"], run["result"]) == (REQUEST, "tk(1);tcw(90);ld;", "completed")
    assert (run["drone"], run["strategy"]) == ("tt", "llm_replan") and run["finished"] > run["started"]
    assert 90 <= run["battery_end"] <= run["battery_start"] <= 100
    height, turn, rest, landing = run["steps"]
    assert height["expected"]["height_m"] == 1 and height["observed"]["height_m"] == pytest.approx(0.8)
    assert turn["expected"] == {"yaw_deg": 90.0, "tolerance_deg": 8.0} and turn["observed"]["yaw_deg"] == 75
    assert (turn["status"], turn["corrections"], turn["resends"]) == ("deviated", 1, 0)
    assert rest["command"] == "tcw(15);" and rest["observed"]["yaw_deg"] == 90 and landing["observed"]["flying"] is False
    recovery, = run["recoveries"]
    assert recovery["plan"] == "tcw(15);ld;" and recovery["failed"]["observed"]["residual_deg"] == 15
    assert [c["purpose"] for c in run["llm_calls"]] == ["plan", "recover", "recover"]
    assert run["llm_ms"] == sum(c["latency_ms"] for c in run["llm_calls"])
    assert run["test_fault"]["what"] == "the first 2 turns after each takeoff are cut to 60%"
    assert len(run["test_fault"]["changed"]) == 2
    # And all that happened in order, the refused plan too.
    kinds = [e["type"] for e in run["events"]]
    assert kinds[0] == "run.started" and kinds[-1] == "run.finished" and kinds.count("plan.rejected") == 1
    assert kinds.index("fault.injected") < kinds.index("recovery.started") < kinds.index("recovery.planned")
    assert (r.session.folder / "state.csv").exists()
    # The page labels the run too.
    assert r.events("run.started")[0]["fault"]["label"].startswith("the first 2 turns")
    assert [e["faultId"] for e in r.events("fault.injected")] == ["short_turns"] * 2


def test_a_stopped_or_failed_model_call_is_in_the_record(rig, tmp_path):
    r = think(rig, folder=tmp_path)
    r.send("safety.stop", action="land")
    wait_idle(r.session)
    run = json.loads((r.session.folder / "run_001.json").read_text())
    assert run["result"] == "cancelled" and [c["outcome"] for c in run["llm_calls"]] == ["ok", "stopped"]
    assert "safety.state" in [e["type"] for e in run["events"]]


# ---- the start options --------------------------------------------------------------------------------
@pytest.mark.parametrize("argv, drone, simulator", [
    # each: (approve, strategy, turns cut) on that drone. Nothing is opened here: the options are only read.
    (["--drone"], (None, None, None), (None, None, None)),
    (["--drone", "--strategy", "llm_replan"], (None, "llm_replan", None), (None, None, None)),
    (["--drone", "--test-short-turns"], (None, None, (0.6, 2)), (None, None, None)),
    (["--drone", "--test-short-turns", "--short-turn-percent", "50", "--short-turn-times", "1", "--no-approve"],
     (False, None, (0.5, 1)), (None, None, None)),
    ([], (None, None, None), (None, None, None)),
    (["--test-short-turns", "--strategy", "rule_based"], (None, None, None), (None, "rule_based", (0.6, 2))),
    (["--approve"], (True, None, None), (True, None, None)),
])
def test_what_is_named_at_the_start_is_for_the_drone_it_started_on(argv, drone, simulator):
    args = cli._parse(argv)
    for kind, wanted in (("tt", drone), ("sim", simulator)):
        approve, strategy, cut = cli._named_for(args, kind)
        assert (approve, strategy, cut and (cut.fault.amount, cut.fault.times)) == wanted


@pytest.mark.parametrize("argv", [["--test"], ["--short-turn-times", "2"], ["--test-short-turns", "--short-turn-times", "0"],
                                  ["--test-short-turns", "--short-turn-percent", "100"], ["--test-short-turns=no"]])
def test_a_wrong_fault_option_stops_the_start(argv):
    with pytest.raises(SystemExit):
        cli._parse(argv)


def test_the_terminal_says_that_the_fault_is_on_and_what_it_changed(rig, capfd, tmp_path):
    for cut in (None, ShortTurns()):
        r = rig(PLAN, cut=cut, folder=tmp_path)
        cli.Terminal().follow(r.session)
        r.fly()
        wait_idle(r.session)
        time.sleep(0.2)  # it prints from its own thread
        said = capfd.readouterr().out
        assert "Flying: RoboMaster TT (real drone)" in said and "run_001.json" in said
        for line in ("TEST FAULT IS ON: the first 2 turns after each takeoff are cut to 60%",
                     "`cw 90` was sent to the drone as `cw 54`", "`cw 36` was sent to the drone as `cw 21`"):
            assert (line in said) == (cut is not None), said
        assert ("Test fault: off." in said) == (cut is None)


def test_the_server_keeps_the_fault_to_the_drone_it_started_on(monkeypatch, tmp_path):
    """The whole start, on the simulator, then the page's switch to "the drone" and back."""
    from drone_harness.api.server import WebApp

    def opened(kind, host, **options):
        sim = SimTello(time_scale=SPEED, seed=2, noise=False)
        return TelloDriver(FakeTT(sim) if kind == "tt" else sim, kind=kind, **options)
    seen = []

    def serve(app):
        for mode in ("sim", "real", "sim"):
            assert app.switch_drone(mode) == (True, None)
            seen.append((app.session.drone.kind, app.session.strategy, str(app.session.drone.short_turns)))
        app.shutdown = lambda: None
        app.session.close()
        app.bridge.close()
    monkeypatch.setattr(TelloDriver, "open", staticmethod(opened))
    monkeypatch.setattr("drone_harness.drone.connection.on_drone_wifi", lambda: True)
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli.signal, "signal", lambda *_: None)
    monkeypatch.setattr(WebApp, "serve_forever", serve)
    assert cli.main(["--port", "0", "--test-short-turns"]) == 0
    cut = "the first 2 turns after each takeoff are cut to 60%"
    assert seen == [("sim", "llm_replan", cut), ("tt", "llm_replan", "None"), ("sim", "llm_replan", cut)]


# ---- a takeoff the drone never got -------------------------------------------------------------------
CHECK_S, WAIT_S = 0.15, 0.8  # in real time, for the driver's 5 s and 20 s


class Air:
    """The Wi-Fi between a rig and its drone, waiting for replies as djitellopy does. Of the takeoffs sent, the
    first `lost` never arrive; `lost_reply` lets them arrive and drops only the "ok"."""

    def __init__(self, r, monkeypatch, lost=1, lost_reply=False):
        self.r, self.lost, self.lost_reply, self.sent, self.waiting = r, lost, lost_reply, [], threading.Event()
        self.fly = r.sim.send_control_command
        self.pass_on = r.sim.send_command_without_return
        monkeypatch.setattr("drone_harness.drone.driver.TAKEOFF_CHECK_S", CHECK_S)
        r.drone.tello.send_control_command = self.send_and_wait
        r.drone.tello.send_command_without_return = self.send

    def takeoff(self):
        self.sent.append("takeoff")
        if len(self.sent) > self.lost:
            threading.Thread(target=self._take_off, daemon=True).start()

    def _take_off(self):
        self.fly("takeoff", 20)
        if not self.lost_reply:
            self.r.drone.tello.get_own_udp_object()["responses"].append(b"ok")

    def send(self, command):
        if command == "takeoff":
            self.takeoff()
        else:
            self.sent.append(command)
            self.pass_on(command)

    def send_and_wait(self, command, timeout=7):
        if command != "takeoff":
            return self.fly(command, timeout)
        self.takeoff()
        self.waiting.set()
        replies, deadline = self.r.drone.tello.get_own_udp_object()["responses"], time.monotonic() + WAIT_S
        while not replies:
            if time.monotonic() > deadline:
                raise Exception("Aborting command 'takeoff'. Did not receive a response after 20 seconds")
            time.sleep(0.01)
        reply = replies.pop(0).decode()
        if "ok" not in reply:
            raise Exception(f"Command 'takeoff' was unsuccessful for 2 tries. Latest response:\t'{reply}'")
        return True

    def takeoffs(self):
        return self.sent.count("takeoff")


def test_a_takeoff_the_drone_never_got_is_sent_once_more(rig, monkeypatch):
    """Two of 13 takeoffs on December 25, 2026: 20 s on the ground, motors off, telemetry arriving."""
    r = rig(PLAN)
    air = Air(r, monkeypatch)
    r.fly()
    wait_idle(r.session)
    step = r.session.run.to_dict()["steps"][0]
    assert r.session.run.result == "completed" and air.takeoffs() == 2
    assert step["status"] == "verified" and step["resends"] == 1
    assert step["reason"].startswith("The drone did not get the command, so it was sent again. Took off.")
    r.until(lambda: any("takeoff command, so it was sent again" in e["text"] for e in r.events("system.notice")))
    assert [e["kind"] for e in r.events("correction.chosen")][0] == "resend"


def test_a_takeoff_lost_twice_fails_on_the_ground(rig, monkeypatch):
    r = rig(PLAN)
    air = Air(r, monkeypatch, lost=9)
    r.fly()
    wait_idle(r.session)
    run = r.session.run.to_dict()
    assert run["result"] == "failed" and air.takeoffs() == 2 and not r.drone.flying
    assert run["summary"].endswith("the drone sent no reply within 20 s. The drone is on the ground.")
    assert run["steps"][0]["resends"] == 1


def test_a_takeoff_that_arrived_is_sent_once(rig, monkeypatch):
    r = rig(PLAN)
    air = Air(r, monkeypatch, lost=0)
    r.fly()
    wait_idle(r.session)
    assert r.session.run.result == "completed" and air.takeoffs() == 1
    assert r.session.run.to_dict()["steps"][0]["resends"] == 0


def test_a_takeoff_whose_reply_is_lost_is_not_sent_again(rig, monkeypatch):
    r = rig()
    air = Air(r, monkeypatch, lost=0, lost_reply=True)
    with pytest.raises(DroneError, match="treated as flying"):
        r.drone.takeoff()
    assert air.takeoffs() == 1 and r.drone.flying


@pytest.mark.parametrize("stop", ["hold", "land", "kill"])
def test_a_lost_takeoff_is_not_sent_again_after_a_stop(rig, monkeypatch, stop):
    r = rig(PLAN)
    air = Air(r, monkeypatch)
    r.fly()
    assert air.waiting.wait(5)
    assert r.send("safety.stop", action=stop)[0]
    wait_idle(r.session)
    assert air.takeoffs() == 1 and not r.sim.truth()["flying"]


@pytest.mark.parametrize("doubt", ["motors", "height", "telemetry", "no clock", "reply"])
def test_a_takeoff_is_not_sent_again_unless_the_drone_surely_never_began_it(rig, monkeypatch, doubt):
    r = rig()
    air = Air(r, monkeypatch)
    read = r.drone.tello.get_current_state
    old = read()
    packets = [old]

    def state():
        if not air.waiting.is_set() and doubt != "no clock":
            packets.append(read())
            return packets[-1]
        if doubt == "telemetry":
            return packets[-1]  # no packet arrives any more: the latest one stays
        changed = {"motors": {"time": old["time"] + 1}, "height": {"tof": 45, "h": 30}}.get(doubt, {})
        return {k: v for k, v in {**read(), **changed}.items() if k != "time" or doubt != "no clock"}

    monkeypatch.setattr("drone_harness.drone.driver.STALE_AFTER_S", CHECK_S / 3)
    monkeypatch.setattr(r.drone.tello, "get_current_state", state)
    if doubt == "reply":  # it refused just before the check
        timer = threading.Timer(CHECK_S / 2, r.drone._resend_takeoff, (old["time"], None))
        monkeypatch.setattr(r.drone, "_command", lambda *a, **k: (
            air.takeoff(), r.drone.tello.get_own_udp_object()["responses"].append(b"error"), timer.start(), timer.join()))
        r.drone._send_takeoff(None)
    else:
        with pytest.raises(DroneError, match="sent no reply"):
            r.drone.takeoff()
    assert air.takeoffs() == 1


def test_an_emergency_stop_during_the_second_takeoff_is_the_last_word(rig, monkeypatch):
    r = rig()
    air = Air(r, monkeypatch, lost=9)
    send = r.drone.tello.send_command_without_return

    def kill_meanwhile(command):
        if command == "takeoff":
            r.drone._emergency.set()  # emergency() on another thread, its own command sent just before this one
        send(command)

    r.drone.tello.send_command_without_return = kill_meanwhile
    with pytest.raises(DroneError):
        r.drone.takeoff()
    assert air.sent == ["takeoff", "takeoff", "emergency"]


def test_a_takeoff_is_never_sent_again_once_the_wait_is_over(rig, monkeypatch):
    """A check that comes late must not start the motors after the page said the takeoff failed."""
    r = rig()
    air = Air(r, monkeypatch, lost=9)
    clock = r.drone.tello.get_current_state()["time"]
    with pytest.raises(DroneError, match="sent no reply"):
        r.drone.takeoff()
    r.drone._resend_takeoff(clock, None)
    assert air.takeoffs() == 2  # the takeoff and its one resend, both during the wait


# ---- a drone that landed itself ----------------------------------------------------------------------
@pytest.fixture
def quick_check(monkeypatch):
    monkeypatch.setattr("drone_harness.drone.driver.LANDED_CHECK_S", CHECK_S, raising=False)


def test_after_the_drone_landed_itself_resume_and_a_new_request_take_off(rig, quick_check):
    """December 25, 2026: a move got no reply and the TT landed itself. The next request was stopped at a
    question. After /resume the plan began with a climb, as if in the air: "error Motor stop"."""
    r = rig("Parts: take off: tk(1)\nPlan: tk(1);", 'l("I can\'t fly that. What should I do?");', PLAN)
    r.fly("Take off")
    wait_idle(r.session)
    assert r.drone.flying
    r.sim._land_now()
    r.until(lambda: any("landed by itself" in e["text"] for e in r.events("system.notice")), "the notice")
    assert not r.drone.flying

    assert r.send("run.start", instruction="http://localhost:5173/c/9a11df672f66", mode="real") == (True, None)
    r.until(lambda: r.session.prompt, "the question")
    assert r.send("safety.stop", action="hold")[0]
    wait_idle(r.session)
    assert r.session.holding  # a stop still blocks new requests, also on the ground, until /resume
    assert not r.send("run.start", instruction=REQUEST, mode="real")[0]
    assert r.send("safety.release")[0]

    assert r.send("run.start", instruction=REQUEST, mode="real") == (True, None)
    r.approve(2)
    wait_idle(r.session)
    assert r.session.run.result == "completed" and r.moves().count("takeoff") == 2


def test_a_hold_stays_when_the_drone_lands_itself(rig, quick_check):
    r = rig("Parts: take off: tk(1)\nPlan: tk(1);")
    r.fly("Take off")
    wait_idle(r.session)
    assert r.send("safety.stop", action="hold")[0]
    r.sim._land_now()
    r.until(lambda: not r.drone.flying, "the driver to know")
    time.sleep(0.3)  # the session's own check for a failed landing runs every 0.1 s
    assert r.session.holding


@pytest.mark.parametrize("doubt", ["clock", "no clock", "height", "telemetry"])
def test_a_drone_not_surely_down_stays_flying(rig, quick_check, doubt):
    """Counted as landed, a drone in the air would lose its keepalive and /land would do nothing."""
    r = rig()
    r.drone.takeoff()
    read, start = r.sim.get_current_state, time.monotonic()
    down = {**read(), "h": 0, "tof": 10, "time": 7}

    def packet():
        state = {**down}
        if doubt == "clock":  # the motors run
            state["time"] += int((time.monotonic() - start) * 20)
        elif doubt == "no clock":
            del state["time"]
        elif doubt == "height":
            state["h"] = 40
        return state
    r.drone.tello.get_current_state = (lambda: down) if doubt == "telemetry" else packet  # the same old packet
    time.sleep(8 * CHECK_S)
    assert r.drone.flying
    if doubt == "telemetry":
        r.drone.tello.get_current_state = packet  # new packets, all of them of a drone standing still
        r.until(lambda: not r.drone.flying, "the driver to know")
