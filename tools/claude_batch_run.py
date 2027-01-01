"""Schedule the calls of a claude:batch run under its limits: jobs, cap, call count, retries.

Usage: from claude_batch_run import Batch, Job, Limits
All bookkeeping happens in the calling thread; worker threads only run one command each.
"""

import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass

import claude_batch_call as call
from claude_batch_io import Results

MIN_SHARE = 0.01  # one cent: a smaller budget cannot pay for a call
EPSILON = 1e-9  # float sums of costs


@dataclass
class Limits:
    jobs: int = 1
    cap: float | None = None
    max_calls: int | None = None
    retries: int = 2
    wait: float = 30
    max_wait: float = 900
    timeout: float = 600
    cost_field: str = "total_cost_usd"


@dataclass
class Job:
    key: str
    index: int
    input: str
    prompt: str
    attempts: int = 0
    cost: float | None = None
    charged: float = 0.0
    not_before: float = 0.0


class Batch:
    def __init__(self, results: Results, limits: Limits, build, model: str, shares: bool):
        """`build(budget)` returns the argv; `shares` means the command enforces a budget."""
        self.results, self.limits, self.build, self.model = results, limits, build, model
        self.shares = shares
        self.spent, self.reported = results.spent, results.reported
        # The highest cost one call is known to have had; None until one is seen.
        self.highest, self.unpriced = results.highest, False
        self.calls, self.paused_until = 0, 0.0
        self.done, self.failed = 0, []
        self.stop, self.refused, self.note = "", "", ""

    def _share(self, running: dict, ready: int) -> float | None:
        """The amount one more call may spend, or None when it must not start now."""
        limits = self.limits
        if limits.max_calls is not None and self.calls >= limits.max_calls:
            self.stop = f"call limit {limits.max_calls} reached"
            return None
        if limits.cap is None:
            return 0.0
        unknown = self.highest is None and not self.unpriced
        if unknown and running:
            return None  # one call alone until a cost is known
        expected = self.highest or 0.0
        reserved = sum(max(share, expected) for _, share in running.values())
        left = limits.cap - self.spent - reserved
        least = max(expected, MIN_SHARE if self.shares else 0.0)
        if left <= 0 or left < least - EPSILON:
            if not running:
                self.stop = f"cost cap {limits.cap:g} reached"
            return None
        if not self.shares:
            return expected
        count = 1 if unknown else min(limits.jobs - len(running), ready)
        if limits.max_calls is not None:
            count = min(count, limits.max_calls - self.calls)
        count = min(count, int((left + EPSILON) / least))
        return max(int(left / count * 10000) / 10000, expected)

    def _record(self, job: Job, outcome: call.Outcome) -> None:
        self.results.append(
            {
                "id": job.key,
                "index": job.index,
                "input": job.input,
                "status": "ok" if outcome.ok else "error",
                "result": outcome.result,
                "error": outcome.error,
                "cost": job.cost,
                "charged": round(job.charged, 6),
                "attempts": job.attempts,
                "model": self.model,
            }
        )
        if outcome.ok:
            self.done += 1
        else:
            self.failed.append((job.index, outcome.error))

    def _charge(self, job: Job, outcome: call.Outcome, share: float) -> None:
        if outcome.cost is not None:
            self.reported = True
            # A refused call that cost nothing says nothing about the next one.
            if outcome.ok or outcome.cost > 0:
                self.highest = max(self.highest or 0.0, outcome.cost)
            job.cost = (job.cost or 0) + outcome.cost
        # No cost came back: count the most the call could have spent.
        charge = outcome.cost
        if charge is None:
            charge = max(share, self.highest or 0.0)
        job.charged += charge
        self.spent += charge
        if self.limits.cap is None or self.reported:
            return
        if self.limits.max_calls is None:
            why = f" ({outcome.error})" if outcome.error else ""
            self.refused = (
                f"the command reported no cost{why}, so --cap cannot be honoured; give --max-calls"
            )
        else:
            self.unpriced = self.unpriced or outcome.ok
            self.note = "cost not reported: --cap not honoured, --max-calls is the limit"

    def _finish(self, job: Job, outcome: call.Outcome, share: float, queue: list) -> None:
        self._charge(job, outcome, share)
        again = not outcome.ok and outcome.retryable and job.attempts <= self.limits.retries
        if not again or self.refused:
            if outcome.rate_limited and not outcome.ok:
                self.stop = "rate limit did not lift"
            self._record(job, outcome)
            return
        delay = self.limits.wait * 2 ** (job.attempts - 1)
        delay = min(max(delay, outcome.retry_after), self.limits.max_wait)
        if outcome.rate_limited:
            self.paused_until = time.monotonic() + delay
        job.not_before = time.monotonic() + delay
        queue.insert(0, job)

    def _launch(self, pool: ThreadPoolExecutor, queue: list, running: dict) -> None:
        while queue and len(running) < self.limits.jobs and not (self.stop or self.refused):
            now = time.monotonic()
            ready = next((job for job in queue if job.not_before <= now), None)
            if ready is None or now < self.paused_until:
                return
            share = self._share(running, sum(job.not_before <= now for job in queue))
            if share is None:
                return
            queue.remove(ready)
            ready.attempts += 1
            self.calls += 1
            argv = self.build(share if self.limits.cap is not None and self.shares else None)
            future = pool.submit(
                call.run, argv, ready.prompt, self.limits.timeout, self.limits.cost_field
            )
            running[future] = (ready, share)

    def run(self, queue: list[Job]) -> int:
        """Work the queue; returns how many inputs were left without any call."""
        running: dict = {}
        with ThreadPoolExecutor(max_workers=self.limits.jobs) as pool:
            try:
                while True:
                    self._launch(pool, queue, running)
                    if not running:
                        if not queue or self.stop or self.refused:
                            break
                        time.sleep(0.05)
                        continue
                    finished, _ = wait(running, timeout=0.2, return_when=FIRST_COMPLETED)
                    for future in finished:
                        job, share = running.pop(future)
                        self._finish(job, future.result(), share, queue)
            except KeyboardInterrupt:
                self.stop = "interrupted"
                call.kill_all()
                for job, share in running.values():
                    # Its cost is unknown: count the most it could have spent.
                    job.charged += max(share, self.highest or 0.0)
                    queue.append(job)
        # A job stopped between retries keeps its cost in the file.
        for job in queue:
            if job.attempts:
                self._record(job, call.Outcome(False, error=f"stopped: {self.stop or 'refused'}"))
        return sum(not job.attempts for job in queue)
