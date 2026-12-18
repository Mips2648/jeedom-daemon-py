"""Test class for the bootstrap."""

import json
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from aioresponses import aioresponses

from jeedomdaemon.bootstrap import BootstrapError, fetch_bootstrap


class TestFetchBootstrap():

    async def _fetch(self, handler, **kwargs: Any) -> dict:
        app = web.Application()
        app.router.add_post('/', handler)
        async with TestServer(app) as server:
            return await fetch_bootstrap(str(server.make_url('/')), 'thetoken', **kwargs)

    @pytest.mark.asyncio
    async def test_fetch_bootstrap(self):
        received = []

        async def handler(request: web.Request):
            received.append(await request.json())
            return web.json_response({'apikey': 'cnysltyql', 'username': 'john', 'password': 'secret'})

        data = await self._fetch(handler)
        assert data == {'apikey': 'cnysltyql', 'username': 'john', 'password': 'secret'}
        assert received == [{'bootstrap_token': 'thetoken'}]

    @pytest.mark.asyncio
    async def test_fetch_bootstrap_content_type_is_not_checked(self):
        async def handler(request: web.Request):
            return web.Response(text=json.dumps({'apikey': 'cnysltyql'}), content_type='text/html')

        assert await self._fetch(handler) == {'apikey': 'cnysltyql'}

    @pytest.mark.asyncio
    async def test_fetch_bootstrap_refused(self):
        """The token is consumed as soon as Jeedom answers: no new attempt"""
        calls = []

        async def handler(request: web.Request):
            calls.append(1)
            return web.json_response({'error': 'invalid token'}, status=403)

        with pytest.raises(BootstrapError):
            await self._fetch(handler, retry_delay=0)
        assert len(calls) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize('body', ['not json', '[1, 2]', '{"username": "john"}', '{"apikey": ""}', '{"apikey": 5}'])
    async def test_fetch_bootstrap_invalid_answer(self, body: str):
        async def handler(request: web.Request):
            return web.Response(text=body)

        with pytest.raises(BootstrapError):
            await self._fetch(handler, retry_delay=0)

    @pytest.mark.asyncio
    async def test_fetch_bootstrap_retries_if_jeedom_cannot_be_reached(self):
        async def handler(request: web.Request):
            return web.json_response({'apikey': 'cnysltyql'})

        # aioresponses cannot build responses with recent aiohttp: only the first attempt is faked
        original_request = aiohttp.ClientSession._request
        calls = []

        async def refused_once(session, *args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise aiohttp.ClientConnectionError('refused')
            return await original_request(session, *args, **kwargs)

        with patch.object(aiohttp.ClientSession, '_request', refused_once):
            data = await self._fetch(handler, retries=2, retry_delay=0)
        assert data == {'apikey': 'cnysltyql'}
        assert len(calls) == 2

    @pytest.mark.asyncio
    async def test_fetch_bootstrap_gives_up(self):
        with aioresponses() as mocked:
            mocked.post('http://local/', exception=aiohttp.ClientConnectionError('refused'), repeat=True)
            with pytest.raises(BootstrapError):
                await fetch_bootstrap('http://local/', 'thetoken', retries=3, retry_delay=0)
            assert sum(len(calls) for calls in mocked.requests.values()) == 3

    @pytest.mark.asyncio
    async def test_fetch_bootstrap_timeout(self):
        with aioresponses() as mocked:
            mocked.post('http://local/', timeout=True, repeat=True)
            with pytest.raises(BootstrapError):
                await fetch_bootstrap('http://local/', 'thetoken', retries=2, retry_delay=0)

    @pytest.mark.asyncio
    async def test_fetch_bootstrap_invalid_url(self):
        with pytest.raises(BootstrapError):
            await fetch_bootstrap('not an url', 'thetoken', retries=1, retry_delay=0)
