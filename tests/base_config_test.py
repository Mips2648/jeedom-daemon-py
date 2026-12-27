"""Test class for base config."""

import unittest

from jeedomdaemon.base_config import BaseConfig


class TestBaseConfig(unittest.TestCase):
    def test_base_config_creation(self):
        """
        Tests if it can create a basic config parser
        """
        config = BaseConfig()
        config.parse([])
        self.assertEqual(config.socket_host, "127.0.0.1")

    def test_base_config_parse(self):
        """
        Tests if it can parse config
        """
        config = BaseConfig()
        config.parse([
            '--loglevel', 'info',
            '--socketport', '42000',
            '--callback', 'http://localhost/path',
            '--apikey', 'cnysltyql',
            '--pid', '123'
        ])
        self.assertEqual(config.log_level, "info")
        self.assertEqual(config.socket_host, "127.0.0.1")
        self.assertEqual(config.socket_port, 42000)
        self.assertEqual(config.callback_url, "http://localhost/path")
        self.assertEqual(config.api_key, "cnysltyql")
        self.assertEqual(config.pid_filename, "123")
        self.assertEqual(config.cycle, 0.5)
        self.assertEqual(config.max_changes_per_cycle, 5000)
        self.assertEqual(config.max_payload_size, 512 * 1024)

    def test_base_config_parse_limits(self):
        """
        Tests if it can parse the payload limits
        """
        config = BaseConfig()
        config.parse(['--maxchangespercycle', '50', '--maxpayloadsize', '1024'])
        self.assertEqual(config.max_changes_per_cycle, 50)
        self.assertEqual(config.max_payload_size, 1024)

    def test_custom_config_parse_with_property(self):
        """
        Tests if it can parse config
        """
        class TestConfig(BaseConfig):
            def __init__(self):
                super().__init__()
                self.add_argument("--clientId", type=str)

            @property
            def client_id(self):
                return str(self._args.clientId)

        config = TestConfig()
        config.parse(['--clientId', 'hfldhfsd'])
        self.assertEqual(config.client_id, "hfldhfsd")

    def test_custom_config_parse_without_property(self):
        """
        Tests if it can parse config
        """
        class TestConfig(BaseConfig):
            def __init__(self):
                super().__init__()
                self.add_argument("--clientId", type=str)

        config = TestConfig()
        config.parse(['--clientId', 'hfldhfsd'])
        self.assertEqual(config.clientId, "hfldhfsd")

    def test_base_config_parse_socket_and_token(self):
        """
        Tests that the Unix socket and the bootstrap token are parsed, and that secrets are not required on the command line
        """
        config = BaseConfig()
        config.parse(['--socket', '/tmp/daemon.sock', '--token', 'abc', '--callback', 'http://localhost/path'])
        self.assertEqual(config.socket_path, '/tmp/daemon.sock')
        self.assertEqual(config.token, 'abc')
        self.assertEqual(config.api_key, '')
        self.assertEqual(config.socket_port, 0)

    def test_base_config_empty_values(self):
        """
        Tests that what is not given is empty, not the string 'None'
        """
        config = BaseConfig()
        config.parse([])
        self.assertEqual(config.callback_url, '')
        self.assertEqual(config.api_key, '')
        self.assertEqual(config.token, '')
        self.assertEqual(config.socket_path, '')

    def test_apply_bootstrap(self):
        """
        Tests that the configuration received from Jeedom is applied, including custom arguments
        """
        class TestConfig(BaseConfig):
            def __init__(self):
                super().__init__()
                self.add_argument("--username", type=str)
                self.add_argument("--client-id", type=str)

        config = TestConfig()
        config.parse(['--token', 'abc'])
        config.apply_bootstrap({'apikey': 'cnysltyql', 'username': 'john', 'client-id': 'xyz', 'other': 5})
        self.assertEqual(config.api_key, 'cnysltyql')
        self.assertEqual(config.username, 'john')
        self.assertEqual(config.client_id, 'xyz')
        self.assertEqual(config.other, 5)

    def test_apply_bootstrap_ignores_reserved_settings(self):
        """
        Tests that Jeedom cannot change how the daemon runs
        """
        config = BaseConfig()
        config.parse(['--socket', '/tmp/daemon.sock', '--token', 'abc', '--callback', 'http://localhost/path', '--pid', '123'])
        config.apply_bootstrap({
            'apikey': 'cnysltyql', 'socket': '/other', 'socketport': 4242, 'callback': 'http://other', 'token': 'x', 'pid': '9', 'loglevel': 'debug'
        })
        self.assertEqual(config.api_key, 'cnysltyql')
        self.assertEqual(config.socket_path, '/tmp/daemon.sock')
        self.assertEqual(config.socket_port, 0)
        self.assertEqual(config.callback_url, 'http://localhost/path')
        self.assertEqual(config.token, 'abc')
        self.assertEqual(config.pid_filename, '123')
        self.assertEqual(config.log_level, 'error')

    def test_api_key_transport(self):
        """
        Tests that the api key is sent in a header when it comes from the bootstrap, in the url when given with --apikey,
        and that --apikeytransport has the priority
        """
        cases = [
            (['--apikey', 'cnysltyql'], 'url'),
            (['--token', 'abc'], 'header'),
            (['--token', 'abc', '--apikey', 'cnysltyql'], 'header'),
            (['--apikey', 'cnysltyql', '--apikeytransport', 'header'], 'header'),
            (['--token', 'abc', '--apikeytransport', 'url'], 'url'),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                config = BaseConfig()
                config.parse(args)
                self.assertEqual(config.api_key_transport, expected)

        config = BaseConfig()
        with self.assertRaises(SystemExit):
            config.parse(['--apikeytransport', 'cookie'])

        config = BaseConfig()
        config.parse(['--token', 'abc'])
        config.apply_bootstrap({'apikey': 'cnysltyql', 'apikeytransport': 'url'})
        self.assertEqual(config.api_key_transport, 'header')

    def test_validate_unix_socket(self):
        config = BaseConfig()
        config.parse(['--socket', '/tmp/daemon.sock', '--callback', 'http://localhost/path', '--apikey', 'cnysltyql'])
        config.validate()

    def test_validate_with_token(self):
        """
        Tests that the api key is not needed on the command line when it will come from the bootstrap
        """
        config = BaseConfig()
        config.parse(['--socket', '/tmp/daemon.sock', '--callback', 'http://localhost/path', '--token', 'abc'])
        config.validate()

    def test_validate_tcp(self):
        config = BaseConfig()
        config.parse(['--socketport', '42000', '--callback', 'http://localhost/path', '--apikey', 'cnysltyql'])
        config.validate()

    def test_validate_errors(self):
        """
        Tests that an unusable configuration is refused
        """
        base = ['--callback', 'http://localhost/path', '--apikey', 'cnysltyql', '--socketport', '42000']
        cases = {
            'callback': ['--apikey', 'cnysltyql', '--socketport', '42000'],
            'API key': ['--callback', 'http://localhost/path', '--socketport', '42000'],
            'socket port': ['--callback', 'http://localhost/path', '--apikey', 'cnysltyql'],
            'privileged port': base[:-1] + ['80'],
            'port too high': base[:-1] + ['65536'],
            'together': base + ['--socket', '/tmp/daemon.sock'],
        }
        for name, args in cases.items():
            with self.subTest(name):
                config = BaseConfig()
                config.parse(args)
                with self.assertRaises(ValueError):
                    config.validate()


if __name__ == '__main__':
    unittest.main()
