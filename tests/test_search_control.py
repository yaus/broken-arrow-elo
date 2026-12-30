import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import broken_arrow_elo as core
import search_control as control
from windows_app import query_players


class SearchControlTests(unittest.TestCase):
    def test_pause_holds_work_and_resume_releases_it(self):
        operation = control.SearchControl(paused=True)
        started, finished = threading.Event(), threading.Event()
        def work():
            with control.bind(operation):
                started.set(); control.checkpoint(); finished.set()
        thread = threading.Thread(target=work)
        thread.start()
        self.assertTrue(started.wait(1))
        self.assertFalse(finished.wait(.1))
        operation.resume()
        self.assertTrue(finished.wait(1)); thread.join(1)

    def test_stop_interrupts_a_paused_operation_and_cooldown(self):
        for paused in (False, True):
            operation = control.SearchControl(paused=paused)
            started, finished = threading.Event(), threading.Event()
            errors = []
            def work():
                with control.bind(operation):
                    started.set()
                    try: control.sleep(60)
                    except Exception as exc: errors.append(exc)
                    finally: finished.set()
            thread = threading.Thread(target=work); thread.start()
            self.assertTrue(started.wait(1)); operation.cancel()
            self.assertTrue(finished.wait(1)); thread.join(1)
            self.assertIsInstance(errors[0], control.SearchCancelled)

    def test_parallel_lookup_keeps_completed_rows_and_propagates_stop(self):
        operation = control.SearchControl()
        completed, finished = threading.Event(), threading.Event()
        partial, errors = [], []
        class Lookup:
            def lookup(self, name, *_args):
                if name == 'First': return [core.Result(name, elo=2000, status='current_elo')]
                while True:
                    control.checkpoint()
                    threading.Event().wait(.01)
        def work():
            with control.bind(operation), patch.object(core, 'Lookup', Lookup):
                try:
                    query_players(['First', 'Second', 'Third'], {}, '', lambda _: None,
                        on_results=lambda rows, *_: (partial.extend(rows), completed.set()))
                except Exception as exc: errors.append(exc)
                finally: finished.set()
        thread = threading.Thread(target=work); thread.start()
        try:
            self.assertTrue(completed.wait(2)); operation.cancel()
            self.assertTrue(finished.wait(2)); thread.join(1)
            self.assertIsInstance(errors[0], control.SearchCancelled)
            self.assertEqual([r.queried_name for r in partial], ['First'])
        finally:
            operation.cancel(); thread.join(2)

    def test_stop_terminates_only_the_ocr_child(self):
        operation = control.SearchControl()
        started, finished = threading.Event(), threading.Event()
        children, errors = [], []
        original = subprocess.Popen
        def launch(*args, **kwargs):
            process = original(*args, **kwargs); children.append(process); started.set(); return process
        def work():
            with control.bind(operation), patch.object(control.subprocess, 'Popen', side_effect=launch):
                try:
                    control.run_process([sys.executable, '-c', 'import time; time.sleep(60)'], b'', 90,
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                except Exception as exc: errors.append(exc)
                finally: finished.set()
        thread = threading.Thread(target=work); thread.start()
        try:
            self.assertTrue(started.wait(2)); operation.cancel()
            self.assertTrue(finished.wait(2)); thread.join(1)
            self.assertIsInstance(errors[0], control.SearchCancelled)
            self.assertIsNotNone(children[0].poll())
        finally:
            operation.cancel(); thread.join(2)
            for child in children:
                if child.poll() is None: child.kill(); child.wait()

    def test_stdio_worker_accepts_controls_while_a_request_is_paused(self):
        with tempfile.TemporaryDirectory() as folder:
            process = subprocess.Popen([sys.executable, str(Path(__file__).resolve().parents[1] / 'src/engine/engine_bridge.py')],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding='utf-8', env={**os.environ, 'LOCALAPPDATA': folder},
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            replies = queue.Queue()
            def read():
                for line in process.stdout: replies.put(json.loads(line))
            reader = threading.Thread(target=read, daemon=True); reader.start()
            def send(value):
                process.stdin.write(json.dumps(value) + '\n'); process.stdin.flush()
            try:
                send({'control': 'pause'}); send({'id': 1, 'op': 'hello'})
                with self.assertRaises(queue.Empty): replies.get(timeout=.15)
                send({'control': 'resume'})
                self.assertEqual(replies.get(timeout=5)['type'], 'result')
                send({'control': 'pause'}); send({'id': 2, 'op': 'hello'})
                with self.assertRaises(queue.Empty): replies.get(timeout=.15)
                send({'control': 'stop'})
                self.assertEqual(replies.get(timeout=5)['type'], 'cancelled')
                send({'id': 3, 'op': 'hello'})
                response = replies.get(timeout=5)
                self.assertEqual((response['id'], response['type']), (3, 'result'))
                process.stdin.close(); process.wait(timeout=5)
            finally:
                if process.poll() is None: process.kill(); process.wait()
                process.stdout.close(); reader.join(1)
