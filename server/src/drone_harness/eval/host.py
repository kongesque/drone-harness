"""An evaluation server's runs: where they are kept, the one attached, and starting or deleting one.

`--baseline` attaches a BenchmarkHost to the web app. The Evaluation page starts runs through it
with a model, a plan setting, a thinking level and a size; `--start` starts one from the command
line instead. One run goes at a time, since every episode takes over the app's flight session.
"""
from __future__ import annotations

from pathlib import Path
import shutil
import threading
from typing import Callable

from drone_harness.eval.catalog import HOW_TO_FIX, NO_KEY, OLLAMA_FAULTS, ModelCatalog
from drone_harness.eval.experiments import FeedbackResults
from drone_harness.eval.models import MAX_FAILED_REQUESTS, SETTINGS, _provider
from drone_harness.eval.results import RUN_ID
from drone_harness.eval.runner import BaselineRunner
from drone_harness.eval.scenarios import CATEGORIES, load_scenarios, quick_scenarios
from drone_harness.flight.dsl import Envelope
from drone_harness.planner import OllamaClient, create_planner, is_local
from drone_harness.planner.llm import MODELS
from drone_harness.planner.ollama import PREFIX

# What the page offers, and the repetitions of each: quick is one scenario of each category.
SIZES = {"quick": 1, "full": 5}


class BenchmarkHost:
    def __init__(self, planner, *, runtime_dir: Path, envelope: Envelope | None = None, suite: str = "tt",
                 categories: tuple[str, ...] = CATEGORIES, time_scale: float = 0.1, one_shot: bool = False,
                 on_session: Callable | None = None, on_done: Callable[[BaselineRunner, dict], None] | None = None,
                 catalog: ModelCatalog | None = None):
        """`planner` is the server's own; None when it has no API key, and then only local models fly."""
        if time_scale <= 0:
            raise ValueError("Time scale must be positive.")
        if not categories:
            raise ValueError("Choose at least one scenario category.")
        load_scenarios(categories, suite)
        self.planner = planner
        self.catalog = catalog or ModelCatalog()
        self.runtime_dir = runtime_dir
        self.feedback = FeedbackResults(runtime_dir / "feedback")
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

    def _planner(self, model: str | None, effort: str | None):
        """The planner for a run, and for a local model its digest. ValueError says why there is none.
        Ordinary missions keep to `Planner.with_model`, which knows only DeepSeek's models."""
        own = self.planner
        wanted = model or getattr(own, "model", None)
        if wanted is None:
            raise ValueError("Choose a model.")
        digest = None
        if is_local(wanted):
            if model is not None:  # the evaluation flies local models without thinking
                if effort not in (None, "instant"):
                    raise ValueError("Local models run with thinking off.")
                effort = "instant"
            digest = self.catalog.require_local(wanted)
        if own is not None and wanted == own.model:
            planner = own
        elif own is not None and not is_local(own.model) and not is_local(wanted):
            planner = own.with_model(wanted)
        elif is_local(wanted) or wanted in MODELS:
            planner = create_planner(self.envelope, model=wanted)
            if planner is None:
                raise ValueError(HOW_TO_FIX[NO_KEY])
        else:
            raise ValueError(f"Model {wanted!r} is not available.")
        return (planner if effort is None else planner.with_effort(effort)), digest

    def start(self, *, model: str | None = None, effort: str | None = None, plan: str | None = None,
              quick: bool = False, limit: int | None = None, repetitions: int = 5) -> BaselineRunner:
        """Starts a run in the background. Raises ValueError, with a reason, when it cannot.
        `plan` is one of SETTINGS (default: the server's own); `quick` flies one scenario of each category."""
        busy = "A run is going. Stop it first."
        if self.running:
            raise ValueError(busy)
        if repetitions < 1:
            raise ValueError("Repetitions must be at least 1.")
        if limit is not None and limit < 1:
            raise ValueError("Limit must be at least 1.")
        if plan is not None and (not isinstance(plan, str) or plan not in SETTINGS):
            raise ValueError(f"Unknown plan setting {plan!r}.")
        # Ollama is asked here, before the lock: a slow answer must not hold up the page.
        planner, digest = self._planner(model, effort)
        client, options = None, {}
        if digest is not None:
            client = OllamaClient()
            try:
                provider = _provider(planner.model, client, {planner.model.removeprefix(PREFIX): digest})
            except OLLAMA_FAULTS as exc:
                raise ValueError(f"Ollama could not be asked: {exc}") from exc
            options = {"provider": provider, "max_failed_requests": MAX_FAILED_REQUESTS,
                       "prepare": lambda: client.load(planner.model)}
        scenarios = (quick_scenarios if quick else load_scenarios)(self.categories, self.suite)[:limit]
        with self._lock:
            if self.running:
                raise ValueError(busy)
            try:
                runner = BaselineRunner(planner, scenarios, repetitions=repetitions, time_scale=self.time_scale,
                                        one_shot=self.one_shot if plan is None else SETTINGS[plan], envelope=self.envelope,
                                        speed_cm_s=self.envelope.speed_cm_s, runtime_dir=self.runtime_dir,
                                        on_session=self.on_session, suite=self.suite, **options)
            except FileExistsError:
                raise ValueError("A run started this second already. Try again.") from None
            self.runner = runner
            self._busy = True

            def run():
                try:
                    try:
                        result = runner.run()
                    finally:
                        try:
                            if self.on_finish is not None:
                                self.on_finish()
                        finally:
                            if client is not None:
                                self._unload(client, planner.model)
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

    @staticmethod
    def _unload(client: OllamaClient, model: str):
        """Free the GPU. The run is over either way, so a model that stays loaded is no error."""
        try:
            client.unload(model)
        except OLLAMA_FAULTS:
            pass

    def start_size(self, size: str, *, model: str | None = None, effort: str | None = None,
                   plan: str | None = None) -> BaselineRunner:
        if not isinstance(size, str) or size not in SIZES:
            raise ValueError(f"Unknown run size {size!r}.")
        return self.start(model=model, effort=effort, plan=plan, quick=size == "quick", repetitions=SIZES[size])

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
