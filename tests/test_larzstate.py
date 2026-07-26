"""larzstate test suite — pure stdlib unittest, zero dependencies."""

import shutil
import tempfile
import unittest

from larzstate import (
    FileStore,
    MemoryStore,
    StateMachine,
    TransitionError,
    Workflow,
    WorkflowFailed,
)


class TestStateMachine(unittest.TestCase):
    def make(self):
        return StateMachine(initial="draft", transitions=[
            {"event": "submit", "from": "draft", "to": "review"},
            {"event": "approve", "from": "review", "to": "published",
             "guard": lambda m, **k: k.get("by") == "editor"},
            {"event": "reject", "from": "review", "to": "draft"},
            {"event": "archive", "from": "*", "to": "archived"},
        ])

    def test_transition(self):
        sm = self.make()
        self.assertEqual(sm.state, "draft")
        self.assertEqual(sm.trigger("submit"), "review")

    def test_not_allowed(self):
        sm = self.make()
        with self.assertRaises(TransitionError):
            sm.trigger("approve")            # not in review yet

    def test_guard_blocks(self):
        sm = self.make()
        sm.trigger("submit")
        with self.assertRaises(TransitionError):
            sm.trigger("approve", by="intern")
        self.assertEqual(sm.trigger("approve", by="editor"), "published")

    def test_can(self):
        sm = self.make()
        self.assertTrue(sm.can("submit"))
        self.assertFalse(sm.can("approve"))

    def test_wildcard_from(self):
        sm = self.make()
        sm.trigger("submit")
        self.assertEqual(sm.trigger("archive"), "archived")

    def test_callbacks_and_action(self):
        events = []
        sm = StateMachine(
            initial="a",
            transitions=[{"event": "go", "from": "a", "to": "b",
                          "action": lambda m, **k: events.append("action")}],
            on_enter={"b": lambda m, **k: events.append("enter-b")},
            on_exit={"a": lambda m, **k: events.append("exit-a")},
        )
        sm.trigger("go")
        self.assertEqual(events, ["exit-a", "action", "enter-b"])

    def test_history(self):
        sm = self.make()
        sm.trigger("submit")
        sm.trigger("reject")
        self.assertEqual(sm.history, ["draft", "review", "draft"])


class TestWorkflowBasics(unittest.TestCase):
    def test_runs_in_order(self):
        wf = Workflow("t")
        order = []

        @wf.step()
        def a(ctx):
            order.append("a")
            return 1

        @wf.step()
        def b(ctx):
            order.append("b")
            return 2

        r = wf.run("r1", {})
        self.assertTrue(r.ok)
        self.assertEqual(order, ["a", "b"])
        self.assertEqual(r.results, {"a": 1, "b": 2})

    def test_context_shared_and_mutated(self):
        wf = Workflow("t")

        @wf.step()
        def a(ctx):
            ctx["x"] = 10

        @wf.step()
        def b(ctx):
            ctx["x"] += 5

        r = wf.run("r1", {"x": 0})
        self.assertEqual(r.context["x"], 15)

    def test_retries_then_succeeds(self):
        wf = Workflow("t")
        attempts = {"n": 0}

        @wf.step(retries=3)
        def flaky(ctx):
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise RuntimeError("not yet")
            return "ok"

        r = wf.run("r1", {})
        self.assertTrue(r.ok)
        self.assertEqual(attempts["n"], 3)

    def test_failure_raises(self):
        wf = Workflow("t")

        @wf.step(retries=1)
        def bad(ctx):
            raise ValueError("nope")

        with self.assertRaises(WorkflowFailed) as ctx:
            wf.run("r1", {})
        self.assertEqual(ctx.exception.step, "bad")


class TestSagaCompensation(unittest.TestCase):
    def test_compensations_run_in_reverse(self):
        wf = Workflow("t")
        log = []

        @wf.step()
        def a(ctx):
            log.append("a")

        @a.compensate
        def _(ctx):
            log.append("undo-a")

        @wf.step()
        def b(ctx):
            log.append("b")

        @b.compensate
        def _(ctx):
            log.append("undo-b")

        @wf.step()
        def c(ctx):
            raise RuntimeError("fail at c")

        with self.assertRaises(WorkflowFailed) as e:
            wf.run("r1", {})
        self.assertTrue(e.exception.compensated)
        # a and b ran, c failed -> compensate b then a
        self.assertEqual(log, ["a", "b", "undo-b", "undo-a"])

    def test_no_compensation_when_no_comp_defined(self):
        wf = Workflow("t")

        @wf.step()
        def a(ctx):
            pass

        @wf.step()
        def b(ctx):
            raise RuntimeError("x")

        with self.assertRaises(WorkflowFailed) as e:
            wf.run("r1", {})
        self.assertFalse(e.exception.compensated)   # a had no compensation


class TestDurabilityResume(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _wf(self, counter):
        wf = Workflow("t", store=FileStore(self.dir))

        @wf.step()
        def a(ctx):
            counter.append("a")
            ctx["a_done"] = True

        @wf.step()
        def b(ctx):
            counter.append("b")
            if not ctx.get("allow_b"):
                raise RuntimeError("b not allowed yet")

        return wf

    def test_resume_skips_completed_steps(self):
        counter = []
        wf = self._wf(counter)
        # first run: a succeeds, b fails
        with self.assertRaises(WorkflowFailed):
            wf.run("order-1", {"allow_b": False})
        self.assertEqual(counter, ["a", "b"])
        self.assertEqual(wf.status("order-1"), "failed")

        # fix the condition and resume: a is NOT re-run, only b
        counter2 = []
        wf2 = self._wf(counter2)
        # persist the fix into the checkpointed context
        state = wf2.store.load("order-1")
        state["status"] = "running"
        state["context"]["allow_b"] = True
        wf2.store.save("order-1", state)
        r = wf2.run("order-1")
        self.assertTrue(r.ok)
        self.assertEqual(counter2, ["b"])       # only b re-ran; a was skipped

    def test_completed_run_is_idempotent(self):
        counter = []
        wf = self._wf(counter)
        wf.run("order-2", {"allow_b": True})
        self.assertEqual(counter, ["a", "b"])
        # running again returns immediately without re-executing steps
        r = wf.run("order-2")
        self.assertTrue(r.ok)
        self.assertEqual(counter, ["a", "b"])   # unchanged

    def test_memory_store_also_resumes(self):
        counter = []
        store = MemoryStore()
        wf = Workflow("t", store=store)

        @wf.step()
        def a(ctx):
            counter.append("a")

        @wf.step()
        def b(ctx):
            counter.append("b")
            raise RuntimeError("boom")

        with self.assertRaises(WorkflowFailed):
            wf.run("m1", {})
        state = store.load("m1")
        self.assertEqual(state["completed"], ["a"])


if __name__ == "__main__":
    unittest.main()
