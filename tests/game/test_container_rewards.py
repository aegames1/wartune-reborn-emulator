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
