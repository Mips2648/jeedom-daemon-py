"""Module providing a base class for your daemon.

This module defines the BaseDaemon class, which should be subclassed to implement
custom Jeedom daemons. Override the on_start, on_message, and on_stop callbacks as needed.
"""

from __future__ import annotations

import logging
import signal
import os
import sys
import asyncio
import functools
from typing import Any, Awaitable, Callable

from .version import VERSION
from .utils import Utils
from .publisher import Publisher
from .base_config import BaseConfig
from .bootstrap import fetch_bootstrap
from .listener import Listener


class BaseDaemon:
    """Base daemon class for your daemon

    You should inherit your daemon from it and implement the needed functions amongst on_start, on_message and on_stop

        ```
        class MyDaemon(BaseDaemon):
            def __init__(self) -> None:
                # Standard initialisation
                super().__init__(on_start_cb=self.on_start, on_message_cb=self.on_message, on_stop_cb=self.on_stop)

                # Add here any initialisation your daemon would need

            async def on_start(self):
                # if you don't have specific action to do on start, do not create this method
                pass


            async def on_message(self, message: dict):
                # what you return, if anything, is sent back to your php code
                pass

            async def on_stop(self):
                # if you don't have specific action to do on stop, do not create this method
                pass
        ```

    Your daemon listens for the messages of your php code on a Unix socket (`--socket`) or on a TCP socket (`--socketport`).

    To send feedback to Jeedom you have 4 possibilities depending your use case.
    If you are in an async method:
        * await self.send_to_jeedom(payload) will send a single message with the given payload
        * await self.add_change(key, value) will add the key/value to the payload of the next cycle

    If not:
        * self.create_task_send_to_jeedom(payload) will send a single message with the given payload
        * self.create_task_add_change(key, value) will add the key/value to the payload of the next cycle
    """

    def __init__(self,
                 config: BaseConfig | None = None,
                 on_start_cb: Callable[..., Awaitable[None]] | None = None,
                 on_message_cb: Callable[[dict[str, Any]], Awaitable[Any]] | None = None,
                 on_stop_cb: Callable[..., Awaitable[None]] | None = None,
                 ) -> None:
        self._config: BaseConfig = config if config is not None else BaseConfig()
        self._config.parse()
        self.__listen_task: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._publisher: Publisher | None = None
        self._logger = logging.getLogger(__name__)
        self.__log_level = Utils.convert_log_level(self._config.log_level)
        self.__on_start_cb = on_start_cb
        self.__on_message_cb = on_message_cb
        self.__on_stop_cb = on_stop_cb

        Utils.init_logger(self._config.log_level)
        logging.getLogger('asyncio').setLevel(logging.WARNING)

    def set_logger_log_level(self, logger_name: str) -> None:
        """ Helper function to set the log level to the given logger"""
        logging.getLogger(logger_name).setLevel(self.log_level)

    @property
    def log_level(self) -> int:
        """ Returns the log level"""
        return self.__log_level

    def run(self) -> None:
        """Start the main loop of the daemon.

        Exits with code 0 when the daemon is stopped, 1 if it could not start or failed.
        """
        exit_code = 0
        try:
            self._logger.info('Starting daemon (lib version %s) with log level: %s', VERSION, self._config.log_level)
            Utils.write_pid(str(self._config.pid_filename))

            asyncio.run(self.__run())
        except Exception as ex:
            exit_code = 1
            exception_type, exception_object, exception_traceback = sys.exc_info()
            filename = exception_traceback.tb_frame.f_code.co_filename
            line_number = exception_traceback.tb_lineno
            self._logger.error('Fatal error: %s(%s) in %s on line %s', ex, exception_type, filename, line_number)
        finally:
            self._logger.info("Shutdown")
            try:
                self._logger.debug("Removing PID file %s", self._config.pid_filename)
                os.remove(self._config.pid_filename)
            except:  # noqa: E722
                pass

            self._logger.debug("Exit %d", exit_code)
            sys.stdout.flush()
            sys.exit(exit_code)

    async def __bootstrap(self) -> None:
        """Get the configuration (api key, user, password...) from Jeedom if the daemon has been started with a token."""
        if not self._config.token:
            return

        data = await fetch_bootstrap(self._config.callback_url, self._config.token)
        self._config.apply_bootstrap(data)
        self._logger.info('Configuration received from Jeedom')

    async def __run(self) -> None:
        self._loop = asyncio.get_running_loop()

        self._config.validate()  # before the bootstrap, so that a wrong command line does not consume the token
        if self._config.api_key:
            self._logger.warning("DEPRECATED: the API key is given on the command line (--apikey), where every local user can read it. "
                                 "Start the daemon with --token instead, so that it gets its configuration from Jeedom")
        await self.__bootstrap()

        listener = Listener(self.__on_socket_message, self._config.api_key,
                            socket_path=self._config.socket_path or None,
                            host=self._config.socket_host, port=self._config.socket_port)
        self.__listen_task = listener.create_listen_task()

        async with Publisher(self._config.callback_url, self._config.api_key, self._config.cycle,
                             self._config.max_changes_per_cycle, self._config.max_payload_size,
                             api_key_transport=self._config.api_key_transport) as self._publisher:
            if not await self._publisher.test_callback():
                raise RuntimeError("Jeedom cannot be reached with the callback url")

            if self.__on_start_cb is not None and asyncio.iscoroutinefunction(self.__on_start_cb):
                try:
                    await self.__on_start_cb()
                except Exception as e:
                    raise RuntimeError(f"Exception occurred when calling on_start_cb: {e!r}") from e

            self._publisher.create_send_task()

            await self.__add_signal_handler()
            await asyncio.sleep(1)  # allow  all tasks to start

            await self.__listen_task  # ends when stop() cancels it
            await self.__cancel_other_tasks()  # while the publisher is still open

    async def stop(self) -> None:
        """Stop the daemon: on_stop_cb is called, then all running tasks are canceled."""

        if self.__on_stop_cb is not None:
            try:
                await self.__on_stop_cb()
            except Exception as e:
                self._logger.warning("Exception occurred when calling on_stop_cb: %s", e)

        if self.__listen_task is not None:
            self.__listen_task.cancel()

    async def __cancel_other_tasks(self) -> None:
        tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        self._logger.info("Cancelling %i tasks", len(tasks))
        for task in tasks:
            task.cancel()
        for result in await asyncio.gather(*tasks, return_exceptions=True):
            if isinstance(result, Exception):
                self._logger.warning("Some exception occurred during cancellation: %s", result)

    def __ask_exit(self, sig: int) -> None:
        self._logger.info("Signal %i caught, exiting...", sig)
        asyncio.create_task(self.stop())

    async def __add_signal_handler(self) -> None:
        self._loop.add_signal_handler(signal.SIGINT, functools.partial(self.__ask_exit, signal.SIGINT))
        self._loop.add_signal_handler(signal.SIGTERM, functools.partial(self.__ask_exit, signal.SIGTERM))

    async def __on_socket_message(self, message: dict[str, Any]) -> Any:
        """Called by the listener once the api key of the message has been checked (and removed from it)."""
        if self.__on_message_cb is None:
            self._logger.warning('Message received on socket but no callback defined')
            return None

        return await self.__on_message_cb(message)

    async def send_to_jeedom(self, payload: dict[str, Any]) -> bool:
        """
        Will send the payload provided.
        returns true if successful or false otherwise
        """
        return await self._publisher.send_to_jeedom(payload)

    def create_task_send_to_jeedom(self, payload: dict[str, Any]) -> None:
        """Create a task to send the given payload to Jeedom asynchronously.

        Args:
            payload (dict): The data to send to Jeedom.
        """
        self._loop.create_task(self._publisher.send_to_jeedom(payload))

    async def add_change(self, key: str, value: Any) -> None:
        """Add a key/value pair to the payload of the next cycle.

        Args:
            key (str): The key to add or update.
            value: The value to associate with the key.
        """
        await self._publisher.add_change(key, value)

    def create_task_add_change(self, key: str, value: Any) -> None:
        """Create a task to add a key/value pair to the payload of the next cycle asynchronously.

        Args:
            key (str): The key to add or update.
            value: The value to associate with the key.
        """
        self._loop.create_task(self._publisher.add_change(key, value))
