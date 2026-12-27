import logging

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

logger = logging.getLogger(__name__)


def error_response(code, message, headers=None):
    return JSONResponse(status_code=code, content={"code": code, "message": message, "data": None},
                        headers=headers)


async def http_exception_handler(request: Request, exc: HTTPException):
    return error_response(exc.status_code, exc.detail, exc.headers)


async def integrity_error_handler(request: Request, exc: IntegrityError):
    return error_response(409, "数据与现有记录冲突，请检查后重试")


async def sqlalchemy_error_handler(request: Request, exc: SQLAlchemyError):
    logger.error("database_error method=%s type=%s", request.method, type(exc).__name__)
    return error_response(503, "数据库操作失败，请稍后重试")


async def general_exception_handler(request: Request, exc: Exception):
    logger.error("request_error method=%s type=%s", request.method, type(exc).__name__)
    return error_response(500, "服务器内部错误")
