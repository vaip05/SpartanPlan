"""Thread-safe queue between the web server and the coordinator agent."""

import queue

_JOBS: queue.Queue = queue.Queue()


def enqueue(job: dict) -> None:
    _JOBS.put(job)


def drain() -> list[dict]:
    jobs = []
    while True:
        try:
            jobs.append(_JOBS.get_nowait())
        except queue.Empty:
            return jobs
