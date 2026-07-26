"""larzstate — durable workflows, sagas, and state machines. Pure Python, zero deps.

Two complementary tools for modelling processes that must be correct even when
things crash:

* **Workflow** — an ordered pipeline of steps with **durable, resumable
  execution**. Progress is checkpointed after every step, so an interrupted run
  resumes exactly where it stopped; steps retry on failure; and a failed workflow
  **compensates** (rolls back) its completed steps in reverse — the saga pattern.
* **StateMachine** — a finite state machine with guards, actions, and enter/exit
  callbacks, defined as plain data.

No broker, no database required (bring your own store — memory or file, or plug in
larzdb).

    from larzstate import Workflow

    wf = Workflow("checkout")

    @wf.step(retries=3)
    def reserve(ctx): ctx["res"] = reserve_stock(ctx["items"])

    @reserve.compensate
    def _(ctx): release_stock(ctx["res"])

    @wf.step()
    def charge(ctx): ctx["charge"] = charge_card(ctx["amount"])

    wf.run("order-123", {"items": [...], "amount": 100})   # resumable, atomic-ish

Part of the Larz stack — https://github.com/larz-scripter/larzstate
"""

from .machine import StateMachine, TransitionError
from .store import FileStore, MemoryStore
from .workflow import Step, Workflow, WorkflowFailed, WorkflowResult

__version__ = "0.1.0"

__all__ = [
    "Workflow", "WorkflowFailed", "WorkflowResult", "Step",
    "StateMachine", "TransitionError",
    "MemoryStore", "FileStore", "__version__",
]
