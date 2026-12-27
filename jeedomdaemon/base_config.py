"""Module providing a base class to parse the configuration of your daemon.

This module defines the BaseConfig class, which can be extended to add custom
configuration options for your Jeedom daemon.
"""

from __future__ import annotations

import argparse
import logging
from typing import Any, Sequence

from .publisher import API_KEY_TRANSPORT_HEADER, API_KEY_TRANSPORT_URL, API_KEY_TRANSPORTS, DEFAULT_MAX_CHANGES_PER_CYCLE, DEFAULT_MAX_PAYLOAD_SIZE

BOOTSTRAP_RESERVED_KEYS = frozenset({'loglevel', 'socket', 'sockethost', 'socketport', 'callback', 'token', 'pid', 'apikeytransport'})
"""Settings telling how the daemon runs: they cannot be changed by the configuration received from Jeedom during the bootstrap."""

MIN_SOCKET_PORT = 1024
MAX_SOCKET_PORT = 65535


class BaseConfig():
    """Base config class, if you need a custom configuration you can inherit from this class

    This class supports following arguments, you don't need to declare them:
    * --loglevel
    * --socket
    * --sockethost
    * --socketport
    * --callback
    * --token
    * --apikey
    * --apikeytransport
    * --pid
    * --cycle
    * --maxchangespercycle
    * --maxpayloadsize

    If you need additional arguments then simply create a child class and add them in your constructor, e.g.:
        ```
        class MyOwnConfig(BaseConfig):
            def __init__(self):
                super().__init__()

                self.add_argument("--user", type=str, default='john')
                self.add_argument("--password", type=str)
        ```
    The first arg is the expected argument from Jeedom, then it's interesting to specify the expected type and a default value if needed

    Secrets (api key, user, password...) should not be given on the command line, where every local user can read them:
    start your daemon with `--token` instead and Jeedom will send the configuration to the daemon, see `apply_bootstrap`.
    Arguments received this way are not on the command line, so don't declare them as `required`.
    """

    def __init__(self) -> None:
        self._args: argparse.Namespace | None = None
        self.__parser = argparse.ArgumentParser(description='Daemon for Jeedom plugin')
        self.add_argument("--loglevel", help="Log Level for the daemon", type=str, default='error')
        self.add_argument("--socket", help="Path of the Unix socket on which the daemon will listen, instead of a TCP socket", type=str)
        self.add_argument("--sockethost", help="Socket host", type=str, default='127.0.0.1')
        self.add_argument("--socketport", help="Socket Port", type=int, default=0)
        self.add_argument("--callback", help="Jeedom callback url", type=str)
        self.add_argument("--token", help="One-time token to get the configuration of the daemon from Jeedom", type=str)
        self.add_argument("--apikey", help="Plugin API Key, not needed when a token is given", type=str)
        self.add_argument("--apikeytransport",
                          help="How the API key is sent to Jeedom: in a header or in the url (not recommended); by default header with --token, url otherwise",
                          type=str, choices=API_KEY_TRANSPORTS)
        self.add_argument("--pid", help="daemon pid", type=str)
        self.add_argument("--cycle", help="cycle", type=float, default=0.5)
        self.add_argument("--maxchangespercycle", help="Maximum number of changes (leaves) sent in a single request", type=int, default=DEFAULT_MAX_CHANGES_PER_CYCLE)
        self.add_argument("--maxpayloadsize", help="Maximum approximate size in bytes of a single request payload", type=int, default=DEFAULT_MAX_PAYLOAD_SIZE)

    def add_argument(self, *args: Any, **kwargs: Any) -> argparse.Action:
        """Add an argument to parse.

        e.g. from your child class:
            ```
            self.add_argument("--clientId", type=str)
            self.add_argument("--intValue", type=int, default=5)
            ```
        The first arg is the expected argument from Jeedom, then it's interesting to specify the expected type and a default value if needed
        """
        return self.__parser.add_argument(*args, **kwargs)

    def parse(self, args: Sequence[str] | None = None) -> None:
        """Actually parses the config, it will be done for you at daemon start.

        Args:
            args (Sequence[str] | None): List of arguments to parse. If None, parses sys.argv.
        """
        if self._args is None:
            self._args = self.__parser.parse_args(args)

    def apply_bootstrap(self, data: dict[str, Any]) -> None:
        """Apply the configuration received from Jeedom during the bootstrap, it will be done for you at daemon start.

        Each key is the name of an argument, without the leading `--`, e.g. `apikey`, `user` or `password`.
        The settings of `BOOTSTRAP_RESERVED_KEYS` are ignored.
        The values keep the type they have in the JSON sent by Jeedom, no conversion is made.
        """
        logger = logging.getLogger(__name__)
        for key, value in data.items():
            name = key.replace('-', '_')
            if name in BOOTSTRAP_RESERVED_KEYS:
                logger.warning("Bootstrap setting '%s' ignored: it can only be given on the command line", key)
                continue
            setattr(self._args, name, value)

    def validate(self) -> None:
        """Check that the configuration is usable, it will be done for you at daemon start, before the bootstrap.

        Only the command line is checked: the bootstrap cannot change these settings, and it gives the api key.

        Raises:
            ValueError: if the configuration is incomplete or inconsistent.
        """
        if not self.callback_url:
            raise ValueError("Missing callback url: --callback is required")
        if not self.token and not self.api_key:
            raise ValueError("Missing API key: give --token to get it from Jeedom (or --apikey)")
        if self.socket_path:
            if self.socket_port:
                raise ValueError("--socket and --socketport cannot be used together")
        elif not MIN_SOCKET_PORT <= self.socket_port <= MAX_SOCKET_PORT:
            raise ValueError(f"Invalid socket port: {self.socket_port}. Give --socket or a port between {MIN_SOCKET_PORT} and {MAX_SOCKET_PORT} (inclusive)")

    def __getattr__(self, name: str) -> Any:
        if name == '_args':
            raise AttributeError(name)
        return getattr(self._args, name)

    @property
    def callback_url(self) -> str:
        """Returns the callback url to Jeedom, empty if not given."""
        return str(self._args.callback or '')

    @property
    def token(self) -> str:
        """Returns the one-time token to get the configuration from Jeedom, empty if not given."""
        return str(self._args.token or '')

    @property
    def socket_path(self) -> str:
        """Returns the path of the Unix socket of the daemon, empty if the daemon listens on a TCP socket."""
        return str(self._args.socket or '')

    @property
    def socket_host(self) -> str:
        """Returns the daemon socket host."""
        return str(self._args.sockethost)

    @property
    def socket_port(self) -> int:
        """Returns the daemon socket port."""
        return int(self._args.socketport)

    @property
    def log_level(self) -> str:
        """Returns the log level."""
        return str(self._args.loglevel)

    @property
    def api_key(self) -> str:
        """Returns the api key, empty if not known yet."""
        return str(self._args.apikey or '')

    @property
    def api_key_transport(self) -> str:
        """Returns how the api key is sent to Jeedom: `header` or `url`.

        Unless `--apikeytransport` is given: `header` when the api key comes from the bootstrap (`--token`),
        `url` when it is given with `--apikey`, as before v3, so that the php code of existing plugins keeps working.
        """
        if self._args.apikeytransport:
            return str(self._args.apikeytransport)
        return API_KEY_TRANSPORT_HEADER if self.token else API_KEY_TRANSPORT_URL

    @property
    def pid_filename(self) -> str:
        """Returns the pid."""
        return str(self._args.pid)

    @property
    def cycle(self) -> float:
        """Returns the cycle."""
        return float(self._args.cycle)

    @property
    def max_changes_per_cycle(self) -> int:
        """Returns the maximum number of changes (leaves) sent in a single request."""
        return int(self._args.maxchangespercycle)

    @property
    def max_payload_size(self) -> int:
        """Returns the maximum approximate size in bytes of a single request payload."""
        return int(self._args.maxpayloadsize)
