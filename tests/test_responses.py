"""Exercise HTTP serialization and streamed events without contacting a provider."""

import base64
import http.client
import io
import json
from pathlib import Path
import socket
import ssl
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import casio_ai as app
import responses_client as api


def http_reply(body, status=200, content_type='text/event-stream; charset=utf-8'):
    # Split the SSE payload across HTTP chunks, including inside UTF-8.
    chunks = [body[n:n+7] for n in range(0, len(body), 7)]
    data = b''.join(b'%x\r\n' % len(part) + part + b'\r\n' for part in chunks)
    raw = (f'HTTP/1.1 {status} test\r\nContent-Type: {content_type}\r\n'
           'Transfer-Encoding: chunked\r\n\r\n').encode() + data + b'0\r\n\r\n'
    response = http.client.HTTPResponse(Mock(makefile=Mock(return_value=io.BufferedReader(io.BytesIO(raw)))))
    response.begin()
    return response


class ResponsesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.status = Path(self.temp.name) / 'counts'
        for p in (patch.object(app, 'OPENAI_API_KEY', 'test-key'),
                  patch.object(app, 'REQUEST_STATUS_LOG', str(self.status)),
                  patch.object(socket.socket, 'connect', side_effect=AssertionError('offline'))):
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(api.http.client, 'HTTPSConnection')
        self.connect = p.start()
        self.addCleanup(p.stop)
        self.conn = self.connect.return_value
        self.ch = app.ChatState()

    def test_sse_turn_with_photo_summary_and_followup(self):
        stream = (
            ': heartbeat\r\n\r\nevent: response.created\r\ndata: {"type":"response.created"}\r\n\r\n'
            'data: {"type":"response.reasoning_summary_text.delta",\n'
            'data: "delta":"**Check units** more"}\n\n'
            'data: {"type":"response.output_text.delta","delta":"**Answer** 20°"}\n\n'
            'data: {"type":"response.completed","response":{"store":true,"id":"resp_ok",'
            '"usage":{"output_tokens_details":{"reasoning_tokens":21}}}}\n\n'
            'data: [DONE]\n\n').encode()
        self.conn.getresponse.side_effect = [http_reply(stream), http_reply(stream)]
        self.ch.pending = (True, b'jpeg-bytes', '')
        app._run_request(self.ch)
        self.assertEqual(self.ch.answer, '**Answer** 20°')
        self.assertEqual(self.ch.thought_label, 'Check units')
        self.assertTrue(self.ch.has_photo)
        self.assertEqual(self.ch.prev_response_id, 'resp_ok')
        self.assertEqual(json.loads(self.status.read_text())['reasoning_tokens'], 21)
        self.assertNotIn('Answer', self.status.read_text())
        self.assertEqual(self.connect.call_args.args, ('api.openai.com',))
        ctx = self.connect.call_args.kwargs['context']
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        args, kwargs = self.conn.request.call_args
        self.assertEqual(args, ('POST', '/v1/responses'))
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer test-key')
        request = json.loads(kwargs['body'])
        self.assertEqual(request['instructions'], app.F1_PROMPT)
        self.assertTrue(request['store'] and request['stream'])
        self.assertNotIn('previous_response_id', request)
        url = request['input'][0]['content'][0]['image_url']
        self.assertEqual(base64.b64decode(url.split(',')[1]), b'jpeg-bytes')
        self.ch.pending = (False, None, 'Try again')
        self.ch.best_effort = True
        app._run_request(self.ch)
        request = json.loads(self.conn.request.call_args.kwargs['body'])
        self.assertEqual(request['previous_response_id'], 'resp_ok')
        self.assertEqual(request['instructions'], app.BEST_EFFORT_PROMPT)
        self.assertEqual(self.conn.close.call_count, 2)

    def test_error_and_truncated_stream_do_not_commit_history(self):
        self.ch.prev_response_id = 'old'
        self.ch.pending = (False, None, 'Question')
        for reply in (http_reply(b'test-key', 401), http_reply(b'portal', 200, 'text/html'),
                      http_reply(b'data: not-json\n\n'), http_reply(b'data: [DONE]\n\n'),
                      http_reply(b'data: {"type":"response.output_text.delta","delta":"partial"}\n\n'),
                      http_reply(b'data: {"type":"response.failed"}\n\n')):
            self.conn.getresponse.return_value = reply
            app._run_request(self.ch)
            self.assertEqual(self.ch.status, 'error')
            self.assertEqual(self.ch.prev_response_id, 'old')
            self.assertNotIn('test-key', self.ch.error)
            self.assertTrue(reply.isclosed())

    def test_interrupt_upload_and_late_reuse(self):
        client = app.create_client()
        self.conn.getresponse.side_effect = ConnectionError('stopped')
        self.conn.request.side_effect = lambda *a, **k: client.close()
        with self.assertRaises(ConnectionError):
            client.stream(model='offline')
        self.conn.sock.shutdown.assert_called_once_with(socket.SHUT_RDWR)
        self.conn.close.assert_called_once()
        with self.assertRaises(InterruptedError):
            client.stream(model='offline')
        self.assertEqual(self.connect.call_count, 1)

    def test_interrupt_reading(self):
        client = app.create_client()
        self.conn.getresponse.return_value = http_reply(b'')
        stream = client.stream(model='offline')
        client.close()
        self.conn.sock.shutdown.assert_called_once_with(socket.SHUT_RDWR)
        stream.close()
        self.conn.close.assert_called_once()
