from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.db_conf import get_db
from crud.auth import create_token, user_login, user_register
from schemas.auth import UserLogin, UserRegister
from utils.rate_limit import enforce_limit
from utils.response import success_response

router = APIRouter(prefix="/api/v1/auth")


def client_address(request):
    return request.client.host if request.client else "unknown"


@router.post("/register")
async def register(data: UserRegister, request: Request, db: AsyncSession = Depends(get_db)):
    await enforce_limit("register", client_address(request), 15, 3600)
    row = await user_register(data, db)
    return success_response(data={"user_id": row.id, "username": row.username, "email": row.email})


@router.post("/login")
async def login(data: UserLogin, request: Request, db: AsyncSession = Depends(get_db)):
    await enforce_limit("login_ip", client_address(request), 60, 900)
    await enforce_limit("login_account", data.username.casefold(), 15, 900)
    user = await user_login(data, db)
    if user is None:
        raise HTTPException(400, "用户名或密码错误")
    return success_response(data={"access_token": create_token(user.username, user.id), "token_type": "bearer"})
