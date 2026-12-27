from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from config.db_conf import get_db
from crud.auth import get_current_user
from crud.checkin import checkin_today, checkin_stats
from utils.response import success_response

router = APIRouter(prefix="/api/v1/checkins")


@router.post("")
async def create_checkin(current_user=Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)):
    """
    打今天卡。

    幂等：同一天重复打卡不报错，返回 already=true（连同最新统计一起），
    前端据此把文案换成「今天已经打过啦」。
    """
    if current_user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="未认证")

    data = await checkin_today(current_user.get("id"), db)
    return success_response(data=data)


@router.get("/stats")
async def get_checkin_stats(current_user=Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)):
    """
    打卡统计：{ total_days 累计天数, streak_days 连续天数, checked_today 今天是否已打 }。
    首页打卡卡片和进度页的「打卡天数」统计项都调这一个接口。
    """
    if current_user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="未认证")

    data = await checkin_stats(current_user.get("id"), db)
    return success_response(data=data)
