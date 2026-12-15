"""Single-flight HTTPS transport for streaming OpenAI Responses on the Pi."""

import http.client
import json
import socket
import ssl
import threading
from types import SimpleNamespace


def _object(fields):
    return SimpleNamespace(**fields)


def read_events(response):
    """Parse SSE data fields only. Bound incomplete events on a broken stream."""
    parts = []
    size = 0
    limit = 4 * 1024 * 1024
    while True:
        line = response.readline(limit + 1)
        if not line:
            return
        size += len(line)
        if size > limit:
            raise ValueError("Response event too large")
        line = line.rstrip(b'\r\n')
        if line:
            if line.startswith(b'data:'):
                parts.append(line[5:].removeprefix(b' '))
            continue
        size = 0
        if not parts:
            continue
        payload = b'\n'.join(parts)
        parts.clear()
        if payload == b'[DONE]':
            return
        event = json.loads(payload, object_hook=_object)
        if not isinstance(getattr(event, 'type', None), str):
            raise ValueError("Invalid response event")
        yield event
        if event.type in ('response.completed', 'response.incomplete', 'response.failed', 'error'):
            return


class ResponsesClient:
    """Reuse certificate setup, but avoid stale sockets after a hotspot switch."""
    def __init__(self, api_key, timeout):
        self._key = api_key
        self._timeout = timeout
        self._context = ssl.create_default_context()
        self._closed = threading.Event()
        self._socket = None

    def close(self):
        # The request worker owns the file object. Shutdown wakes a blocking
        # upload, getresponse or readline without racing a buffered file close.
        self._closed.set()
        sock = self._socket
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def stream(self, **request):
        """Connect and send now so the UI can distinguish upload from waiting."""
        body = json.dumps(request, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        if self._closed.is_set():
            raise InterruptedError("Client closed")
        conn = http.client.HTTPSConnection('api.openai.com', context=self._context,
                                           timeout=min(10, self._timeout))
        try:
            conn.connect()
            self._socket = conn.sock
            if self._closed.is_set():
                raise InterruptedError("Client closed")
            conn.sock.settimeout(self._timeout)
            conn.request('POST', '/v1/responses', body=body, headers={
                'Authorization': 'Bearer ' + self._key,
                'Content-Type': 'application/json',
                'Accept': 'text/event-stream',
                'Connection': 'close',
            })
            response = conn.getresponse()
            if response.status != 200:
                # Provider error bodies may include user text or part of a key.
                response.close()
                raise RuntimeError(f"OpenAI HTTP {response.status}")
            if response.headers.get_content_type() != 'text/event-stream':
                response.close()
                raise RuntimeError("Expected an OpenAI event stream")
            return EventStream(self, conn, response)
        except Exception:
            self._socket = None
            conn.close()
            raise


class EventStream:
    def __init__(self, client, connection, response):
        self.client = client
        self.connection = connection
        self.response = response

    def __iter__(self):
        return read_events(self.response)

    def close(self):
        self.client._socket = None
        try:
            self.response.close()
        finally:
            self.connection.close()
