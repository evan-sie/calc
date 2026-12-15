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
        app.chat.originals = app.photo_history.Originals(self.temp.name)
        self.addCleanup(app.chat.originals.close)
        self.trace = Path(self.temp.name) / 'status.json'
        self.client = NS(stream=self.create_response, close=Mock())
        patches = [
            patch.object(app, 'create_client', return_value=self.client),
            patch.object(app, 'OPENAI_API_KEY', 'offline-test-placeholder'),
            patch.object(app, 'viewfinder_process', None),
            patch.object(app, 'visible_photos', ()),
            patch.object(app, 'scroll_offset', 0),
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

    def pump(self, width=70):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            worker = app.chat.thread or app.pending_capture.thread
            if worker:
                worker.join(0.02)
            app.tick_request(width)
            if app.chat.status == 'idle' or app.chat.awaiting_choice:
                return
        self.fail('worker did not finish')

    def test_display_rules_for_both_modes_and_screenshot(self):
        for prompt in (app.F1_PROMPT, app.BEST_EFFORT_PROMPT):
            self.assertIn(app.DISPLAY_RULES, prompt)
            self.assertNotIn('**', prompt)
        raw = """### Gear loads
Let ~r_A~ and ~r_B~ be the pitch radii and **bending moment components due to the y and z forces** follow.
~~~text
sigma_a = 32 K_f M / (pi d^3)                 MPa
S_e' = 0.5 S_ut
~~~
| Section | From y forces | From z forces |
|---|---:|---:|
| Gear A center | ~0.932 + 0.551 rho~ | ~-2.560 + 1.181 rho~ |
| Gear B center | ~0.430 + 1.033 rho~ | ~-1.181 + 2.215 rho~ |
M = sqrt(M_y^2 + M_z^2) kN*m""".replace('~', chr(96))
        self.bad_stream = [
            event('response.output_text.delta', delta=raw),
            event('response.completed', response=NS(id='resp_answer', usage=None))]
        app.send_message('Question', 66)
        self.pump(66)
        self.assertEqual(app.chat.answer, raw)
        rows = [''.join(t for t, _ in line) for line in app.chat_history]
        self.assertTrue(all(len(row) <= 64 for row in rows))
        text = '\n'.join(rows)
        for marker in (chr(96), '###', '**', '|', '   ', '~~~'):
            self.assertNotIn(marker, text)
        self.assertIn("S_e' = 0.5 S_ut", rows)
        self.assertIn("sigma_a = 32 K_f M / (pi d^3) MPa", rows)
        self.assertIn("Section: Gear A center\nFrom y forces: 0.932 + 0.551 rho\nFrom z forces: -2.560 + 1.181 rho", text)
        self.assertIn("Section: Gear B center\nFrom y forces: 0.430 + 1.033 rho\nFrom z forces: -1.181 + 2.215 rho", text)
        self.assertIn('M = sqrt(M_y^2 + M_z^2) kN*m', rows)

    def test_table_variants_preserve_math(self):
        math = "It's |M_y| + |M_z|, kN*m, a*b*c, x**2 + y**2, S_e'"
        self.assertEqual(list(app.answer_lines(math)), [math])
        self.assertEqual(list(app.answer_lines("σ_m ≤ 10 × ρ − S_e′")), ["sigma_m <= 10 * rho - S_e'"])
        for table in ('Part | M\n--- | ---\nA | -1', '| Part | M |\n| A | -1 |'):
            self.assertEqual(list(app.answer_lines(table)), ['Part: A', 'M: -1'])
        table = '| Part | M |\n|---|---|\n| A | |F| |\n|x| = 5'
        self.assertEqual(list(app.answer_lines(table)), ['Part: A', 'M: |F|', '|x| = 5'])
        app.STYLES.update(bold=1, bold_number=2)
        app.add_answer_to_history('[FINAL ANSWER]\nF = 49 N', 66)
        self.assertIn(('49', 2), app.chat_history[-1])

    def jpeg(self, color='red'):
        out = io.BytesIO()
        app.Image.new('RGB', (512, 384), color).save(out, 'JPEG')
        return out.getvalue()

    def test_chat_sides_and_right_edge_for_scrolled_thumbnail(self):
        scr = Mock()
        scr.getmaxyx.return_value = (17, 66)
        message = 'Find the force in the gear and show the method with units.'
        app.send_message(message, 66)
        self.pump(66)
        self.assertEqual(self.calls[0]['input'][0]['content'][0]['text'], message)
        app.chat.status_index = len(app.chat_history)
        with patch.object(app.photo_history, 'cell_size', return_value=(6, 13)), \
                patch.object(app.photo_history, '_emit') as emit:
            app.add_photo_to_history(self.jpeg())
            app.draw_screen(scr, 'typing')
            rows = [a.args for a in scr.addstr.call_args_list]
            self.assertTrue(rows[0][2].startswith('You: '))
            for row in (rows[0], rows[1], rows[-2]):
                self.assertEqual(row[1] + len(row[2]), 66)
            self.assertTrue(rows[-2][2].startswith('Photo 1'))
            self.assertEqual(rows[2][1:3], (0, 'GPT: Context or answer'))
            self.assertEqual(rows[-1][1:3], (0, '> typing'))
            self.assertEqual(emit.call_args.args[2], 43)
            photo = app.chat.photos[0]
            photo.draw((6, 13), 66, 1, skip=3, visible=5)
            self.assertEqual(emit.call_args.args[2], 43)
            self.assertEqual(photo.fitted((6, 13), 66, 8).size, (136, 102))

    def test_palette_retains_fine_text_and_gradients(self):
        image = app.Image.new('RGB', (396, 192), 'white')
        image.putpixel((0, 0), (0, 0, 0))
        indexed = app.photo_history.display_palette(image)
        self.assertEqual(indexed.convert('RGB').getpixel((0, 0)), (0, 0, 0))
        ramp = app.Image.linear_gradient('L').resize((136, 102)).convert('RGB')
        indexed = app.photo_history.display_palette(ramp)
        self.assertGreater(len(indexed.getcolors()), 24)
        self.assertLessEqual(len(indexed.getcolors()), 128)

    def test_draft_marker_stays_left_even_when_wrapped_or_showing_hint(self):
        scr = Mock()
        scr.getmaxyx.return_value = (17, 66)
        for draft in ('', 'A', 'x' * 100):
            with patch.object(app, 'sym_active', True):
                app.draw_screen(scr, draft)
            self.assertEqual(scr.addstr.call_args.args[:3], (16, 0, '> ' + draft[-63:]))

    def test_exe_zoom_cycle_pans_and_releases_original(self):
        buf = io.BytesIO()
        app.Image.new('RGB', (2048, 1536), 'white').save(buf, 'JPEG')
        app.chat.status_index = 0
        app.add_photo_to_history(buf.getvalue())
        scr = Mock()
        scr.getmaxyx.return_value = (17, 66)
        scr.getch.side_effect = [10, curses.KEY_RIGHT, 10, curses.KEY_ENTER, 10,
                                10, curses.KEY_F2, curses.KEY_F2]
        seen = []
        def record(z, box):
            seen.append((z.level, box, z.image))
        with patch.object(app.photo_history, 'cell_size', return_value=(6, 13)), \
                patch.object(app.photo_history.Zoom, 'draw', record), \
                patch.object(app.chat.photos[0], 'draw') as fit:
            app.show_photos(scr)
        self.assertEqual(fit.call_count, 3)
        self.assertEqual([s[0] for s in seen], [2, 2, 4, 8, 2])
        self.assertEqual([b[2]-b[0] for _, b, _ in seen], [1584, 1584, 792, 396, 1584])
        self.assertEqual([b[3]-b[1] for _, b, _ in seen], [768, 768, 384, 192, 768])
        self.assertEqual(seen[0][1], seen[-1][1])
        self.assertEqual(len({id(image) for _, _, image in seen}), 2)
        for _, _, image in seen:
            with self.assertRaises(ValueError):
                image.getpixel((0, 0))

    def test_zoom_reads_only_selected_original_on_demand(self):
        store = app.chat.originals
        app.chat.status_index = 0
        jpeg = self.jpeg('red')
        app.add_photo_to_history(jpeg)
        app.add_photo_to_history(self.jpeg('blue'))
        self.assertTrue(store.file.seekable())
        store.file.seek(0)
        self.assertEqual(store.file.read(len(jpeg)), jpeg)
        scr = Mock()
        scr.getmaxyx.return_value = (17, 66)
        scr.getch.side_effect = [curses.KEY_LEFT, 10, curses.KEY_RIGHT,
                                curses.KEY_F2, curses.KEY_F2]
        with patch.object(app.photo_history, 'cell_size', return_value=(6, 13)), \
                patch.object(store, 'open_zoom', wraps=store.open_zoom) as opened, \
                patch.object(app.photo_history, '_emit') as emit:
            app.show_photos(scr)
            opened.assert_called_once_with(app.chat.photos[0].location)
            self.assertEqual(emit.call_count, 5)
            self.assertIn(b'"1;1;396;192', emit.call_args_list[2].args[0])
            self.assertIn(b'"1;1;256;192', emit.call_args_list[-1].args[0])
        self.assertFalse(self.calls)
        zoom = store.open_zoom(app.chat.photos[0].location)
        self.assertEqual(zoom.image.size, (512, 384))
        self.assertGreater(zoom.image.getpixel((256, 192))[0], 245)
        self.assertEqual(zoom.bounds((6, 13), 66, 15), (58, 96, 454, 288))
        self.assertEqual(zoom.bounds((6, 13), 66, 15, -1, -1), (0, 0, 396, 192))
        for _ in range(3):
            box = zoom.bounds((6, 13), 66, 15, 1, 1)
        self.assertEqual(box, (116, 192, 512, 384))
        zoom.close()
        with self.assertRaises(ValueError):
            zoom.image.getpixel((0, 0))
        store.close()
        self.assertIsNone(store.open_zoom(app.chat.photos[0].location))

    def test_no_disk_space_keeps_chat_and_preview_working(self):
        app.chat.status_index = 0
        with patch.object(app.photo_history.tempfile, 'TemporaryFile', side_effect=OSError):
            app.add_photo_to_history(self.jpeg())
        self.assertEqual(len(app.chat.photos), 1)
        self.assertIsNone(app.chat.photos[0].location)
        self.assertFalse(app.zoom_photo(Mock(), app.chat.photos[0], (6, 13)))
        self.assertEqual(app.chat.photos[0].image.size, (256, 192))

    def test_new_photo_precedes_live_status_and_survives_retry(self):
        jpeg = self.jpeg()
        self.failures = 2
        with patch.object(app.photo_history, 'cell_size', return_value=(6, 13)), \
                patch.object(app, '_run_capture', side_effect=lambda c: setattr(c, 'photo', jpeg)):
            app.start_capture(66)
            app.pending_capture.thread.join(1)
            app.tick_capture(66)
            self.assertEqual(len(app.chat.photos), 1)
            self.assertEqual(app.chat.status_index, 1 + app.photo_history.THUMB_ROWS)
            self.assertTrue(app.chat_history[0][0][0].startswith('Photo 1'))
            self.pump()
            self.assertTrue(app.chat.awaiting_choice)
            self.assertEqual(len(app.chat.photos), 1)
            self.assertTrue(app.handle_retry_choice(10, 66))
            self.pump()
            self.assertIsNone(app.chat.pending)
            self.assertEqual(len(app.chat.photos), 1)
            app.retry_last_photo(66)
            self.pump()
            self.assertEqual(len(app.chat.photos), 1)
            app.start_capture(66)
            self.pump()
            self.assertEqual(len(app.chat.photos), 2)
            self.assertTrue(app.chat.photos[1].first_row > app.chat.photos[0].first_row)
            self.assertEqual(app.chat.photos[0].image.size, (256, 192))
            self.assertEqual(base64.b64decode(self.calls[0]['input'][0]['content'][0]['image_url'].split(',')[1]), jpeg)

    def test_cancel_after_capture_keeps_thumbnail_but_not_in_model_history(self):
        jpeg = self.jpeg()
        def stop(ch, *args):
            ch.cancel_event.set()
            raise app.RequestCancelled()
        with patch.object(app, '_openai_request', side_effect=stop), \
                patch.object(app, '_run_capture', side_effect=lambda c: setattr(c, 'photo', jpeg)):
            app.start_capture(66)
            self.pump()
        self.assertEqual(len(app.chat.photos), 1)
        self.assertFalse(app.chat.has_photo)
        self.assertIsNone(app.chat.pending)
        self.assertFalse(app.retry_last_photo(66))

    def test_sixel_clips_in_pixels_and_avoids_repeat_redraws(self):
        self.assertIsNone(app.photo_history.preview(b'broken'))
        image = app.photo_history.preview(self.jpeg())
        photo = app.photo_history.Photo(1, image)
        data = photo.render((6, 13), 66, 8, 0, 8)
        self.assertIn(b'"1;1;136;102', data)
        self.assertTrue(data.endswith(b'\x1b\\'))
        self.assertIn(b'"1;1;136;48', photo.render((6, 13), 66, 8, 4, 4))
        self.assertIn(b'"1;1;256;192', photo.render((6, 13), 66, 15, 0, 15))
        app.chat.photos = [photo]
        app.header_lines.append([('Header', 0)])
        app.chat.history.extend([[] for _ in range(40)])
        scr = Mock()
        scr.getmaxyx.return_value = (17, 66)
        with patch.object(app.photo_history, 'cell_size', return_value=(6, 13)), \
                patch.object(photo, 'draw') as draw:
            app.draw_screen(scr, '')
            app.draw_screen(scr, 'typing')
            draw.assert_called_once_with((6, 13), 66, 2, skip=0, visible=8)
            app.scroll_offset = 5
            app.draw_screen(scr, '')
            draw.assert_called_with((6, 13), 66, 1, skip=4, visible=4)
            app.scroll_offset = 10
            app.draw_screen(scr, '')
            self.assertEqual(draw.call_count, 2)
            self.assertEqual(scr.clear.call_count, 3)

    def test_photo_browser_uses_local_history_and_keeps_place(self):
        photos = [Mock(first_row=1), Mock(first_row=30)]
        app.chat.photos = photos
        app.chat.history.extend([[] for _ in range(46)])
        scr = Mock()
        scr.getmaxyx.return_value = (17, 66)
        scr.getch.side_effect = [curses.KEY_RIGHT, curses.KEY_LEFT, curses.KEY_F2]
        with patch.object(app.photo_history, 'cell_size', return_value=(6, 13)):
            app.show_photos(scr)
        self.assertEqual([p.draw.call_count for p in photos], [2, 1])
        self.assertEqual(app.scroll_offset, 0)
        self.assertEqual(self.calls, [])

    def test_empty_browser_and_restart_hint_leave_history_alone(self):
        app.chat_history.append([('Previous answer', 0)])
        scr = Mock()
        scr.getmaxyx.return_value = (17, 66)
        scr.getch.side_effect = [curses.KEY_LEFT, curses.KEY_RIGHT, curses.KEY_F2]
        app.show_photos(scr)
        self.assertIn('No photos yet', scr.addnstr.call_args.args[2])
        with patch.object(app, 'restart_confirm_active', True):
            app.draw_screen(scr, 'x' * 75)
        self.assertTrue(any('F6 again' in a.args[2] for a in scr.addstr.call_args_list))
        self.assertEqual(app.chat_history, [[('Previous answer', 0)]])

    def test_camera_profile_and_no_cropped_preview(self):
        with patch.object(app.subprocess, 'Popen') as popen, patch.object(app.threading, 'Thread'):
            app.Viewfinder()
        video, display = [call.args[0] for call in popen.call_args_list]
        for flag in ('--keepaspect=yes', '--video-zoom=0', '--panscan=0',
                     '--demuxer-rawvideo-w=256', '--demuxer-rawvideo-h=192'):
            self.assertIn(flag, display)
        with patch.object(app.subprocess, 'run', return_value=NS(returncode=0, stdout=self.jpeg())) as run:
            app._run_capture(app.PendingCapture())
        still = run.call_args.args[0]
        for cmd in (still, video):
            for key, value in [('--exposure', 'sport'), ('--contrast', '1.1'),
                               ('--width', '2048'), ('--height', '1536')]:
                self.assertEqual(cmd[cmd.index(key)+1], value)
        self.assertIn('--immediate', still)
        self.assertIn('cdn_off', still)

    def test_help_and_symbol_hints_fit_screen(self):
        with patch.object(app, 'get_wlan_ip', return_value='192.168.1.131'):
            for page in (app.get_keyboard_splash_lines(), app.get_startup_splash_lines()):
                self.assertLessEqual(len(page), 13)
                self.assertTrue(all(len(line) <= 65 for line in page))
        with patch.object(app, 'sym_active', True):
            self.assertEqual(app.process_key_input(' '), '=')
            self.assertFalse(app.sym_active)
            self.assertEqual(app.process_key_input(' '), ' ')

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
        self.client.close = closed.set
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

        self.client.stream = upload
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
        self.client.stream = self.create_response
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
        app.create_client.assert_called_once()
        self.assertEqual(len(self.calls), 1)

    def test_cancel_during_sdk_startup_never_starts_upload(self):
        def start():
            self.assertEqual(app.format_request_status(app.chat), '[*] Preparing GPT')
            app.chat.cancel_event.set()
            return self.client
        app.create_client.side_effect = start
        with self.assertRaises(app.RequestCancelled):
            app._openai_request(app.chat, True, self.jpeg(), '')
        self.assertFalse(self.calls)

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

    def test_stop_interrupts_active_transport_and_invalidates_session(self):
        app.chat.session = self.client
        app.chat.status = 'working'
        app.chat.thread = NS(is_alive=lambda: True)
        self.assertTrue(app.cancel_request())
        app.chat.cancel_thread.join(1)
        self.client.close.assert_called_once()
        self.assertTrue(app.chat.session_needs_reset)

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
