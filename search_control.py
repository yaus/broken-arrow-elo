"""Cooperative control of this application's OCR and public API requests."""
from contextlib import contextmanager
import subprocess
import threading
import time


class SearchCancelled(Exception):
    pass


class SearchControl:
    def __init__(self, paused=False):
        self.condition = threading.Condition()
        self.paused = paused
        self.cancelled = False

    def pause(self):
        with self.condition:
            self.paused = True

    def resume(self):
        with self.condition:
            self.paused = False
            self.condition.notify_all()

    def cancel(self):
        with self.condition:
            self.cancelled = True
            self.condition.notify_all()

    def checkpoint(self):
        with self.condition:
            while self.paused and not self.cancelled:
                self.condition.wait()
            if self.cancelled:
                raise SearchCancelled('Search stopped. Completed results were kept.')


_local = threading.local()


def current():
    return getattr(_local, 'control', None)


@contextmanager
def bind(control):
    previous = current()
    _local.control = control
    try:
        yield
    finally:
        _local.control = previous


def checkpoint():
    if current() is not None:
        current().checkpoint()


def sleep(seconds):
    control = current()
    if control is None:
        time.sleep(seconds)
        return
    deadline = time.monotonic() + max(0, seconds)
    while True:
        control.checkpoint()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        with control.condition:
            control.condition.wait(min(.1, remaining))


def run_process(command, data, timeout, creationflags=0):
    """Cancel only the Tesseract child started for this operation."""
    checkpoint()
    if current() is None:
        return subprocess.run(command, input=data, capture_output=True, timeout=timeout, creationflags=creationflags)
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=creationflags)
    deadline = time.monotonic() + timeout
    first = True
    try:
        while True:
            checkpoint()
            remaining = deadline - time.monotonic()
            if remaining <= 0 and process.poll() is None:
                raise subprocess.TimeoutExpired(command, timeout)
            try:
                output, errors = process.communicate(input=data if first else None, timeout=max(.001, min(.1, remaining)))
                checkpoint()
                return subprocess.CompletedProcess(command, process.returncode, output, errors)
            except subprocess.TimeoutExpired:
                first = False
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate()
