# Changelog

## 0.1.0

First release. Pure Python, zero dependencies.

- Workflow: ordered steps (@wf.step), shared mutable context, per-step retries
  (+delay), durable checkpoint after every step, crash-resume by run_id
  (completed steps skipped, idempotent on completed runs).
- Saga compensation: @step.compensate; on failure, completed steps' compensations
  run in reverse.
- Stores: MemoryStore + fsync'd FileStore (one JSON per run).
- StateMachine: data-defined transitions with guards, actions, on_enter/on_exit,
  wildcard from "*", history, can()/allowed_events().
- 16 tests incl. crash-resume and saga rollback.
