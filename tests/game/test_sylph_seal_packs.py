from pathlib import Path

import pytest

from tests.game.harness import logged_in
from tests.game.test_shop import me
from wartune_server.domain.models import Item
from wartune_server.game import bag
from wartune_server.protocol.messages import wartune_pb2 as pb


@pytest.mark.parametrize(("container", "seal", "pet_id"), [
    (2060404, 3062001, 102101),
    (2060405, 3064001, 104101),
    (2060406, 3061001, 101101),
    (2060408, 3063001, 103101),
])
async def test_elemental_seal_container(tmp_path: Path, container: int, seal: int, pet_id: int) -> None:
    async with logged_in(tmp_path, novice=45000) as g:
        snap = me(g)
        snap.character.grades = 50
        item = Item(g.user_id, container, pos=10, count=2)
        snap.items.append(item)
        await g.server.services.characters.save(item)
        before = bag.count_of(snap, seal)
        g.client.send(5006, pb.ItemUseMsg(pos=10, count=2, bagType=1))
        await g.idle()
        assert bag.count_of(snap, container) == 0
        assert bag.count_of(snap, seal) == before + 2
        reward = next(i for i in snap.items if i.template_id == seal)
        g.client.send(5006, pb.ItemUseMsg(pos=reward.pos, count=1, bagType=1))
        await g.until(4540)
        assert bag.count_of(snap, seal) == before + 1
        assert any(p.template_id == pet_id for p in snap.pets)


async def test_arcane_sylph_chest(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=45000) as g:
        snap = me(g)
        snap.character.grades = 50
        item = Item(g.user_id, 2060402, pos=10, count=1)
        snap.items.append(item)
        await g.server.services.characters.save(item)
        expected = {3062003: 1, 3064003: 1, 3066004: 1, 208023: 15}
        before = {tid: bag.count_of(snap, tid) for tid in expected}
        g.client.send(5006, pb.ItemUseMsg(pos=10, count=1, bagType=1))
        await g.idle()
        assert bag.count_of(snap, 2060402) == 0
        for tid, count in expected.items():
            assert bag.count_of(snap, tid) == before[tid] + count
