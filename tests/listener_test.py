"""Test class for the listener."""

import asyncio
import contextlib
import json
import os
import socket
import stat
import sys
from typing import Any, Awaitable, Callable

import pytest

from jeedomdaemon import listener as listener_module
from jeedomdaemon.listener import Listener

API_KEY = 'cnysltyql'

unix_only = pytest.mark.skipif(sys.platform == 'win32', reason='Unix sockets are not available on Windows')


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


async def connect_with_retry(connect: Callable[[], Awaitable[Any]]):
    """Wait for the listener to be ready"""
    for _ in range(100):
        try:
            return await connect()
        except (FileNotFoundError, ConnectionRefusedError):
            await asyncio.sleep(0.05)
    raise TimeoutError("The listener did not start")


async def exchange(connect: Callable[[], Awaitable[Any]], message: dict | bytes) -> dict:
    """Send one message, the way the php code does, and return the answer"""
    reader, writer = await connect_with_retry(connect)
    writer.write(message if isinstance(message, bytes) else json.dumps(message).encode())
    writer.write_eof()
    await writer.drain()
    raw = await reader.read()
    writer.close()
    await writer.wait_closed()
    return json.loads(raw)


@contextlib.asynccontextmanager
async def running(listener: Listener, connect: Callable[[], Awaitable[Any]]):
    task = listener.create_listen_task()
    try:
        (await connect_with_retry(connect))[1].close()  # wait for the listener to be ready
        yield
    finally:
        task.cancel()
        await task


class TestListener():

    @pytest.fixture(autouse=True)
    def received(self):
        self._received: list[dict] = []
        self._result: Any = None

    async def _on_message(self, message: dict) -> Any:
        self._received.append(message)
        if isinstance(self._result, Exception):
            raise self._result
        return self._result

    @pytest.fixture
    def socket_path(self, tmp_path_factory) -> str:
        return str(tmp_path_factory.mktemp('l') / 'daemon.sock')

    def _unix(self, socket_path: str):
        listener = Listener(self._on_message, API_KEY, socket_path=socket_path)
        return listener, lambda: asyncio.open_unix_connection(socket_path)

    @unix_only
    def test_unix_message_and_answer(self, socket_path):
        """Tests that a valid message is handled without its api key and that the answer is sent back"""
        async def scenario():
            self._result = {'value': 5}
            listener, connect = self._unix(socket_path)
            async with running(listener, connect):
                return await exchange(connect, {'apikey': API_KEY, 'action': 'ping'})

        assert asyncio.run(scenario()) == {'status': 'ok', 'result': {'value': 5}}
        assert self._received == [{'action': 'ping'}]

    @unix_only
    def test_answer_without_result(self, socket_path):
        """Tests the answer when the callback returns nothing"""
        async def scenario():
            listener, connect = self._unix(socket_path)
            async with running(listener, connect):
                return await exchange(connect, {'apikey': API_KEY, 'action': 'ping'})

        assert asyncio.run(scenario()) == {'status': 'ok'}

    @unix_only
    @pytest.mark.parametrize('message', [{'action': 'ping'}, {'apikey': 'wrong', 'action': 'ping'}, {'apikey': 5, 'action': 'ping'}])
    def test_invalid_api_key(self, socket_path, message):
        """Tests that a message without the right api key is rejected and never handled"""
        async def scenario():
            listener, connect = self._unix(socket_path)
            async with running(listener, connect):
                return await exchange(connect, message)

        assert asyncio.run(scenario()) == {'status': 'error', 'error': 'invalid apikey'}
        assert self._received == []

    @unix_only
    @pytest.mark.parametrize('message', [b'not json', b'', b'[1, 2]', b'"text"'])
    def test_bad_request(self, socket_path, message):
        """Tests that a message which is not a JSON object is rejected"""
        async def scenario():
            listener, connect = self._unix(socket_path)
            async with running(listener, connect):
                return await exchange(connect, message)

        assert asyncio.run(scenario()) == {'status': 'error', 'error': 'bad request'}
        assert self._received == []

    @unix_only
    def test_callback_error_does_not_stop_the_listener(self, socket_path):
        """Tests that a failing callback is reported and the next message is still handled"""
        async def scenario():
            listener, connect = self._unix(socket_path)
            async with running(listener, connect):
                self._result = RuntimeError('boom')
                first = await exchange(connect, {'apikey': API_KEY, 'action': 'first'})
                self._result = None
                second = await exchange(connect, {'apikey': API_KEY, 'action': 'second'})
                return first, second

        first, second = asyncio.run(scenario())
        assert first == {'status': 'error', 'error': 'internal error'}
        assert second == {'status': 'ok'}

    @unix_only
    def test_unix_socket_permissions_and_cleanup(self, socket_path):
        """Tests that the socket is only accessible by its owner and group, and removed at the end"""
        async def scenario():
            listener, connect = self._unix(socket_path)
            async with running(listener, connect):
                return stat.S_IMODE(os.stat(socket_path).st_mode)

        assert asyncio.run(scenario()) == 0o660
        assert not os.path.exists(socket_path)

    @unix_only
    def test_unix_socket_left_by_a_previous_run(self, socket_path):
        """Tests that the listener starts even if the socket file has not been removed by the previous daemon"""
        open(socket_path, 'w').close()

        async def scenario():
            listener, connect = self._unix(socket_path)
            async with running(listener, connect):
                return await exchange(connect, {'apikey': API_KEY, 'action': 'ping'})

        assert asyncio.run(scenario()) == {'status': 'ok'}

    @unix_only
    def test_umask_is_restored(self, socket_path):
        """Tests that the umask of the daemon is not changed by the creation of the socket"""
        async def scenario():
            listener, connect = self._unix(socket_path)
            async with running(listener, connect):
                pass

        before = os.umask(0o022)
        try:
            asyncio.run(scenario())
            assert os.umask(before) == 0o022
        finally:
            os.umask(before)

    def test_tcp_message_and_answer(self):
        """Tests that the TCP socket works the same way"""
        port = free_port()

        async def scenario():
            self._result = 'done'
            listener = Listener(self._on_message, API_KEY, host='127.0.0.1', port=port)

            def connect():
                return asyncio.open_connection('127.0.0.1', port)

            async with running(listener, connect):
                return await exchange(connect, {'apikey': API_KEY, 'action': 'ping'})

        assert asyncio.run(scenario()) == {'status': 'ok', 'result': 'done'}
        assert self._received == [{'action': 'ping'}]

    def test_message_too_big(self, monkeypatch):
        """Tests that a message bigger than the limit is rejected and never handled"""
        monkeypatch.setattr(listener_module, 'MAX_MESSAGE_SIZE', 50)
        port = free_port()

        async def scenario():
            listener = Listener(self._on_message, API_KEY, host='127.0.0.1', port=port)

            def connect():
                return asyncio.open_connection('127.0.0.1', port)

            async with running(listener, connect):
                return await exchange(connect, {'apikey': API_KEY, 'action': 'x' * 100})

        assert asyncio.run(scenario()) == {'status': 'error', 'error': 'bad request'}
        assert self._received == []
