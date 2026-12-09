# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Work that only the process's main thread may do: drawing on macOS.

VTK ends the process on macOS when it draws on any other thread. A program that answers on other threads (the MCP
server) therefore keeps its main thread free for that: it starts itself with :func:`serve_beside`, and :func:`call`
from any thread carries the work to the main thread and waits for it. Only the drawing queues up there; everything else
goes on as before. Other platforms need none of this and run the work where it is asked for.
"""

from __future__ import annotations

import queue
import sys
import threading
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any, TypeVar

T = TypeVar("T")
Job = tuple[Callable[[], Any], "Future[Any]"]
POLL_S = 0.2  # the main thread looks up this often, so that a signal (SIGTERM, Ctrl+C) is acted on promptly


class NoMainThread(RuntimeError):
    """The work needs the main thread and nothing there can take it."""


def needed(platform: str | None = None) -> bool:
    """True where drawing is only possible on the main thread. *platform* is for tests."""
    return (platform or sys.platform) == "darwin"


_lock = threading.Lock()
_jobs: queue.Queue[Job | None] | None = None  # open while serve_beside() is running


def call(work: Callable[[], T]) -> T:
    """The result of *work*, run on the main thread where this platform needs that."""
    if not needed() or threading.current_thread() is threading.main_thread():
        return work()
    done: Future[T] = Future()
    with _lock:
        if _jobs is None:
            raise NoMainThread(
                "on macOS images can only be drawn on the main thread of a program, and this is another thread"
            )
        _jobs.put((work, done))
    return done.result()


def serve_beside(server: Callable[[], None]) -> None:
    """Run *server* until it returns; where needed, on a side thread while this thread does the main-thread work."""
    if not needed():
        server()
        return
    global _jobs
    jobs: queue.Queue[Job | None] = queue.Queue()
    failure: list[BaseException] = []

    def run() -> None:
        try:
            server()
        except BaseException as exc:  # noqa: BLE001 - raised again on the main thread
            failure.append(exc)
        finally:
            jobs.put(None)

    with _lock:
        _jobs = jobs
    try:
        threading.Thread(target=run, name="server", daemon=True).start()
        while True:
            try:
                job = jobs.get(timeout=POLL_S)
            except queue.Empty:
                continue
            if job is None:
                break
            _do(*job)
    finally:
        with _lock:
            _jobs = None
        _refuse(jobs)
    if failure:
        raise failure[0]


def _do(work: Callable[[], Any], done: Future[Any]) -> None:
    try:
        result = work()
    except Exception as exc:  # noqa: BLE001 - it belongs to the thread that asked
        done.set_exception(exc)
    except BaseException:  # the program is being stopped while it works
        done.set_exception(NoMainThread("the program is stopping"))
        raise
    else:
        done.set_result(result)


def _refuse(jobs: queue.Queue[Job | None]) -> None:
    """Nobody takes what is still queued: tell the threads that wait for it."""
    while True:
        try:
            job = jobs.get_nowait()
        except queue.Empty:
            return
        if job is not None:
            job[1].set_exception(NoMainThread("the program is stopping"))
