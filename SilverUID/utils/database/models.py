from typing import Optional

from sqlmodel import Field, col, select
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from gsuid_core.utils.database.base_models import Bind, with_read_session

UID_MIN_LEN = 6
UID_MAX_LEN = 15


def validate_silver_uid(raw_uid: str) -> tuple[bool, str]:
    """校验白银之城游戏 UID（兼容国服 100... / 国际服 360... 等纯数字 UID）。"""
    uid = raw_uid.strip()
    if not uid:
        return False, "UID 不能为空"
    if not uid.isdigit():
        return False, "UID 必须为纯数字"
    if not (UID_MIN_LEN <= len(uid) <= UID_MAX_LEN):
        return False, f"UID 长度应为 {UID_MIN_LEN}~{UID_MAX_LEN} 位纯数字"
    return True, uid


class SilverBind(Bind, table=True):
    __table_args__ = {"extend_existing": True}

    uid: Optional[str] = Field(default=None, title="白银之城UID")

    @classmethod
    @with_read_session
    async def count_bound_users(cls, session: AsyncSession) -> int:
        stmt = select(func.count()).select_from(cls).where(
            col(cls.uid).is_not(None),
            col(cls.uid) != "",
        )
        res = await session.execute(stmt)
        return int(res.scalar() or 0)
