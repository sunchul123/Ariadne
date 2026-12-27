import logging
from hashlib import sha256
from time import time

from fastapi import HTTPException
from redis.exceptions import RedisError

from config.cache_conf import redis_client

logger = logging.getLogger(__name__)
_INCREMENT = """
local value = redis.call('INCR', KEYS[1])
if value == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return value
"""

async def enforce_limit(scope, identity, count, seconds):
    bucket = int(time()) // seconds
    key = f"limit:{scope}:{sha256(identity.encode()).hexdigest()}:{bucket}"
    try:
        value = await redis_client.eval(_INCREMENT, 1, key, seconds)
    except RedisError as exc:
        logger.warning("rate_limit_unavailable scope=%s type=%s", scope, type(exc).__name__)
        raise HTTPException(503, "请求暂时无法受理，请稍后重试") from exc
    if value > count:
        raise HTTPException(429, "请求过于频繁，请稍后重试",
                            headers={"Retry-After": str(seconds - int(time()) % seconds)})
