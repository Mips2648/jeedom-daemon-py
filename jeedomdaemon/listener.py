"""Module providing the Listener class of your daemon.

The Listener receives the messages sent by the php code of your plugin, either through a Unix socket
(recommended) or through a TCP socket on localhost.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import os
import socket
from typing import Any, Awaitable, Callable

MessageCallback = Callable[[dict[str, Any]], Awaitable[Any]]

READ_TIMEOUT = 10.0
"""Maximum time, in seconds, to receive a complete message."""

MAX_MESSAGE_SIZE = 1024 * 1024
"""Maximum size, in bytes, of a message; a bigger message is rejected."""

SOCKET_PERMISSIONS_MASK = 0o117
"""umask used while creating the Unix socket, so that it is accessible by its owner and group only (mode 660)."""


class Listener:
    """Server receiving the messages of your php code until the listen task is canceled.

    Protocol: one JSON object per connection, read until the end of the stream, of at most `MAX_MESSAGE_SIZE` bytes.
    The message must contain the `apikey` of the plugin; it is checked here and removed from the message
    before `on_message_cb` is called with it.

    The connection is then answered with a JSON object, so that php can use the answer if it waits for it:
    * `{"status": "ok"}` or `{"status": "ok", "result": ...}` with what `on_message_cb` returned (if not None)
    * `{"status": "error", "error": "..."}` if the message was rejected or if `on_message_cb` failed

    Provide `socket_path` to listen on a Unix socket, otherwise the Listener uses TCP on `host` and `port`.
    """

    def __init__(self, on_message_cb: MessageCallback, api_key: str, *,
                 socket_path: str | None = None, host: str = '127.0.0.1', port: int = 0) -> None:
        self._on_message_cb = on_message_cb
        self._api_key = api_key
        self._socket_path = socket_path
        self._host = host
        self._port = port
        self._logger = logging.getLogger(__name__)

    def create_listen_task(self) -> asyncio.Task[None]:
        """Helper function to create the listen task, a running loop in the current thread must exist."""
        return asyncio.create_task(self.listen())

    async def listen(self) -> None:
        """Listen function, a task should be made out of it. Don't use this function directly but use `create_listen_task()` instead."""
        try:
            server = await self.__start_server()

            async with server:
                if self._socket_path:
                    self._logger.info('Listening on Unix socket %s', self._socket_path)
                else:
                    self._logger.info('Listening on %s:%s', self._host, self._port)
                await server.serve_forever()
        except asyncio.CancelledError:
            self._logger.info("Listening cancelled")
        finally:
            self.__remove_socket_file()

    async def __start_server(self) -> asyncio.AbstractServer:
        if not self._socket_path:
            return await asyncio.start_server(self.__handle, self._host, port=self._port)

        directory = os.path.dirname(self._socket_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        self.__remove_socket_file()  # left by a daemon that did not stop properly

        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            # the umask is process wide: it is restored before any await, so no other task creates a file with it
            previous_mask = os.umask(SOCKET_PERMISSIONS_MASK)  # the socket is created with the right mode, never more open
            try:
                sock.bind(self._socket_path)
            finally:
                os.umask(previous_mask)
            return await asyncio.start_unix_server(self.__handle, sock=sock)
        except BaseException:
            sock.close()
            raise

    def __remove_socket_file(self) -> None:
        if self._socket_path:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(self._socket_path)

    async def __handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._logger.debug("Received new connection")
        response: dict[str, Any] = {'status': 'error'}
        try:
            raw = await asyncio.wait_for(self.__read_message(reader), timeout=READ_TIMEOUT)
            message = json.loads(raw)
            if not isinstance(message, dict):
                raise ValueError('message must be a JSON object')

            received = message.pop('apikey', None)
            if not isinstance(received, str) or not hmac.compare_digest(received.encode(), self._api_key.encode()):
                # the message is deliberately not logged: it could contain secrets
                self._logger.error('Message rejected: invalid or no apikey')
                response['error'] = 'invalid apikey'
            else:
                result = await self._on_message_cb(message)
                response = {'status': 'ok'}
                if result is not None:
                    response['result'] = result
        except (asyncio.TimeoutError, ValueError) as err:  # json errors and decoding errors are ValueError too
            self._logger.error('Invalid message received: %s', repr(err))
            response['error'] = 'bad request'
        except Exception:  # pylint: disable=broad-except
            self._logger.exception('Error while handling the message')
            response['error'] = 'internal error'

        await self.__reply(writer, response)

    @staticmethod
    async def __read_message(reader: asyncio.StreamReader) -> bytes:
        """Read until the end of the stream, without ever holding more than `MAX_MESSAGE_SIZE` bytes."""
        data = bytearray()
        while chunk := await reader.read(65536):
            data += chunk
            if len(data) > MAX_MESSAGE_SIZE:
                raise ValueError(f'message bigger than {MAX_MESSAGE_SIZE} bytes')
        return bytes(data)

    async def __reply(self, writer: asyncio.StreamWriter, response: dict[str, Any]) -> None:
        try:
            writer.write(json.dumps(response, default=str).encode('utf-8'))
            await writer.drain()
        except ConnectionError:
            self._logger.debug("Connection closed before the answer was sent")  # php does not wait for it when using a simple send
        finally:
            writer.close()
            with contextlib.suppress(ConnectionError):
                await writer.wait_closed()
            self._logger.debug("Close connection")
