from __future__ import annotations

import gc
import json
import os
import secrets
import shutil
import sqlite3
from collections import Counter
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from typing import Any

import pytest

from wartune_server.domain import gameday
from wartune_server.domain.models import Account, GameServer, PlayTicket
from wartune_server.persistence import database as database_module
from wartune_server.persistence.database import Database
from wartune_server.persistence.repositories import SqlAlchemyUnitOfWork
from wartune_server.templates import store as template_store
from wartune_server.templates.repository import GameTemplates


@pytest.fixture(autouse=True)
def game_timezone() -> None:
    """Fuso dos testes = padrão do servidor (UTC)."""
    gameday.set_timezone("UTC")


@pytest.fixture(autouse=True)
def fixed_target(monkeypatch: pytest.MonkeyPatch) -> None:
    """O banco (0130) sorteia o alvo único (``battle_formula.target_random``); os testes de luta contam com o de
    menor livingId. Quem testa o sorteio troca o ``formula`` depois de criar a luta (test_parciais_b)."""
    from wartune_server.game import battle

    init = battle.Battle.__init__

    def fixed(self: battle.Battle, *args: Any, **kwargs: Any) -> None:
        init(self, *args, **kwargs)
        self.formula["target_random"] = 0.0

    monkeypatch.setattr(battle.Battle, "__init__", fixed)


_snapshot_dir: Path | None = None
_game_templates: GameTemplates | None = None
_prepared_paths: set[Path] = set()


