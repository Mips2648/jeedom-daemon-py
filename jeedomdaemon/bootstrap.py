"""Module providing the bootstrap of your daemon.

To avoid secrets (api key, user, password...) in the command line of the daemon, where every local user can read them,
the php code of the plugin starts the daemon with a one-time token only (`--token`).
The daemon sends this token to the callback of the plugin and receives its configuration in return.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

DEFAULT_RETRIES = 3
DEFAULT_TIMEOUT = 10.0
DEFAULT_RETRY_DELAY = 1.0


class BootstrapError(Exception):
    """The configuration of the daemon could not be retrieved from Jeedom: the daemon must not start."""


async def fetch_bootstrap(callback_url: str, token: str, retries: int = DEFAULT_RETRIES,
                          timeout: float = DEFAULT_TIMEOUT, retry_delay: float = DEFAULT_RETRY_DELAY) -> dict[str, Any]:
    """Exchange the one-time token against the configuration of the daemon.

    Args:
        callback_url: the callback url of the plugin.
        token: the one-time token received with `--token`.
        retries: number of attempts if Jeedom cannot be reached.
        timeout: timeout of each attempt, in seconds.
        retry_delay: delay before the next attempt, in seconds, multiplied by the number of attempts already made.

    Returns:
        The configuration sent by Jeedom: always contains `apikey`, and any other value the plugin wants to give to its daemon.

    Raises:
        BootstrapError: if Jeedom refused the token or answered incorrectly, or if it cannot be reached.

    The token can be used only once: it is considered as consumed as soon as Jeedom answered, whatever the answer,
    so a new attempt is only made when Jeedom could not be reached.
    """
    logger = logging.getLogger(__name__)
    last_error: Exception | None = None

    for attempt in range(1, retries + 1):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
                async with session.post(callback_url, json={'bootstrap_token': token}) as resp:
                    if resp.status != 200:
                        raise BootstrapError(f'Jeedom refused the bootstrap: HTTP {resp.status}')
                    data = await resp.json(content_type=None)
        except (aiohttp.ClientConnectionError, asyncio.TimeoutError) as err:
            last_error = err
            logger.warning('Bootstrap attempt %d/%d failed: %s', attempt, retries, repr(err))
            if attempt < retries:
                await asyncio.sleep(retry_delay * attempt)
            continue
        except aiohttp.InvalidURL as err:  # also a ValueError: must be handled first
            raise BootstrapError(f'Invalid callback url: {callback_url}') from err
        except ValueError as err:  # the answer is not a valid JSON
            raise BootstrapError('The answer of Jeedom to the bootstrap is not valid JSON') from err

        if not isinstance(data, dict) or not isinstance(data.get('apikey'), str) or not data['apikey']:
            raise BootstrapError('The answer of Jeedom to the bootstrap is incomplete: no apikey')
        return data

    raise BootstrapError(f'Jeedom could not be reached after {retries} attempts: {last_error!r}')
