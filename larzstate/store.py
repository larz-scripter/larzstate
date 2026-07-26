"""Checkpoint stores for durable workflows.

A workflow's progress (which steps finished, the shared context, each step's
result) is written here after every step, so a crashed or interrupted run can be
resumed exactly where it left off. :class:`MemoryStore` is ephemeral;
:class:`FileStore` persists one JSON file per run and survives restarts.
"""

import json
import os
import threading


class MemoryStore(object):
    """Non-durable, in-process checkpoint store."""

    def __init__(self):
        self._runs = {}
        self._lock = threading.RLock()

    def load(self, run_id):
        with self._lock:
            state = self._runs.get(run_id)
            return dict(state) if state else None

    def save(self, run_id, state):
        with self._lock:
            self._runs[run_id] = dict(state)

    def delete(self, run_id):
        with self._lock:
            self._runs.pop(run_id, None)


class FileStore(object):
    """Durable checkpoint store: one fsync'd JSON file per run."""

    def __init__(self, path):
        self.path = path
        os.makedirs(path, exist_ok=True)

    def _file(self, run_id):
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in str(run_id))
        return os.path.join(self.path, safe + ".json")

    def load(self, run_id):
        try:
            with open(self._file(run_id)) as f:
                return json.load(f)
        except (IOError, ValueError):
            return None

    def save(self, run_id, state):
        p = self._file(run_id)
        tmp = p + ".tmp"
        with open(tmp, "w") as f:
            json.dump(state, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)

    def delete(self, run_id):
        try:
            os.remove(self._file(run_id))
        except OSError:
            pass
