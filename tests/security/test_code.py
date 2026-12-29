"""The code."""
# ruff: noqa: F401 - fixtures are imported by name

import asyncio

import pytest

from custom_components.house_lookout.code import Code, CodeError, CodeWait, async_forget_code
from tests.security.conftest_c import mock_bluetooth_adapters

KEY = "house_lookout.code"


@pytest.fixture
async def code(hass, freezer):
    code = Code(hass)
    await code.async_load()
    await code.async_set("2468")
    return code


@pytest.mark.parametrize("bad", ["123", "123456789", "12a4", "", None, 1234, "١٢٣٤", "1234\n"])
async def test_only_4_to_8_numbers(hass, bad):
    code = Code(hass)
    with pytest.raises(CodeError, match="4 to 8 numbers"):
        await code.async_set(bad)
    assert not code.is_set


async def test_right_wrong_and_loaded_again(hass, code, hass_storage, caplog):
    assert await code.async_check("a", "2468")
    assert not await code.async_check("a", "2469")
    assert not await code.async_check("a", 2468)
    again = Code(hass)
    await again.async_load()
    assert again.is_set and await again.async_check("a", "2468")
    assert "2468" not in str(hass_storage[KEY]["data"]) and "2468" not in caplog.text


async def test_no_code_opens_nothing(hass):
    code = Code(hass)
    await code.async_load()
    assert not code.is_set and not await code.async_check("a", "")


async def test_a_damaged_file_opens_nothing(hass, hass_storage, caplog):
    hass_storage[KEY] = {"version": 1, "minor_version": 1, "key": KEY, "data": {"salt": "zz"}}
    code = Code(hass)
    await code.async_load()
    assert not code.is_set and "can't be used" in caplog.text


async def test_waits_grow_for_that_account_only(code, freezer):
    for _ in range(5):
        assert not await code.async_check("tablet", "0000")
    for seconds in (5, 10, 20, 40, 60, 60):
        with pytest.raises(CodeWait) as err:
            await code.async_check("tablet", "2468")
        assert err.value.seconds == seconds
        assert f"Try again in {seconds} seconds" in str(err.value)
        freezer.tick(seconds + 0.1)
        assert not await code.async_check("tablet", "0000")
    assert await code.async_check("sam", "2468")
    freezer.tick(60.1)
    assert await code.async_check("tablet", "2468")
    assert not await code.async_check("tablet", "0000")  # Counting starts again.
    assert await code.async_check("tablet", "2468")


async def test_many_at_once_gain_nothing(code):
    tries = [code.async_check("a", f"{number:04}") for number in range(20)]
    results = await asyncio.gather(*tries, return_exceptions=True)
    assert results.count(False) == 5
    assert sum(isinstance(result, CodeWait) for result in results) == 15


async def test_old_slips_are_forgotten(code, freezer):
    for _ in range(4):
        await code.async_check("a", "0000")
    freezer.tick(700)
    for _ in range(4):
        await code.async_check("a", "0000")
    assert await code.async_check("a", "2468")


async def test_forget(hass, code):
    await async_forget_code(hass)
    again = Code(hass)
    await again.async_load()
    assert not again.is_set
