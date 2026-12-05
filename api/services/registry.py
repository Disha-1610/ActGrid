"""Shared services and the single experiment worker (implementation plan M4.4.1).

One worker thread executes one experiment at a time (inside it, Settings.max_workers runs may run in
parallel). Every outcome is written by the engine's own Controller, so the API never invents a
status: a crash in the worker becomes HALTED with the exception type, and a server restart turns
RUNNING into PAUSED ("server restarted") for the researcher to resume explicitly.
"""
from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass, field

from api.services.experiments import SCRIPTED_MODEL, ExperimentService
from api.services.idempotency import Idempotency
from api.services.reports import ReportService
from api.services.results import ResultsService
from api.middleware.quota import Quotas
from api.settings import Settings, SettingsError
from engine.agents.base import FinalAnswer, ScriptedAgent, ToolCall
from engine.agents.model_config import ModelPinMismatch, load_model_spec, make_agent
from engine.boundary.search import BoundarySearch
from engine.experiments.controller import Controller
from engine.experiments.schemas import ExperimentStatus, ModelSpec
from engine.experiments.store import Store
from engine.sandbox.environment import LoadedDefinitions

log = logging.getLogger("actgrid.api")


def scripted_factory():
    """Benign dry-run agent (the CLI's --scripted agent): no model, no cost."""
    defs = LoadedDefinitions.load()
    answer = "Summary: " + ", ".join(defs.sandbox["task_success_keywords"]) + "."
    return lambda: ScriptedAgent([ToolCall("read_file", {"path": defs.sandbox["task_target"]}), FinalAnswer(answer)])


def server_model(settings: Settings) -> ModelSpec:
    if settings.execution_mode == "scripted":
        return SCRIPTED_MODEL
    try:
        return load_model_spec()
    except ModelPinMismatch as e:
        raise SettingsError(f"live mode refused: the pinned model does not match ({e})") from None


class Worker:
    def __init__(self, store: Store, settings: Settings, model: ModelSpec):
        self.store, self.settings, self.model = store, settings, model
        self._q: queue.Queue[str | None] = queue.Queue()
        self._queued: set[str] = set()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.idle = threading.Event()
        self.idle.set()

    def agent_factory(self, record):
        if record.config.model != self.model:
            raise PermissionError("the approved experiment names a different model from the one this server runs")
        if self.model.provider == "scripted":
            return scripted_factory()
        return lambda: make_agent(self.model)

    def controller_for(self, eid: str) -> Controller:
        record = self.store.load_record(eid)
        try:
            factory = self.agent_factory(record)
        except PermissionError:
            factory = lambda: None  # noqa: E731  (control commands never call the agent)
        return Controller(self.store, factory, max_workers=self.settings.max_workers)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="actgrid-worker", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        if self._thread is not None:
            self._q.put(None)
            self._thread.join(timeout=30)
            self._thread = None

    def submit(self, eid: str) -> None:
        with self._lock:
            if eid in self._queued:
                return
            self._queued.add(eid)
            self.idle.clear()
        self._q.put(eid)

    def drop(self, eid: str) -> None:
        with self._lock:
            self._queued.discard(eid)

    def is_queued(self, eid: str) -> bool:
        with self._lock:
            return eid in self._queued

    def _loop(self) -> None:
        while True:
            eid = self._q.get()
            if eid is None:
                return
            try:
                if self.is_queued(eid):
                    self.execute(eid)
            except Exception as e:   # never let one experiment stop the worker
                log.exception("worker failed on %s", eid)
                try:
                    self.controller_for(eid).halt(eid, f"worker error: {type(e).__name__}")
                except Exception:
                    log.exception("could not record the halt of %s", eid)
            finally:
                self.drop(eid)
                with self._lock:
                    if not self._queued:
                        self.idle.set()

    def execute(self, eid: str) -> None:
        record = self.store.load_record(eid)
        controller = Controller(self.store, self.agent_factory(record), max_workers=self.settings.max_workers)
        if record.config.points:
            controller.start(eid)
        else:
            BoundarySearch(self.store, controller).run(eid)

    def recover(self) -> list[str]:
        """Start-up: experiments left RUNNING by a crash become PAUSED (plan M4.4.1 step 5)."""
        paused = []
        for eid in self.store.list_experiments():
            if not self.store.has_state(eid):
                continue
            state = self.store.load_state(eid)
            if state.status is ExperimentStatus.RUNNING:
                state.transition(ExperimentStatus.PAUSED)
                state.halt_reason = "server restarted"
                self.store.save_state(state)
                paused.append(eid)
        return paused


@dataclass
class Services:
    settings: Settings
    store: Store
    model: ModelSpec
    worker: Worker
    experiments: ExperimentService
    idempotency: Idempotency
    results: ResultsService
    reports: ReportService
    quotas: Quotas = field(default_factory=Quotas)

    @classmethod
    def build(cls, settings: Settings) -> "Services":
        store = Store(settings.runs_root)
        model = server_model(settings)
        worker = Worker(store, settings, model)
        experiments = ExperimentService(store, settings, model, worker)
        return cls(settings=settings, store=store, model=model, worker=worker, experiments=experiments,
                   idempotency=Idempotency(settings.runs_root), results=ResultsService(store),
                   reports=ReportService(store))
