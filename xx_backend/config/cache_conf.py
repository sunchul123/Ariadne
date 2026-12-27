import json
from config.db_conf import local_db

from redis.asyncio import Redis

from config.env_conf import get_setting

class LocalCache:
    def __init__(self):
        self.buckets = {}

    async def get(self, key):
        return None

    async def ping(self):
        return True

    async def aclose(self):
        self.buckets.clear()

    async def eval(self, script, keys, key, seconds):
        from time import monotonic
        now = monotonic()
        self.buckets = {k:v for k,v in self.buckets.items() if v[1] > now}
        count, expiry = self.buckets.get(key, (0, now + seconds))
        self.buckets[key] = count + 1, expiry
        return count + 1


redis_client = LocalCache() if local_db else Redis.from_url(
    get_setting("REDIS_URL", "REDIS_URL", required=False) or "redis://127.0.0.1:6379/0",
    decode_responses=True, protocol=2, socket_connect_timeout=2, socket_timeout=2,
)


async def get_json_cache(key):
    value = await redis_client.get(key)
    return json.loads(value) if value else None
