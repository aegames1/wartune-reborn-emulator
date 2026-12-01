import json
from pathlib import Path

import pytest

from wartune_server.game import container_rewards


def test_container_catalog_coverage_and_reported_items() -> None:
    path = (
        Path(__file__).parents[2]
        / "src/wartune_server/persistence/migrations/versions/0164_container_rewards.json"
    )
    audit = json.loads(path.read_text(encoding="utf-8"))
    catalog, delegated, unresolved = (audit[k] for k in ("catalog", "delegated", "unresolved"))
    assert len(catalog) + len(delegated) + len(unresolved) == 561
    assert not (catalog.keys() & delegated.keys())
    assert not (catalog.keys() & unresolved.keys())
    assert not (delegated.keys() & unresolved.keys())
    assert (len(catalog), len(delegated), len(unresolved)) == (330, 12, 219)

    for tid, expected in [
        ("2060407", {208014: 200}),
        ("2060064", {2129500: 10}),
        ("2060488", {3250101: 6, 3260101: 6}),
    ]:
        assert container_rewards.roll(catalog[tid], 2, lambda _: True) == expected

    got = container_rewards.roll(catalog["2060487"], 50, lambda _: True)
    assert got is not None and sum(got.values()) == 50
    assert set(got) <= {3290101, 3290201, 3290301, 3290401, 3290501}
    buckets: dict[str, dict[str, object]] = {}
    for tid, definition in catalog.items():
        buckets.setdefault(container_rewards.key(int(tid)), {})[tid] = definition
        assert container_rewards.roll(definition, 1, lambda t: t != int(tid)) is not None
    assert all(len(json.dumps(v, separators=(',', ':')).encode('utf-8')) <= 65535 for v in buckets.values())


def test_mixed_rewards_and_ranges(monkeypatch: pytest.MonkeyPatch) -> None:
    definition = {
        "fixed": [[1, 2, 2], [2, 1, 3]],
        "pools": [
            {"chance": [1, 1], "options": [[3, 1, 1, 1], [4, 1, 1, 1]]},
            {"chance": [0, 1], "options": [[5, 1, 1, 1]]},
        ],
    }
    monkeypatch.setattr(container_rewards.random, "randint", lambda _a, b: b)
    monkeypatch.setattr(container_rewards.random, "choices", lambda options, **_: [options[0]])
    assert container_rewards.roll(definition, 3, lambda _: True) == {1: 6, 2: 9, 3: 3}
    # Even an option that would not be rolled must refer to a valid item.
    assert container_rewards.roll(definition, 3, lambda t: t != 4) is None


@pytest.mark.parametrize("entry", [[1, 0, 1], [1, 2, 1], [1, 1, "2"], [1, 1]])
def test_invalid_catalog_entries(entry: list[object]) -> None:
    assert container_rewards.roll({"fixed": [entry], "pools": []}, 1, lambda _: True) is None


def test_tank_chest_reward_options(monkeypatch: pytest.MonkeyPatch) -> None:
    path = (
        Path(__file__).parents[2]
        / "src/wartune_server/persistence/migrations/versions/0177_tank_chests.json"
    )
    catalog = json.loads(path.read_text(encoding="utf-8"))
    for tid, expected in (
        ("2131009", [(3020008, 1), (3020009, 1), *[(3020010, n) for n in range(10, 16)]]),
        ("2131010", [(3020010, n) for n in range(5, 10)]),
    ):
        definition = catalog[tid]
        assert definition["fixed"] == []
        assert definition["pools"][0]["options"] == [[item, n, n, 1] for item, n in expected]
        for index, (item, n) in enumerate(expected):
            monkeypatch.setattr(container_rewards.random, "choices", lambda options, **_: [options[index]])
            assert container_rewards.roll(definition, 3, lambda _: True) == {item: 3 * n}
    assert catalog["2131009"]["unbound"] == [3020008, 3020009]
    assert not catalog["2131010"].get("unbound")
    invalid = dict(catalog["2131009"], unbound=[-400])
    assert container_rewards.roll(invalid, 1, lambda _: True) is None


async def test_tank_chests_open_and_preserve_binding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.game.harness import logged_in
    from tests.game.test_shop import me
    from wartune_server.domain.models import Item
    from wartune_server.protocol.messages import wartune_pb2 as pb

    async with logged_in(tmp_path, novice=19000) as g:
        snap = me(g)
        snap.character.grades = 35
        victory = Item(g.user_id, 2131009, pos=10, count=2)
        failure = Item(g.user_id, 2131010, pos=11, count=1)
        bound = Item(g.user_id, 3020008, pos=12, count=1, is_binds=True)
        snap.items.extend((victory, failure, bound))
        await g.server.services.characters.save(victory, failure, bound)
        monkeypatch.setattr(container_rewards.random, "choices", lambda options, **_: [options[0]])

        g.client.send(5006, pb.ItemUseMsg(pos=10, count=2, bagType=1))
        await g.idle()
        assert not any(i.template_id == 2131009 for i in snap.items)
        assert sorted((i.is_binds, i.count) for i in snap.items if i.template_id == 3020008) == [
            (False, 2), (True, 1)
        ]

        g.client.send(5006, pb.ItemUseMsg(pos=11, count=1, bagType=1))
        await g.idle()
        assert not any(i.template_id == 2131010 for i in snap.items)
        assert sum(i.count for i in snap.items if i.template_id == 3020010 and i.is_binds) == 5
        saved = await g.server.services.characters.snapshot(g.user_id)
        assert saved is not None
        assert sorted((i.is_binds, i.count) for i in saved.items if i.template_id == 3020008) == [
            (False, 2), (True, 1)
        ]
