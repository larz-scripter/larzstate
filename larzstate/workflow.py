"""Durable workflows with retries and saga-style compensation.

Define a workflow as an ordered list of named steps. Running it executes each
step, **checkpointing progress after every one**, so if the process crashes you
can call :meth:`Workflow.run` again with the same ``run_id`` and it resumes from
the first unfinished step — completed steps are never re-run. Each step can retry
on failure, and each may register a **compensation**; if the workflow ultimately
fails, the compensations of the already-completed steps run in reverse order to
undo their effects (the saga pattern).

    from larzstate import Workflow

    wf = Workflow("checkout")

    @wf.step(retries=3)
    def reserve(ctx):
        ctx["reservation"] = reserve_stock(ctx["items"])

    @reserve.compensate
    def _(ctx):
        release_stock(ctx["reservation"])

    @wf.step()
    def charge(ctx):
        ctx["charge_id"] = charge_card(ctx["amount"])

    result = wf.run("order-123", {"items": [...], "amount": 100})
    result.status        # "completed" or raises WorkflowFailed (compensated)
"""

import time

from .store import MemoryStore


class WorkflowFailed(Exception):
    """A step exhausted its retries. ``step`` is the failing step's name,
    ``cause`` the last exception, and ``compensated`` whether rollback ran."""

    def __init__(self, step, cause, compensated):
        self.step = step
        self.cause = cause
        self.compensated = compensated
        super(WorkflowFailed, self).__init__(
            "workflow failed at step %r: %s (compensated=%s)"
            % (step, cause, compensated))


class Step(object):
    def __init__(self, func, name, retries=0, retry_delay=0):
        self.func = func
        self.name = name
        self.retries = retries
        self.retry_delay = retry_delay
        self.comp = None

    def compensate(self, func):
        """Register the compensation for this step (a callable taking the
        context). Returns ``func`` so it can be used as a decorator."""
        self.comp = func
        return func

    def __call__(self, ctx):
        return self.func(ctx)


class WorkflowResult(object):
    def __init__(self, status, context, results):
        self.status = status              # "completed"
        self.context = context
        self.results = results            # {step_name: return value}

    @property
    def ok(self):
        return self.status == "completed"

    def __repr__(self):
        return "WorkflowResult(status=%r, steps=%d)" % (self.status, len(self.results))


class Workflow(object):
    """An ordered pipeline of steps with durable, resumable execution."""

    def __init__(self, name, store=None):
        self.name = name
        self.store = store or MemoryStore()
        self.steps = []

    # -- definition --------------------------------------------------------

    def step(self, func=None, name=None, retries=0, retry_delay=0):
        """Register a step. Usable bare (``@wf.step``) or with options
        (``@wf.step(retries=3)``). Steps run in registration order and each
        receives the shared mutable ``context`` dict."""
        def register(f):
            s = Step(f, name or f.__name__, retries=retries, retry_delay=retry_delay)
            self.steps.append(s)
            return s
        return register(func) if func is not None else register

    # -- execution ---------------------------------------------------------

    def run(self, run_id, context=None):
        """Run (or resume) the workflow identified by ``run_id``. Returns a
        :class:`WorkflowResult` on success; raises :class:`WorkflowFailed` (after
        running compensations) if a step exhausts its retries."""
        state = self.store.load(run_id) or {
            "status": "running", "completed": [], "context": context or {},
            "results": {},
        }
        if state["status"] == "completed":
            return WorkflowResult("completed", state["context"], state["results"])
        # a fresh context passed on resume is ignored — the checkpointed one wins
        ctx = state["context"]
        completed = state["completed"]
        results = state["results"]

        for s in self.steps:
            if s.name in completed:
                continue                                  # already done, skip
            try:
                result = self._run_step(s, ctx)
            except Exception as e:
                compensated = self._compensate(completed, ctx)
                state["status"] = "failed"
                state["failed_step"] = s.name
                self.store.save(run_id, state)
                raise WorkflowFailed(s.name, e, compensated)
            results[s.name] = result
            completed.append(s.name)
            state["context"] = ctx
            self.store.save(run_id, state)                # checkpoint after each step

        state["status"] = "completed"
        self.store.save(run_id, state)
        return WorkflowResult("completed", ctx, results)

    def _run_step(self, step, ctx):
        attempt = 0
        while True:
            try:
                return step(ctx)
            except Exception:
                if attempt >= step.retries:
                    raise
                attempt += 1
                if step.retry_delay:
                    time.sleep(step.retry_delay)

    def _compensate(self, completed, ctx):
        """Run compensations for completed steps in reverse order. Returns True
        if any compensation ran."""
        ran = False
        by_name = {s.name: s for s in self.steps}
        for name in reversed(completed):
            step = by_name.get(name)
            if step and step.comp:
                try:
                    step.comp(ctx)
                    ran = True
                except Exception:
                    # best-effort rollback; keep unwinding the rest
                    ran = True
        return ran

    def status(self, run_id):
        state = self.store.load(run_id)
        return state["status"] if state else None
