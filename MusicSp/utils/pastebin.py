import aiohttp

BASE = "https://batbin.me/"


async def post(url: str, *args, **kwargs):
    async with aiohttp.ClientSession() as session:
        async with session.post(url, timeout=aiohttp.ClientTimeout(total=10), *args, **kwargs) as resp:
            try:
                data = await resp.json()
            except Exception:
                data = await resp.text()
        return data


async def DevSpBin(text):
    try:
        resp = await post(f"{BASE}api/v2/paste", data=text)
        if not isinstance(resp, dict) or not resp.get("success"):
            return BASE
        return BASE + resp["message"]
    except Exception:
        return BASE