@pytest.fixture(scope="session", autouse=True)
def test_database_environment(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Separate schema-only test databases from actual template-backed game databases."""
    global _snapshot_dir, _game_templates
    _snapshot_dir = tmp_path_factory.mktemp("database-template")
    original = database_module._alembic

    def test_alembic(connection):
        config = original(connection)
        config.attributes["allow_empty_test_templates"] = True
        return config

    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(database_module, "_alembic", test_alembic)
            yield
    finally:
        _snapshot_dir = None
        _game_templates = None
        _prepared_paths.clear()


async def _snapshot(templates_file: Path | None = None) -> Path:
    assert _snapshot_dir is not None
    kind = "game" if templates_file is not None else "schema"
    snapshot = _snapshot_dir / f"{kind}.db"
    if snapshot.exists():
        return snapshot
    source = _snapshot_dir / f"{kind}-build.db"
    db = Database(f"sqlite+aiosqlite:///{source}")
    try:
        if templates_file is not None:
            # Reconstruction migrations require the imported Flash templates.
            async with db.engine.begin() as conn:
                await conn.run_sync(lambda c: database_module._upgrade(c, "0165"))
            await db.dispose()
            await template_store.import_xml(db.engine, templates_file.read_bytes(), str(templates_file))
        await db.migrate()
    finally:
        await db.dispose()

    pending = snapshot.with_suffix(".pending")
    with closing(sqlite3.connect(source)) as original, closing(sqlite3.connect(pending)) as destination:
        original.backup(destination)
        destination.execute("PRAGMA journal_mode=DELETE")
    pending.replace(snapshot)
    return snapshot


async def prepare_game_database(path: Path, templates_file: Path) -> None:
    """Seed only fresh game databases; restarting a server keeps its existing state."""
    global _game_templates
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        snapshot = await _snapshot(templates_file)
        shutil.copyfile(snapshot, path)
        if _game_templates is None:
            db = Database(f"sqlite+aiosqlite:///{snapshot}")
            try:
                _game_templates = (await template_store.load(db.engine)).with_historical_titles()
            finally:
                await db.dispose()
        _prepared_paths.add(path.resolve())


@pytest.fixture(autouse=True)
def release_test_resources() -> Iterator[None]:
    yield
    # Drop database path bookkeeping and collect server/connection reference cycles.
    _prepared_paths.clear()
    gc.collect()


async def prepared_game_templates(path: Path) -> GameTemplates | None:
    if path.resolve() not in _prepared_paths or _game_templates is None:
        return None
    # Share immutable row dictionaries, not the mutable category lists or indexes.
    return _game_templates.fork()


@pytest.fixture
async def migrated_database() -> Path:
    return await _snapshot()


@pytest.fixture
async def database(tmp_path: Path, migrated_database: Path) -> AsyncIterator[Database]:
    path = tmp_path / "test.db"
    shutil.copyfile(migrated_database, path)
    db = Database(f"sqlite+aiosqlite:///{path}")
    try:
        async with SqlAlchemyUnitOfWork(db.sessions) as uow:
            await uow.servers.upsert(
                GameServer(1, "S1 - Teste", "local_0001", "127.0.0.1", 8080, 5000, datetime.now(UTC))
            )
            await uow.commit()
        yield db
    finally:
        await db.dispose()


@pytest.fixture
def uow_factory(database: Database) -> Callable[[], SqlAlchemyUnitOfWork]:
    return lambda: SqlAlchemyUnitOfWork(database.sessions)


# Opt-in memory diagnostics. Write directly to disk, not pytest's capture buffers.
@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None):
    path = os.environ.get("WARTUNE_TEST_MEMORY_LOG")
    if not path:
        return (yield)
    import psutil

    process = psutil.Process()
    started = perf_counter()

    def record(phase: str, *, census: bool = False) -> None:
        info = process.memory_info()
        entry = {
            "test": item.nodeid,
            "phase": phase,
            "elapsed_s": round(perf_counter() - started, 3),
            "private_mib": round(getattr(info, "private", info.rss) / 1024**2, 2),
            "rss_mib": round(info.rss / 1024**2, 2),
            "threads": process.num_threads(),
        }
        if census:
            # Count only types, never retain objects or their referents.
            objects = gc.get_objects()
            counts = Counter(
                f"{type(obj).__module__}.{type(obj).__name__}"
                for obj in objects
                if type(obj).__module__.startswith(("wartune_server", "sqlalchemy", "aiosqlite", "alembic", "_pytest"))
            )
            del objects
            entry["objects"] = dict(counts.most_common(35))
            entry["key_objects"] = {
                name: counts[name] for name in (
                    "wartune_server.templates.repository.GameTemplates",
                    "wartune_server.domain.world.World",
                    "wartune_server.game.session.GameContext",
                    "wartune_server.game.session.GameSession",
                    "wartune_server.persistence.database.Database",
                    "wartune_server.app.GameServerApp",
                    "wartune_server.game.battle.Battle",
                    "sqlalchemy.ext.asyncio.engine.AsyncEngine",
                    "aiosqlite.core.Connection",
                )
            }
            entry["gc_generation_counts"] = gc.get_count()
        with open(path, "a", encoding="utf-8") as log:
            log.write(json.dumps(entry) + "\n")

    record("start")
    try:
        return (yield)
    finally:
        gc.collect()
        record("end", census=True)


class Portal:
    """Faz o papel do portal PHP: grava contas e tickets direto no banco."""

    def __init__(self, uow_factory: Callable[[], SqlAlchemyUnitOfWork]) -> None:
        self._uow = uow_factory

    async def account(self, username: str) -> Account:
        async with self._uow() as uow:
            account = await uow.accounts.add(Account(username, "$2y$10$hash-do-php", datetime.now(UTC)))
            await uow.commit()
            return account

    async def ticket(self, account_id: int, server_id: int = 1, now: datetime | None = None, ttl: int = 300) -> str:
        now = now or datetime.now(UTC)
        async with self._uow() as uow:
            ticket = await uow.tickets.add(
                PlayTicket(secrets.token_urlsafe(24), account_id, server_id, now, now + timedelta(seconds=ttl))
            )
            await uow.commit()
            return ticket.token


@pytest.fixture
def portal(uow_factory: Callable[[], SqlAlchemyUnitOfWork]) -> Portal:
    return Portal(uow_factory)
