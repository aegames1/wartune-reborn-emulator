from __future__ import annotations

import secrets
import shutil
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from wartune_server.domain import gameday
from wartune_server.domain.models import Account, GameServer, PlayTicket
from wartune_server.persistence.database import Database
from wartune_server.persistence.repositories import SqlAlchemyUnitOfWork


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


@pytest.fixture(scope="session")
async def migrated_database(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Run the real migrations once per test session (once per xdist worker)."""
    directory = tmp_path_factory.mktemp("database-template")
    source = directory / "migrated.db"
    db = Database(f"sqlite+aiosqlite:///{source}")
    try:
        await db.migrate()
    finally:
        await db.dispose()

    # SQLite's backup API includes committed WAL contents in a standalone file.
    # Close both connections explicitly so Windows can release the file handles.
    snapshot = directory / "snapshot.db"
    with closing(sqlite3.connect(source)) as original, closing(sqlite3.connect(snapshot)) as destination:
        original.backup(destination)
        destination.execute("PRAGMA journal_mode=DELETE")
    return snapshot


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
