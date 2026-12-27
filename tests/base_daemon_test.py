"""Test class for base config."""

import asyncio
import logging
import socket
from unittest import mock
import pytest

from jeedomdaemon.base_daemon import BaseDaemon
from jeedomdaemon.base_config import BaseConfig
from jeedomdaemon.bootstrap import BootstrapError


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class TestBaseDaemon():

    # Arrange
    @pytest.fixture(autouse=True)
    def daemon_config(self):
        self._config = BaseConfig()
        self._config.parse([
            '--loglevel', 'info',
            '--socketport', '42000',
            '--callback', 'http://localhost/path',
            '--apikey', 'cnysltyql',
            '--pid', '/tmp/test_daemon'
        ])

    # Arrange
    @pytest.fixture(autouse=True)
    def test_daemon(self):
        self._test_daemon = BaseDaemon(self._config)

    async def _on_start_cb(self):
        raise Exception("Test")

    @mock.patch("builtins.open", new_callable=mock.mock_open)
    def test_base_daemon_creation(self, mock_open_method):
        """
        Tests that a daemon which cannot reach Jeedom exits with an error code
        """
        with pytest.raises(SystemExit) as pytest_wrapped_e:
            with mock.patch('jeedomdaemon.publisher.Publisher.test_callback', new_callable=mock.AsyncMock) as mock_test_callback:
                mock_test_callback.return_value = False
                self._test_daemon.run()
        assert pytest_wrapped_e.value.code == 1
        mock_test_callback.assert_awaited_once()

    @mock.patch("builtins.open", new_callable=mock.mock_open)
    def test_base_daemon_initialization(self, mock_open_method):
        """
        Tests if the daemon initializes correctly
        """
        assert self._test_daemon._config == self._config

    @mock.patch("builtins.open", new_callable=mock.mock_open)
    def test_base_daemon_on_start_exception(self, mock_open_method):
        """
        Tests on start callback exception
        """
        testdaemon = BaseDaemon(self._config, on_start_cb=self._on_start_cb)
        logger = logging.getLogger('jeedomdaemon.base_daemon')
        with pytest.raises(SystemExit) as pytest_wrapped_e:
            with mock.patch('jeedomdaemon.publisher.Publisher.test_callback') as mock_test_callback:
                with mock.patch.object(logger, 'error') as mock_error:
                    testdaemon.run()
        assert pytest_wrapped_e.value.code == 1
        mock_test_callback.assert_called_once()
        mock_error.assert_called_once()
        assert 'Test' in str(mock_error.call_args[0][1])

    @mock.patch("builtins.open", new_callable=mock.mock_open)
    def test_base_daemon_bootstrap(self, mock_open_method):
        """
        Tests that a daemon started with a token gets its configuration from Jeedom before it starts
        """
        config = BaseConfig()
        config.parse(['--socketport', '42001', '--callback', 'http://localhost/path', '--token', 'thetoken', '--pid', '/tmp/test_daemon'])
        testdaemon = BaseDaemon(config)
        with pytest.raises(SystemExit):
            with mock.patch('jeedomdaemon.base_daemon.fetch_bootstrap', new_callable=mock.AsyncMock) as mock_fetch:
                mock_fetch.return_value = {'apikey': 'fromjeedom'}
                with mock.patch('jeedomdaemon.publisher.Publisher.test_callback', new_callable=mock.AsyncMock) as mock_test_callback:
                    mock_test_callback.return_value = False
                    testdaemon.run()
        mock_fetch.assert_awaited_once_with('http://localhost/path', 'thetoken')
        mock_test_callback.assert_awaited_once()
        assert config.api_key == 'fromjeedom'
        assert config.api_key_transport == 'header'

    @pytest.mark.parametrize('args, deprecated', [(['--apikey', 'cnysltyql'], True), (['--token', 'thetoken'], False)])
    @mock.patch("builtins.open", new_callable=mock.mock_open)
    def test_base_daemon_api_key_on_command_line_is_deprecated(self, mock_open_method, args, deprecated):
        """
        Tests that a warning is logged at start when the api key is given on the command line
        """
        config = BaseConfig()
        config.parse(['--socketport', '42001', '--callback', 'http://localhost/path', '--pid', '/tmp/test_daemon'] + args)
        testdaemon = BaseDaemon(config)
        logger = logging.getLogger('jeedomdaemon.base_daemon')
        with pytest.raises(SystemExit):
            with mock.patch('jeedomdaemon.base_daemon.fetch_bootstrap', new_callable=mock.AsyncMock, return_value={'apikey': 'fromjeedom'}), \
                    mock.patch('jeedomdaemon.publisher.Publisher.test_callback', new_callable=mock.AsyncMock, return_value=False), \
                    mock.patch.object(logger, 'warning') as mock_warning:
                testdaemon.run()
        warnings = [call.args[0] for call in mock_warning.call_args_list]
        assert any(w.startswith('DEPRECATED') for w in warnings) is deprecated

    @mock.patch("builtins.open", new_callable=mock.mock_open)
    def test_base_daemon_bootstrap_failure(self, mock_open_method):
        """
        Tests that a daemon which cannot get its configuration does not start
        """
        config = BaseConfig()
        config.parse(['--socketport', '42001', '--callback', 'http://localhost/path', '--token', 'thetoken', '--pid', '/tmp/test_daemon'])
        testdaemon = BaseDaemon(config)
        logger = logging.getLogger('jeedomdaemon.base_daemon')
        with pytest.raises(SystemExit) as pytest_wrapped_e:
            with mock.patch('jeedomdaemon.base_daemon.fetch_bootstrap', new_callable=mock.AsyncMock) as mock_fetch:
                mock_fetch.side_effect = BootstrapError('refused')
                with mock.patch('jeedomdaemon.publisher.Publisher.test_callback', new_callable=mock.AsyncMock) as mock_test_callback:
                    with mock.patch.object(logger, 'error') as mock_error:
                        testdaemon.run()
        assert pytest_wrapped_e.value.code == 1
        mock_test_callback.assert_not_called()
        mock_error.assert_called_once()

    @mock.patch("builtins.open", new_callable=mock.mock_open)
    def test_base_daemon_invalid_config(self, mock_open_method):
        """
        Tests that a daemon without any way to know its api key does not start
        """
        config = BaseConfig()
        config.parse(['--socketport', '42001', '--callback', 'http://localhost/path', '--pid', '/tmp/test_daemon'])
        testdaemon = BaseDaemon(config)
        logger = logging.getLogger('jeedomdaemon.base_daemon')
        with pytest.raises(SystemExit):
            with mock.patch('jeedomdaemon.publisher.Publisher.test_callback', new_callable=mock.AsyncMock) as mock_test_callback:
                with mock.patch.object(logger, 'error') as mock_error:
                    testdaemon.run()
        mock_test_callback.assert_not_called()
        mock_error.assert_called_once()

    @mock.patch("builtins.open", new_callable=mock.mock_open)
    def test_base_daemon_invalid_config_keeps_the_token(self, mock_open_method):
        """
        Tests that the command line is checked before the bootstrap, so that the token is not consumed for nothing
        """
        config = BaseConfig()
        config.parse(['--socketport', '42001', '--socket', '/tmp/daemon.sock', '--callback', 'http://localhost/path',
                      '--token', 'thetoken', '--pid', '/tmp/test_daemon'])
        testdaemon = BaseDaemon(config)
        with pytest.raises(SystemExit) as pytest_wrapped_e:
            with mock.patch('jeedomdaemon.base_daemon.fetch_bootstrap', new_callable=mock.AsyncMock) as mock_fetch:
                testdaemon.run()
        assert pytest_wrapped_e.value.code == 1
        mock_fetch.assert_not_called()

    @mock.patch("builtins.open", new_callable=mock.mock_open)
    def test_base_daemon_stop(self, mock_open_method):
        """
        Tests that stop() calls on_stop, cancels the running tasks and ends the daemon with exit code 0
        """
        events = []

        async def long_task():
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                events.append('task cancelled')
                raise

        async def on_start():
            asyncio.create_task(long_task())
            asyncio.get_running_loop().call_later(0.1, lambda: asyncio.create_task(testdaemon.stop()))

        async def on_stop():
            events.append('on_stop')

        config = BaseConfig()
        config.parse(['--socketport', str(free_port()), '--callback', 'http://localhost/path', '--apikey', 'cnysltyql', '--pid', '/tmp/test_daemon'])
        testdaemon = BaseDaemon(config, on_start_cb=on_start, on_stop_cb=on_stop)
        with pytest.raises(SystemExit) as pytest_wrapped_e:
            with mock.patch('jeedomdaemon.publisher.Publisher.test_callback', new_callable=mock.AsyncMock, return_value=True), \
                    mock.patch.object(BaseDaemon, '_BaseDaemon__add_signal_handler', new_callable=mock.AsyncMock):  # not supported on Windows
                testdaemon.run()
        assert pytest_wrapped_e.value.code == 0
        assert events == ['on_stop', 'task cancelled']
