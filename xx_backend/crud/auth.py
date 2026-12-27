import asyncio
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from config.db_conf import get_db
from config.env_conf import get_setting
from models.user import User, UserPreferences
from utils.security import get_hash_password, verify_password

SECRET_KEY = get_setting("JWT_SECRET_KEY", "JWT_SECRET_KEY")
ALGORITHM = "HS256"
bearer = HTTPBearer(auto_error=False)


def create_token(username, user_id):
    return jwt.encode(
        {"username": username, "id": user_id, "exp": datetime.now(timezone.utc) + timedelta(days=1)},
        SECRET_KEY, algorithm=ALGORITHM,
    )


async def get_current_user(auth: HTTPAuthorizationCredentials | None = Depends(bearer), db=Depends(get_db)):
    if auth is not None:
        try:
            claims = jwt.decode(auth.credentials, SECRET_KEY, algorithms=[ALGORITHM],
                                options={"require": ["exp"]})
            if type(claims.get("id")) is int and claims["id"] > 0:
                user_id = await db.scalar(select(User.id).where(
                    User.id == claims["id"], User.is_active.is_(True)
                ))
                if user_id is not None:
                    await db.rollback()
                    return claims
        except jwt.InvalidTokenError:
            pass
    raise HTTPException(401, "登录凭据已过期或无效", headers={"WWW-Authenticate": "Bearer"})


async def user_register(data, db):
    password = await asyncio.to_thread(get_hash_password, data.password)
    user = User(username=data.username, email=data.email, password_hash=password)
    user.preferences = UserPreferences()
    db.add(user)
    await db.commit()
    return user


async def user_login(data, db):
    user = await db.scalar(select(User).where(User.username == data.username, User.is_active.is_(True)))
    await db.commit()
    valid = await asyncio.to_thread(verify_password, data.password, user.password_hash if user else None)
    return user if valid and user is not None else None
