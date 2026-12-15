"""Offline regression checks. Run with python3 -m unittest discover -s tests -v."""

import base64
import collections
import curses
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import casio_ai as app


def event(kind, **kwargs):
    return NS(type=kind, **kwargs)


class ChatTests(unittest.TestCase):
    def setUp(self):
        app.chat = app.ChatState()
        app.chat_history = app.chat.history
        app.pending_capture = app.PendingCapture()
        app.header_lines.clear()
        app.STYLES = collections.defaultdict(int)
        app.throbber_frame = app.throbber_tick = 0
        self.calls = []
        self.failures = 0
        self.bad_stream = None
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.trace = Path(self.temp.name) / 'status.json'
        self.client = NS(responses=NS(create=self.create_response))
        patches = [
            patch.object(app, 'OpenAI', return_value=self.client),
            patch.object(app, 'OPENAI_API_KEY', 'offline-test-placeholder'),
            patch.object(app, 'viewfinder_process', None),
            patch.object(app, 'viewfinder_checked', False),
            patch.object(app, 'viewfinder_started', 0.0),
            patch.object(app, 'REQUEST_STATUS_LOG', str(self.trace)),
            patch.object(socket.socket, 'connect', side_effect=AssertionError('Network forbidden in tests')),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def create_response(self, **kwargs):
        self.calls.append(kwargs)
        if self.failures:
            self.failures -= 1
            raise ConnectionError('simulated connection failure')
        if self.bad_stream is not None:
            return self.bad_stream if hasattr(self.bad_stream, 'close') else iter(self.bad_stream)
        return iter([
            event('response.reasoning_summary_text.delta', delta='**Checking units** prose'),
            event('response.output_text.delta', delta='Context or answer'),
            event('response.completed', response=NS(id=f'resp_{len(self.calls)}', store=kwargs['store'],
                                                    usage=NS(input_tokens=10))),
        ])

    def pump(self):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            worker = app.chat.thread or app.pending_capture.thread
            if worker:
                worker.join(0.02)
            app.tick_request(70)
            if app.chat.status == 'idle' or app.chat.awaiting_choice:
                return
        self.fail('worker did not finish')

    def test_notes_photo_and_followup_share_history(self):
        app.send_class_context('MECH4310', 'Use velocity VX.', 70)
        self.pump()
        with patch.object(app, '_run_capture', side_effect=lambda cap: setattr(cap, 'photo', b'offline-image-payload')):
            self.assertTrue(app.start_capture(70))
            self.pump()
        self.assertTrue(app.send_message('Explain the previous answer.', 70))
        self.pump()
        self.assertEqual(len(self.calls), 3)
        self.assertNotIn('previous_response_id', self.calls[0])
        self.assertEqual(self.calls[1]['previous_response_id'], 'resp_1')
        self.assertEqual(self.calls[2]['previous_response_id'], 'resp_2')
        notes = self.calls[0]['input'][0]['content'][0]['text']
        self.assertIn('MECH4310', notes)
        self.assertIn('Use velocity VX.', notes)
        photo = self.calls[1]['input'][0]['content'][0]
        self.assertEqual(photo['type'], 'input_image')
        self.assertEqual(base64.b64decode(photo['image_url'].split(',')[1]), b'offline-image-payload')
        for call in self.calls:
            self.assertEqual(call['model'], 'gpt-6.2-sol')
            self.assertIs(call['store'], True)
            self.assertEqual(call['reasoning'], {'effort': 'high', 'summary': 'detailed'})
            self.assertEqual(call['instructions'], app.F1_PROMPT)
            self.assertTrue(call['stream'])
        self.assertEqual(app.chat.prev_response_id, 'resp_3')
        self.assertIs(json.loads(self.trace.read_text())['response_stored'], True)
        self.assertIsNotNone(app.chat.last_usage)
        self.assertFalse(any('Checking units' in text for line in app.chat_history for text, _ in line))

    def test_retry_dismiss_keeps_history_and_allows_next_question(self):
        app.send_message('First question', 70)
        self.pump()
        self.failures = 2
        app.send_message('Fails twice', 70)
        self.pump()
        self.assertEqual(len(self.calls), 3)
        self.assertTrue(app.chat.awaiting_choice)
        self.assertEqual(app.chat.prev_response_id, 'resp_1')
        self.assertTrue(app.handle_retry_choice(curses.KEY_F3, 70))
        self.assertFalse(app.chat.awaiting_choice)
        self.assertEqual(app.chat.prev_response_id, 'resp_1')
        self.assertTrue(app.send_message('New question', 70))
        self.pump()
        self.assertEqual(self.calls[-1]['previous_response_id'], 'resp_1')
        self.assertEqual(app.chat.status, 'idle')

    def test_manual_retry_uses_failed_turn(self):
        self.failures = 2
        app.send_message('Keep this question', 70)
        self.pump()
        self.assertTrue(app.handle_retry_choice(10, 70))
        self.pump()
        self.assertEqual(len(self.calls), 3)
        self.assertTrue(all(c['input'][0]['content'][0]['text'] == 'Keep this question' for c in self.calls))
        self.assertEqual(app.chat.status, 'idle')

    def test_incomplete_or_broken_stream_does_not_advance_history(self):
        for ending in (None, 'response.failed', 'response.incomplete', 'error'):
            with self.subTest(ending=ending):
                app.chat.prev_response_id = 'last_success'
                self.bad_stream = [event('response.output_text.delta', delta='Partial answer')]
                if ending:
                    self.bad_stream.append(event(ending))
                with self.assertRaises(RuntimeError):
                    app._openai_request(app.chat, False, None, 'Question')
                self.assertEqual(app.chat.prev_response_id, 'last_success')

    def test_thinking_is_one_line_replaces_header_and_reserves_dots(self):
        app.chat.step = 'WAITING'
        app.chat.wait_start = time.time()
        app.note_thought(app.chat, 'Checking the formula without a heading')
        self.assertTrue(app.chat.thought_label.startswith('Checking the formula'))
        app.chat.thought = app.chat.thought_label = ''
        app.note_thought(app.chat, '**Reading the dia')
        self.assertEqual(app.chat.thought_label, '')
        app.note_thought(app.chat, 'gram** more prose')
        self.assertEqual(app.chat.thought_label, 'Reading the diagram')
        app.note_thought(app.chat, '**Checking units** more prose')
        app.throbber_frame = 3
        block = app.render_live_block(app.chat, 30)
        self.assertEqual(len(block), 1)
        text, _ = block[0][0]
        self.assertIn('Checking units', text)
        self.assertTrue(text.endswith('...'))
        self.assertLessEqual(len(text), 29)
        self.assertNotIn('prose', text)

    def test_summary_formats_and_part_boundaries(self):
        for index, (text, expected) in enumerate([
            ('**Checking the diagram**\n\nProse', 'Checking the diagram'),
            ('## Applying the formula\n\nProse', 'Applying the formula'),
            ('Checking units before solving.', 'Checking units before solving.'),
        ]):
            with self.subTest(text=text):
                app.handle_summary_event(app.chat, event(
                    'response.reasoning_summary_text.delta', item_id='r1',
                    summary_index=index, delta=text))
                self.assertEqual(app.chat.thought_label, expected)
        app.handle_summary_event(app.chat, event(
            'response.reasoning_summary_text.done', item_id='r1', summary_index=2,
            text='Checking units before solving.'))
        self.assertEqual(app.chat.thought, 'Checking units before solving.')

    def test_summary_done_events_are_consumed_without_deltas(self):
        self.bad_stream = [
            event('response.reasoning_summary_text.done', text='Checking the equation'),
            event('response.reasoning_summary_part.done',
                  part=NS(text='## Verifying units')),
            event('response.output_text.delta', delta='Final answer'),
            event('response.completed', response=NS(id='resp_test', usage=None)),
        ]
        app.send_message('Question', 70)
        self.pump()
        self.assertEqual(app.chat.thought_label, 'Verifying units')
        self.assertEqual(app.chat.answer, 'Final answer')

    def test_answer_cannot_be_misclassified_as_thinking(self):
        self.bad_stream = [
            event('response.output_item.done', item=NS(type='message',
                  summary=[NS(text='**Not reasoning**')])),
            event('response.output_text.delta', delta='**FINAL ANSWER** 42'),
            event('response.completed', response=NS(id='resp_answer', usage=None)),
        ]
        app.send_message('Question', 70)
        self.pump()
        self.assertEqual(app.chat.thought, '')
        self.assertEqual(app.chat.thought_label, '')
        self.assertEqual(app.chat.answer, '**FINAL ANSWER** 42')
        record = json.loads(self.trace.read_text())
        self.assertFalse(record['summary_received'])
        self.assertNotIn('FINAL ANSWER', self.trace.read_text())
        self.assertNotIn('Question', self.trace.read_text())

    def test_reasoning_item_snapshot_is_separate_from_answer(self):
        self.bad_stream = [
            event('response.output_item.done', item=NS(type='reasoning', id='r1',
                  summary=[NS(text='Checking dimensions')])),
            event('response.output_text.delta', delta='Result: 12'),
            event('response.completed', response=NS(id='resp_snapshot', usage=None)),
        ]
        app.send_message('Question', 70)
        self.pump()
        self.assertEqual(app.chat.thought_label, 'Checking dimensions')
        self.assertEqual(app.chat.answer, 'Result: 12')

    def test_cancel_closes_stream_without_retry_or_history_advance(self):
        entered = threading.Event()
        closed = threading.Event()

        class BlockingStream:
            def __iter__(self):
                yield event('response.reasoning_summary_text.delta', delta='**Checking units**')
                entered.set()
                if not closed.wait(2):
                    raise AssertionError('Stop did not close stream')
                # Simulate late events already buffered when Stop was pressed.
                yield event('response.output_text.delta', delta='Late answer')
                yield event('response.completed', response=NS(id='must_not_chain', usage=None))

            def close(self):
                closed.set()

        self.bad_stream = BlockingStream()
        app.chat.prev_response_id = 'previous_good_turn'
        app.send_message('Stop this question', 70)
        self.assertTrue(entered.wait(1))
        self.assertTrue(app.cancel_request())
        self.pump()
        self.assertTrue(closed.is_set())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(app.chat.prev_response_id, 'previous_good_turn')
        self.assertEqual(app.chat.status, 'idle')
        self.assertIsNone(app.chat.answer)
        self.assertFalse(app.chat.awaiting_choice)
        self.assertFalse(any('Late answer' in t for line in app.chat_history for t, _ in line))
        self.bad_stream = None
        app.send_message('Next question', 70)
        self.pump()
        self.assertEqual(self.calls[-1]['previous_response_id'], 'previous_good_turn')

    def test_cancel_during_upload_closes_client_and_allows_fresh_client(self):
        entered = threading.Event()
        closed = threading.Event()

        def upload(**kwargs):
            self.calls.append(kwargs)
            entered.set()
            if not closed.wait(2):
                raise AssertionError('Stop did not close client')
            raise ConnectionError('upload closed')

        self.client.responses.create = upload
        self.client.close = closed.set
        app.chat.prev_response_id = 'old_context'
        app.send_message('Cancel during request setup', 70)
        self.assertTrue(entered.wait(1))
        self.assertTrue(app.cancel_request())
        self.pump()
        self.assertEqual(app.chat.status, 'idle')
        self.assertIsNone(app.chat.session)
        self.assertEqual(app.chat.prev_response_id, 'old_context')
        self.assertEqual(len(self.calls), 1)
        self.client.responses.create = self.create_response
        app.send_message('Try again', 70)
        self.pump()
        self.assertEqual(app.chat.status, 'idle')

    def test_cancel_during_camera_capture_never_uploads(self):
        entered = threading.Event()
        finish = threading.Event()

        def capture(cap):
            entered.set()
            finish.wait(2)
            cap.photo = b'not-sent'

        with patch.object(app, '_run_capture', side_effect=capture):
            app.start_capture(70)
            self.assertTrue(entered.wait(1))
            app.cancel_request()
            finish.set()
            self.pump()
        self.assertEqual(self.calls, [])
        self.assertEqual(app.chat.status, 'idle')

    def test_f1_at_watchdog_deadline_closes_preview_once_and_sends_one_photo(self):
        stopping, resume = threading.Event(), threading.Event()
        frame = b'frame at F1'
        vf = Mock()
        vf.snapshot.return_value = frame
        app.viewfinder_process = vf
        app.chat.prev_response_id = 'notes_context'

        def close():
            stopping.set()
            resume.wait(3)

        vf.close.side_effect = close
        with patch.object(app, '_swaymsg'), patch.object(app.subprocess, 'run') as commands, \
                patch.object(app, 'encode_photo', return_value=b'jpeg') as encode:
            self.assertTrue(app.start_capture(70))
            try:
                self.assertTrue(stopping.wait(2))
                vf.snapshot.return_value = b'later frame'
                self.assertEqual(app.chat.step, 'CAPTURED')
                app.tick_request(70)
                self.assertFalse(app.start_capture(70))
                self.assertFalse(app.start_viewfinder())
            finally:
                resume.set()
            self.pump()
        vf.close.assert_called_once()
        commands.assert_not_called()
        encode.assert_called_once_with(frame)
        self.assertIsNone(app.viewfinder_process)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]['previous_response_id'], 'notes_context')
        self.assertTrue(app.chat.has_photo)

    def test_watchdog_still_closes_a_stalled_viewfinder_when_idle(self):
        vf = Mock()
        vf.latest = None
        app.viewfinder_process = vf
        with patch.object(app, '_swaymsg'), \
                patch.object(app.subprocess, 'run', return_value=NS(returncode=0, stdout='{}')):
            self.assertTrue(app.check_viewfinder_alive(70))
            self.assertFalse(app.check_viewfinder_alive(70))
        vf.close.assert_called_once()
        self.assertTrue(any('no frames' in t for line in app.chat_history for t, _ in line))

    def test_stale_preview_never_sends_old_frame(self):
        vf = app.Viewfinder.__new__(app.Viewfinder)
        app.viewfinder_process = vf
        with patch.object(app, '_swaymsg'), patch.object(vf, 'close') as close:
            for vf.latest in (None, (time.monotonic() - 1, b'old')):
                self.assertFalse(app.start_capture(70))
            close.assert_called_once()
        self.assertIsNone(app.viewfinder_process)
        self.assertFalse(app.chat_is_busy())
        self.assertFalse(self.calls)

    def test_preview_and_capture_keep_same_field_and_color(self):
        pixels = app.PHOTO_W * app.PHOTO_H
        frame = b''.join(bytes([level]) * (pixels//4) for level in [50, 100, 150, 200, 100, 145])
        preview = app.preview_pixels(frame)
        self.assertEqual(len(preview), len(frame)//app.VF_SCALE**2)
        self.assertEqual(preview[::len(preview)//6], bytes([50, 100, 150, 200, 100, 145]))
        with app.Image.open(io.BytesIO(app.encode_photo(frame))) as image:
            self.assertEqual(image.size, (2048, 1536))
            color = image.convert('YCbCr').getpixel((100, 500))
            for channel, expected in zip(color, (100, 100, 145)):
                self.assertAlmostEqual(channel, expected, delta=4)
        with self.assertRaises(ValueError):
            app.encode_photo(frame[:-1])

    def test_cold_camera_does_not_upload_truncated_frame(self):
        with patch.object(app.subprocess, 'run', return_value=NS(returncode=0, stdout=b'\xff\xd8partial')):
            app.start_capture(70)
            self.pump()
        self.assertFalse(self.calls)
        self.assertFalse(app.chat.has_photo)

    def test_warmup_reuses_client_without_making_requests(self):
        app.warm_client(app.chat)
        self.assertEqual(self.calls, [])
        app.send_message('Hello', 70)
        self.pump()
        app.OpenAI.assert_called_once()
        self.assertEqual(len(self.calls), 1)

    def test_best_effort_is_one_turn_and_keeps_latest_photo_in_context(self):
        self.assertFalse(app.retry_last_photo(70))
        self.assertFalse(self.calls)
        with patch.object(app, '_run_capture', side_effect=lambda cap: setattr(cap, 'photo', b'jpeg')):
            app.start_capture(70)
            self.pump()
            app.send_message('Explain the units', 70)
            self.pump()
            self.assertTrue(app.retry_last_photo(70))
            self.assertFalse(app.retry_last_photo(70))
            self.pump()
            self.assertEqual(self.calls[-1]['previous_response_id'], 'resp_2')
            self.assertEqual(self.calls[-1]['instructions'], app.BEST_EFFORT_PROMPT)
            self.assertEqual(self.calls[-1]['input'][0]['content'][0]['type'], 'input_text')
            app.start_capture(70)
            self.pump()
            self.assertEqual(self.calls[-1]['instructions'], app.F1_PROMPT)
            self.assertEqual(self.calls[-1]['previous_response_id'], 'resp_3')
        self.assertEqual(len(self.calls), 4)

    def test_best_effort_retry_and_stop_do_not_weaken_future_turns(self):
        app.chat.has_photo = True
        app.chat.prev_response_id = 'last_photo'
        self.failures = 2
        app.retry_last_photo(70)
        self.pump()
        self.assertTrue(app.chat.awaiting_choice)
        self.assertTrue(all(c['instructions'] == app.BEST_EFFORT_PROMPT for c in self.calls))
        self.assertTrue(app.handle_retry_choice(curses.KEY_F3, 70))
        app.send_message('Next', 70)
        self.pump()
        self.assertEqual(self.calls[-1]['previous_response_id'], 'last_photo')
        self.assertEqual(self.calls[-1]['instructions'], app.F1_PROMPT)

    def test_stop_wins_race_with_response_completion(self):
        app.chat.prev_response_id = 'previous_good_turn'
        app.chat.pending = (False, None, 'Question')

        def finish(ch, *args):
            ch.completed_response = NS(id='late_response', usage=None)
            ch.cancel_event.set()
            return 'Late answer'

        with patch.object(app, '_openai_request', side_effect=finish):
            app._run_request(app.chat)
        self.assertEqual(app.chat.status, 'cancelled')
        self.assertIsNone(app.chat.answer)
        self.assertEqual(app.chat.prev_response_id, 'previous_good_turn')

    def test_stop_shuts_down_socket_before_closing_stream(self):
        actions = []
        sock = NS(shutdown=lambda how: actions.append(('shutdown', how)))
        transport = NS(get_extra_info=lambda key: sock if key == 'socket' else None)
        app.chat.stream = NS(response=NS(extensions={'network_stream': transport}),
                             close=lambda: actions.append(('close', None)))
        app.chat.status = 'working'
        app.chat.thread = NS(is_alive=lambda: True)
        self.assertTrue(app.cancel_request())
        app.chat.cancel_thread.join(1)
        self.assertEqual(actions, [('shutdown', socket.SHUT_RDWR), ('close', None)])

    def test_camera_failure_does_not_send_api_request(self):
        app.chat.prev_response_id = 'notes_context'

        def capture(cap):
            cap.error = 'camera timeout'

        with patch.object(app, '_run_capture', side_effect=capture):
            app.start_capture(70)
            self.pump()
        self.assertEqual(self.calls, [])
        self.assertEqual(app.chat.status, 'idle')
        self.assertEqual(app.chat.prev_response_id, 'notes_context')
        self.assertTrue(any('Cam Fail:' in text for line in app.chat_history for text, _ in line))

    def test_busy_chat_rejects_another_capture_or_message(self):
        app.chat.status = 'working'
        self.assertFalse(app.start_capture(70))
        self.assertFalse(app.send_message('Another question', 70))
        self.assertFalse(app.send_class_context('MECH3381', 'Notes', 70))
        self.assertEqual(self.calls, [])

    def test_finished_worker_must_be_reaped_before_next_turn(self):
        app.chat.status = 'done'
        app.chat.thread = NS(is_alive=lambda: False)
        self.assertFalse(app.send_message('Too early', 70))
        self.assertFalse(app.start_capture(70))

    def test_toolbar_has_one_gpt_health_indicator_and_clock(self):
        def read_stat(path, *args, **kwargs):
            if path == '/sys/class/thermal/thermal_zone0/temp':
                return io.StringIO('40000')
            if path == '/proc/meminfo':
                return io.StringIO('MemTotal: 360000 kB\nMemFree: 100000 kB\nMemAvailable: 200000 kB\n')
            raise AssertionError(path)

        def wifi(command, **kwargs):
            return NS(stdout='CampusWiFi' if command[0] == 'iwgetid' else 'signal: -60 dBm')

        app.STYLES.update(normal=1, diag_ok=2, diag_warn=4, diag_crit=8)
        for status, expected in [('idle', 2), ('working', 4), ('error', 8)]:
            with self.subTest(status=status), patch('builtins.open', side_effect=read_stat), \
                    patch.object(app.subprocess, 'run', side_effect=wifi):
                app.chat.status = status
                segments = app.get_diagnostics_styled()
                text = ''.join(t for t, _ in segments)
                self.assertEqual(text.count('GPT'), 1)
                self.assertNotIn('GEMINI', text)
                self.assertIn('CampusWiFi -60', text)
                self.assertRegex(text, r'\d{2}:\d{2}$')
                style = next(s for t, s in segments if t == 'GPT')
                self.assertEqual(style, expected | curses.A_BOLD)


if __name__ == '__main__':
    unittest.main()
