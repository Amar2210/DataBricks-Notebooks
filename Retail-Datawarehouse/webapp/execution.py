"""One bounded owner, not a thread-pool queue or a remote cancellation API."""

from dataclasses import dataclass, field
import json
import threading
import time

from .contract import Failure


@dataclass
class Task:
    done: threading.Event = field(default_factory=threading.Event)
    expired: threading.Event = field(default_factory=threading.Event)
    result: str | None = None
    failure: Failure | None = None


class ExecutionOwner:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._slot = threading.Lock()

    def run(self, work, deadline):
        if self.clock() >= deadline:
            raise Failure("deadline_exceeded")
        if not self._slot.acquire(blocking=False):
            raise Failure("busy")
        task = Task()

        def check():
            if task.expired.is_set() or self.clock() >= deadline:
                raise Failure("deadline_exceeded")

        def worker():
            try:
                check()
                result = work(check)
                check()
                # Include normalization/JSON encoding in ownership and budget.
                encoded = json.dumps(result, allow_nan=False, separators=(",", ":"))
                check()
                task.result = encoded
            except Failure as exc:
                task.failure = exc
            except Exception:
                task.failure = Failure("internal_error")
            finally:
                # work() has completed its cleanup before relinquishing capacity.
                self._slot.release()
                task.done.set()

        try:
            threading.Thread(target=worker, name="kpi-execution", daemon=True).start()
        except Exception:
            self._slot.release()
            raise Failure("internal_error") from None
        remaining = max(0, deadline - self.clock())
        if not task.done.wait(remaining) or self.clock() >= deadline:
            task.expired.set()
            raise Failure("deadline_exceeded")
        if task.failure is not None:
            raise task.failure
        return task.result
