"""A benchmark server's runs: where they are kept, the one attached, and starting or deleting one.

`--baseline` attaches a BenchmarkHost to the web app. The Benchmark page starts runs through it
with a model, a thinking level and a size; `--start` starts one from the command line instead.
One run goes at a time, since every episode takes over the app's flight session.
"""
from __future__ import annotations

from pathlib import Path
import shutil
import threading
from typing import Callable

from drone_harness.eval.results import RUN_ID
from drone_harness.eval.runner import BaselineRunner
from drone_harness.eval.scenarios import CATEGORIES, load_scenarios
from drone_harness.flight.dsl import Envelope

# What the page offers: (scenarios, repetitions); None is every scenario.
SIZES = {"quick": (3, 1), "full": (None, 5)}


class BenchmarkHost:
    def __init__(self, planner, *, runtime_dir: Path, envelope: Envelope | None = None, suite: str = "tt",
                 categories: tuple[str, ...] = CATEGORIES, time_scale: float = 0.1, one_shot: bool = False,
                 on_session: Callable | None = None, on_done: Callable[[BaselineRunner, dict], None] | None = None):
        if time_scale <= 0:
            raise ValueError("Time scale must be positive.")
        if not categories:
            raise ValueError("Choose at least one scenario category.")
        load_scenarios(categories, suite)
        self.planner = planner
        self.runtime_dir = runtime_dir
        self.root = runtime_dir / "baselines"
        self.envelope = envelope or Envelope()
        self.suite = suite
        self.categories = categories
        self.time_scale = time_scale
        self.one_shot = one_shot
        self.on_session = on_session
        self.on_done = on_done or (lambda runner, result: None)
        self.on_finish: Callable[[], None] | None = None
        self.runner: BaselineRunner | None = None  # the latest run started here
        self._thread: threading.Thread | None = None
        self._busy = False
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._busy or (self.runner is not None and self.runner.running)

    def cancel(self):
        with self._lock:
            runner = self.runner
        if runner is not None:
            runner.cancel()

    def stop(self, timeout: float = 5.0) -> None:
        """Cancels any active baseline run and waits for its background thread to finish."""
        self.cancel()
        with self._lock:
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)

    def start(self, *, model: str | None = None, effort: str | None = None, limit: int | None = None,
              repetitions: int = 5) -> BaselineRunner:
        """Starts a run in the background. Raises ValueError, with a reason, when it cannot."""
        with self._lock:
            if self.running:
                raise ValueError("A baseline is already running. Stop it first.")
            if repetitions < 1:
                raise ValueError("Repetitions must be at least 1.")
            if limit is not None and limit < 1:
                raise ValueError("Limit must be at least 1.")
            planner = self.planner
            if model is not None:
                planner = planner.with_model(model)
            if effort is not None:
                planner = planner.with_effort(effort)
            scenarios = load_scenarios(self.categories, self.suite)
            if limit is not None:
                scenarios = scenarios[:limit]
            if not scenarios:
                raise ValueError("No scenarios selected.")
            try:
                runner = BaselineRunner(planner, scenarios, repetitions=repetitions, time_scale=self.time_scale,
                                        one_shot=self.one_shot, envelope=self.envelope,
                                        speed_cm_s=self.envelope.speed_cm_s, runtime_dir=self.runtime_dir,
                                        on_session=self.on_session, suite=self.suite)
            except FileExistsError:
                raise ValueError("A run started this second already. Try again.") from None
            self.runner = runner
            self._busy = True

            def run():
                try:
                    try:
                        result = runner.run()
                    finally:
                        if self.on_finish is not None:
                            self.on_finish()
                    self.on_done(runner, result)
                finally:
                    with self._lock:
                        self._busy = False
                        if self._thread is thread:
                            self._thread = None

            thread = threading.Thread(target=run, name="baseline", daemon=True)
            self._thread = thread
        try:
            thread.start()
        except Exception:
            with self._lock:
                self._busy = False
                if self._thread is thread:
                    self._thread = None
            raise
        return runner

    def start_size(self, size: str, *, model: str | None = None, effort: str | None = None) -> BaselineRunner:
        if not isinstance(size, str) or size not in SIZES:
            raise ValueError(f"Unknown run size {size!r}.")
        limit, repetitions = SIZES[size]
        return self.start(model=model, effort=effort, limit=limit, repetitions=repetitions)

    def live(self) -> tuple[str | None, dict | None]:
        """The attached run's folder name and snapshot, if it still exists."""
        with self._lock:
            runner = self.runner
            busy = self._busy
        if runner is None:
            return None, None
        exists = not runner.folder.is_symlink() and (runner.folder / "config.json").is_file()
        if not exists:
            if busy or runner.running:
                runner.cancel()
            else:
                with self._lock:
                    if self.runner is runner:
                        self.runner = None
                return None, None
        snap = runner.snapshot()
        if busy and snap["status"] != "running":
            snap = {**snap, "status": "running"}
        return runner.folder.name, snap

    def delete(self, run_id: str) -> None:
        """Deletes a finished run's folder. Raises ValueError, with a reason, when it cannot."""
        with self._lock:
            if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
                raise ValueError("No such run.")
            if self.running and self.runner is not None and self.runner.folder.name == run_id:
                raise ValueError("Stop the run before deleting it.")
            folder = self.root / run_id
            if folder.is_symlink() or not folder.is_dir() or not (folder / "config.json").is_file():
                raise ValueError("No such run.")
            shutil.rmtree(folder)
            if self.runner is not None and self.runner.folder.name == run_id:
                self.runner = None
