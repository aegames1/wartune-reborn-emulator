"""Special Pack (TopToolsBar.showFirstPay / PlayerMsg.firstCharge).

Local rule: 500 lifetime recharged Balens across the account. The original
client reward list is FirstChargeItems.xml; female jobs use the same rewards
as the corresponding male jobs (ThaneInfoHelper.getJob).
"""

from __future__ import annotations

from ..domain.models import Mail, MailType
from ..domain.repositories import UnitOfWork
from ..protocol.messages import wartune_pb2 as pb
from . import mail as mailbox
from .session import GameSession

THRESHOLD = 500
JEWELS = {1: (1080215, 1080225), 2: (1080235, 1080245), 3: (1080255, 1080265)}


def goods(job: int) -> list[tuple[int, int]]:
    left, right = JEWELS[job if job <= 3 else job - 3]
    return [(-100, 600000), (208004, 2), (left, 1), (right, 1), (2030503, 2), (2040106, 8), (2127001, 100)]


async def refresh(s: GameSession, *, push: bool = True) -> None:
    """Check at login and on the existing 20008 clock heartbeat until eligible."""
    snap = s.snapshot
    if snap is None or s.first_charge:
        return
    c = snap.character
    if c.id is None or c.job not in range(1, 7):
        return
    now = s.ctx.clock.now()

    async def deliver(uow: UnitOfWork) -> tuple[bool, list[Mail]]:
        if await uow.accounts.lifetime_recharged(c.account_id) < THRESHOLD:
            return False, []
        if not await uow.accounts.claim_special_pack(c.account_id):
            return True, []
        attachments = goods(c.job)
        mails = []
        for part, start in enumerate(range(0, len(attachments), mailbox.MAX_ANNEXES), 1):
            letter = Mail(
                c.id or 0, now, f"Special Pack ({part}/2)",
                "Thank you for recharging 500 Balens! Here are your Special Pack rewards.",
                mail_type=MailType.SYSTEM, send_type=mailbox.SYSTEM_SENDER,
            )
            await mailbox.stage(uow, letter, attachments[start : start + mailbox.MAX_ANNEXES])
            mails.append(letter)
        return True, mails

    eligible, mails = await s.ctx.characters.write(deliver)
    if not eligible:
        return
    s.first_charge = True
    if push:
        for letter in mails:
            mailbox.notify(s.ctx.online, letter)
        # Partial PlayerMsg: do not reset other properties (especially cash).
        s.send(3, pb.PlayerMsg(firstCharge=True))
