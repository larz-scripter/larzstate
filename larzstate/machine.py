"""A finite state machine with guards, actions, and enter/exit callbacks.

    from larzstate import StateMachine

    sm = StateMachine(initial="draft", transitions=[
        {"event": "submit",  "from": "draft",  "to": "review"},
        {"event": "approve", "from": "review", "to": "published",
         "guard": lambda m, **k: k.get("by") == "editor"},
        {"event": "reject",  "from": "review", "to": "draft"},
    ])

    sm.state                     # "draft"
    sm.can("submit")             # True
    sm.trigger("submit")         # -> "review"
    sm.trigger("approve", by="editor")   # guard passes -> "published"

Transitions are pure data, so a machine's rules are easy to inspect, serialize,
or generate.
"""


class TransitionError(Exception):
    """Raised when an event isn't allowed from the current state, or a guard
    rejects it."""


class StateMachine(object):
    def __init__(self, initial, transitions, on_enter=None, on_exit=None):
        self.state = initial
        self.initial = initial
        self._transitions = list(transitions)
        self._on_enter = on_enter or {}
        self._on_exit = on_exit or {}
        self.history = [initial]

    def _find(self, event):
        for t in self._transitions:
            if t["event"] != event:
                continue
            froms = t["from"]
            froms = [froms] if isinstance(froms, str) else froms
            if self.state in froms or "*" in froms:
                return t
        return None

    def can(self, event, **kwargs):
        """Whether ``event`` is allowed right now (including any guard)."""
        t = self._find(event)
        if t is None:
            return False
        guard = t.get("guard")
        return True if guard is None else bool(guard(self, **kwargs))

    def trigger(self, event, **kwargs):
        """Fire an event. Runs the guard (if any), the exit callback of the old
        state, the transition action, and the enter callback of the new state,
        then updates :attr:`state`. Raises :class:`TransitionError` if not
        allowed."""
        t = self._find(event)
        if t is None:
            raise TransitionError(
                "event %r not allowed from state %r" % (event, self.state))
        guard = t.get("guard")
        if guard is not None and not guard(self, **kwargs):
            raise TransitionError("guard rejected event %r" % event)
        old, new = self.state, t["to"]
        if old in self._on_exit:
            self._on_exit[old](self, **kwargs)
        if t.get("action"):
            t["action"](self, **kwargs)
        self.state = new
        self.history.append(new)
        if new in self._on_enter:
            self._on_enter[new](self, **kwargs)
        return new

    def allowed_events(self):
        """Events that can currently fire (ignoring guards)."""
        return sorted({t["event"] for t in self._transitions
                       if self._find(t["event"]) is not None})

    def __repr__(self):
        return "StateMachine(state=%r)" % self.state
