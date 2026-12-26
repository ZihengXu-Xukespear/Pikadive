import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from arena_run import execute


def test_safe_digit_entry_under_existing_key_allowlist():
    page = MagicMock()
    page.keyboard.type = AsyncMock()
    asyncio.run(execute(page, 'type "1"'))
    page.keyboard.type.assert_awaited_once_with("1")
    for bad in ['type "11"', 'type "run"', 'type "ctrl+r"']:
        with pytest.raises(ValueError):
            asyncio.run(execute(page, bad))


def test_isolated_cell_entry():
    page = MagicMock()
    page.keyboard.type = AsyncMock()
    asyncio.run(execute(page, 'type "=SUM(A1:B4)"', allow_text=True))
    page.keyboard.type.assert_awaited_once_with("=SUM(A1:B4)")
    with pytest.raises(ValueError):
        asyncio.run(execute(page, 'type "=WEBSERVICE(A1)"', allow_text=True))
