#!/usr/bin/env python
"""Focused validation for live market provider fallback."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from server import app


async def test_fallback():
    """Verify provider fallback and explicit all-provider failure."""
    original_providers = app.LIVE_MARKET_PROVIDERS

    async def fail(session, assets):
        raise RuntimeError("test failure")

    async def succeed(session, assets):
        return {asset: 123.45 for asset in assets}

    try:
        app.LIVE_MARKET_PROVIDERS = (
            ('Primary', fail),
            ('Fallback', succeed),
        )
        prices = await app.fetch_live_prices(['A'])
        assert prices == {'A': 123.45}

        app.LIVE_MARKET_PROVIDERS = (
            ('Primary', fail),
            ('Fallback', fail),
        )
        try:
            await app.fetch_live_prices(['A'])
        except RuntimeError as exc:
            message = str(exc)
            assert 'all providers failed' in message
            assert 'Primary: test failure' in message
            assert 'Fallback: test failure' in message
        else:
            raise AssertionError("all-provider failure did not raise")
    finally:
        app.LIVE_MARKET_PROVIDERS = original_providers


async def test_live_endpoint():
    """Verify the configured provider chain returns valid live prices."""
    prices = await app.fetch_live_prices(['A', 'B', 'C', 'D'])
    assert set(prices) == {'A', 'B', 'C', 'D'}
    assert all(value > 0 for value in prices.values())
    print("Live prices:", prices)


async def main():
    await test_fallback()
    await test_live_endpoint()
    print("Live market validation passed.")


if __name__ == '__main__':
    asyncio.run(main())
