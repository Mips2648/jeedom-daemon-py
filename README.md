# jeedom-daemon-py

[![pytest 3.11](https://github.com/Mips2648/jeedom-daemon-py/actions/workflows/pytest-3.11.yml/badge.svg)](https://github.com/Mips2648/jeedom-daemon-py/actions/workflows/pytest-3.11.yml)
[![Sponsor Mips2648](https://img.shields.io/badge/Sponsor-Mips2648-ea4aaa?logo=githubsponsors)](https://github.com/sponsors/Mips2648)

[![pytest 3.13](https://github.com/Mips2648/jeedom-daemon-py/actions/workflows/pytest-3.13.yml/badge.svg)](https://github.com/Mips2648/jeedom-daemon-py/actions/workflows/pytest-3.13.yml)

## Description

This library provides everything needed to build a daemon for a plugin for Jeedom in python.
It's possible to get a daemon skeleton by typing literally less than 5 lines of code.

## Requirements

* **Python 3.11+**

## How to install

Make sure to add it in your requirements

### Manually

```bash
pip3 install jeedomdaemon
```

### Via Jeedom core packages.json

```json
{
  "pre-install": {},
  "apt": {},
  "pip3": {
    "jeedomdaemon": {}
  },
  "npm": {},
  "yarn": {},
  "plugin": {},
  "post-install": {}
}
```

### Via requirements.txt

```txt
jeedomdaemon~=2.0.0
```

## Quick start

Create a file `myDaemon.py` and copy/past the 4 lines of code below and that's it, nothing else to do, your daemon is good to start:

```python
from jeedomdaemon import BaseDaemon

class MyDaemon(BaseDaemon):
    pass

MyDaemon().run()
```

Of course, this does nothing so far except starting, accepting incoming requests from your php code and stopping when it is needed.

So let's add few lines in your daemon class:

```python
from jeedomdaemon import BaseDaemon

class MyDaemon(BaseDaemon):
    def __init__(self) -> None:
        # Standard initialisation
        super().__init__(on_start_cb=self.on_start, on_message_cb=self.on_message, on_stop_cb=self.on_stop)

        # Add here any initialisation your daemon would need

    async def on_start(self):
        """
        This method will be called when your daemon starts.
        This is the place where you should create your tasks, login to remote system, etc
        """
        # if you don't have specific action to do on start, do not create this method
        pass


    async def on_message(self, message: list):
        """
        This function will be called once a message is received from Jeedom; check on api key is done already, just care about your logic
        You must implement the different actions that your daemon can handle.
        """
        pass

    async def on_stop(self):
        """
        This callback will be called when the daemon needs to stop`
        You need to close your remote connexions and cancel background tasks if any here.
        """
        # if you don't have specific action to do on stop, do not create this method
        pass

MyDaemon().run()
```

## Configuration

Without additional work, your daemon will accept following argument when started by your php code:

* --loglevel - a string (Jeedom format) giving the log Level for the daemon
* --socket - path of the Unix socket on which the daemon will listen for incoming messages from your php code (recommended)
* --sockethost - usually not needed, default is '127.0.0.1'
* --socketport - port on which the daemon will open a tcp socket to listen for incoming messages from your php code, instead of `--socket`
* --callback - callback url to use by your daemon to send data to your php code
* --token - one-time token to get the configuration of the daemon (api key, user, password...) from Jeedom, see [Secrets](#secrets)
* --apikey - the API key use to valid communication; not needed when a token is given. Deprecated: use `--token`
* --apikeytransport - how the API key is sent to your php code: `header` (in the `X-API-Key` header) or `url` (not recommended); by default `header` with `--token` and `url` with `--apikey`, see [API key sent to Jeedom](#api-key-sent-to-jeedom)
* --pid - the pid filename
* --cycle - a float value giving at which frequency the daemon should send requests to your PHP code, by default every 0.5s (max)
* --maxchangespercycle - maximum number of changes (final keys) sent in a single request, by default 5000
* --maxpayloadsize - maximum approximate size in bytes of a single request payload, by default 524288 (512 KB)

Give either `--socket` or `--socketport` (between 1024 and 65535), not both.

Changes added with `add_change` are queued and sent in batches: a batch stops as soon as one of the two limits above is reached, and the next batch is sent shortly after (without waiting a full cycle) as long as the queue is not empty. This avoids sending a huge payload to Jeedom when a burst of changes occurs, e.g. at start-up. A single value bigger than `--maxpayloadsize` is sent alone so it never blocks the queue.

It will happen that you need to receive some additional values from Jeedom to be able to start your daemon, like a user & password to login somewhere. In that case create a child class like in this example and provide it during daemon initialisation:

```python
from jeedomdaemon import BaseDaemon, BaseConfig

class DemoConfig(BaseConfig):
    """This is where you declare your custom argument/configuration

    Remember that all usual arguments are managed by the BaseConfig class already so you only have to take care of yours; e.g. user & password in this case
    """
    def __init__(self):
        super().__init__()

        self.add_argument("--user", type=str, default='Harrison')
        self.add_argument("--password", type=str)

class MyDaemon(BaseDaemon):
    def __init__(self) -> None:
        # provide your custom config class during init
        super().__init__(config=DemoConfig(), on_start_cb=...)

        # ...

```

Your values are then available as attributes of the config: `self._config.user`, `self._config.password`.

## Secrets

Everything given on the command line of a daemon can be read by every local user, with `ps` for example. So don't give the API key, user, password... that way: start the daemon with `--token` instead, a one-time token created by your php code.
At start-up the daemon sends this token to your callback url (`POST` with `{"bootstrap_token": "<token>"}`) and receives its configuration in return, as a JSON object:

```json
{"apikey": "the api key", "user": "john", "password": "secret"}
```

* `apikey` is mandatory.
* Every other key is the name of an argument, without the leading `--`, and is applied to your config as if it had been given on the command line (e.g. `user` for `--user`). Declare them with `add_argument` as usual, but don't make them `required` since they are not on the command line. The values keep the type of the JSON, no conversion is made.
* The settings which tell how the daemon runs (`loglevel`, `socket`, `sockethost`, `socketport`, `callback`, `token`, `apikeytransport` and `pid`) can only come from the command line and are ignored if Jeedom sends them.

The daemon does not start if Jeedom refuses the token, answers incorrectly or cannot be reached (it tries 3 times in that case).
The token is valid once, so it is useless for anyone who reads it later.

The php side is provided by the [jeedom-tools](https://github.com/Mips2648/jeedom-tools) library: `launchDaemon()` and `handleDaemonBootstrapRequest()` of its daemon traits.

You can still give `--apikey` and your own arguments on the command line and no `--token`: the daemon then starts without any exchange with Jeedom as with previous version. This is **deprecated**, and a warning is written in the log at start-up: switch to `--token`.

### API key sent to Jeedom

Each request of the daemon to your callback url carries the API key of your plugin, either in the `X-API-Key` HTTP header or in the url (`?apikey=...`):

* daemon started with `--token`: in the header. Your php code reads it with `$_SERVER['HTTP_X_API_KEY']`; note that `init('apikey')` does not read headers. The [jeedom-tools](https://github.com/Mips2648/jeedom-tools) library does it for you.
* daemon started with `--apikey` (deprecated): in the url, as before v3, so that the php code of existing plugins keeps working.

`--apikeytransport header` or `--apikeytransport url` forces one or the other. The url is **not recommended**: urls, including the API key, are written in the access logs of the web server and can end up in other logs or in a support request.

## Messages from your php code

The messages are JSON objects, one per connection and at most 1 MB, which must contain the `apikey` of your plugin; the daemon checks it and removes it before calling `on_message` with the message as a `dict`.

What `on_message` returns, if anything, is sent back to your php code as the answer:

* `{"status": "ok"}` or `{"status": "ok", "result": ...}` with what `on_message` returned, if it is not `None`
* `{"status": "error", "error": "..."}` if the message was rejected or if `on_message` raised an exception

The returned value must be JSON serializable, and be returned quickly if your php code waits for it.

## Migrating from v2 to v3

* **API key sent to Jeedom**: unchanged for a daemon started with `--apikey`, it is still sent in the url. A daemon started with `--token` sends it in the `X-API-Key` header, which your php callback must read (see [API key sent to Jeedom](#api-key-sent-to-jeedom)).
* **Listening**: the daemon can listen on a Unix socket (`--socket`) in addition to the TCP socket (`--socketport`), which still works as before.
* **Secrets**: `--token` is new, `--apikey` is not mandatory anymore and is deprecated. The daemon can still be started with `--apikey` instead of `--token`, a warning is then written in the log.
* **`on_message`**: it receives a `dict` without the `apikey`, and what it returns is now sent back to php.
* **API key check**: it is now done in the `Listener`. A message with an invalid key is no longer written to the log, as it could contain secrets.
* **`BaseDaemon(config=...)`**: the default config is now created for each daemon, not once at import.
* **`BaseConfig`**: new `socket_path`, `token`, `apply_bootstrap()` and `validate()`; `callback_url` and `api_key` are empty strings, not `'None'`, when they are not given.
* **Exit code**: the daemon exits with code 1 when it cannot start (invalid configuration, bootstrap refused, Jeedom not reachable, exception in `on_start`) or fails, 0 only when it is stopped.
* **`Listener`** moved from `jeedomdaemon.aio_connector` to `jeedomdaemon.listener`, its constructor changed and it is not a singleton anymore.

## What's next

I suggest you to take a look at this [demo plugin](https://github.com/Mips2648/jeedom-aiodemo) which implements this library
