"""Title selection must agree with the fresh authoritative title list."""
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest

from wartune_server.game.handlers import events, shop
from wartune_server.game.session import GameSession
from wartune_server.protocol.messages import wartune_pb2 as pb


@pytest.mark.parametrize(
    "current,requested,eligible,look,expected,refused",
    [
        (0, 1, True, False, 1, False),
        (1, 1, True, False, 1, False),
        (0, 0, False, False, 0, False),
        (1, 0, True, False, 0, False),
        (0, 1, False, False, 0, True),
        (1, 1, False, False, 0, True),
        (1, 0, False, True, 0, False),
        (1, 0, True, True, 1, False),
    ],
)
async def test_appell_exchange(
    monkeypatch: pytest.MonkeyPatch, current: int, requested: int, eligible: bool,
    look: bool, expected: int, refused: bool,
) -> None:
    listed = pb.AppellsMsg()
    listed.appells.add(appellId=1, isGet=eligible, value="1" if eligible else "2")
    refresh = AsyncMock()
    monkeypatch.setattr(events, "title_ranks", refresh)
    monkeypatch.setattr(events, "titles_msg", Mock(return_value=listed))
    player, army, send = Mock(), Mock(), Mock()
    monkeypatch.setattr(shop, "_player", player)
    monkeypatch.setattr(shop, "_army", army)
    monkeypatch.setattr(shop, "send", send)
    character = SimpleNamespace(appell_id=current, grades=30)
    save, logger = AsyncMock(), Mock()
    s = cast(GameSession, SimpleNamespace(
        snapshot=SimpleNamespace(character=character),
        ctx=SimpleNamespace(characters=SimpleNamespace(save=save)),
        log=logger,
    ))
    await shop.appell_exchange(s, pb.AppellExchangeMsg(appellId=requested, look=look))
    refresh.assert_awaited_once_with(s, force=True)
    assert character.appell_id == expected
    assert logger.info.called == refused
    assert save.await_count == int(current != expected)
    send.assert_called_once_with(s, shop.S_APPELLS, listed)
    assert player.called == army.called == (not look or current != expected)
