import asyncio
import logging
import os

import aiohttp
from PIL import Image
from py_yt import VideosSearch

import config

logging.basicConfig(level=logging.INFO)

_thumb_session: aiohttp.ClientSession | None = None
_thumb_session_loop: asyncio.AbstractEventLoop | None = None


async def _get_thumb_session() -> aiohttp.ClientSession:
    global _thumb_session, _thumb_session_loop
    loop = asyncio.get_running_loop()
    if (
        _thumb_session is None
        or _thumb_session.closed
        or _thumb_session_loop is not loop
    ):
        connector = aiohttp.TCPConnector(
            limit=50,
            ttl_dns_cache=300,
            keepalive_timeout=60,
            enable_cleanup_closed=True,
        )
        _thumb_session = aiohttp.ClientSession(connector=connector)
        _thumb_session_loop = loop
    return _thumb_session


def changeImageSize(maxWidth, maxHeight, image):
    widthRatio = maxWidth / image.size[0]
    heightRatio = maxHeight / image.size[1]
    newWidth = int(widthRatio * image.size[0])
    newHeight = int(heightRatio * image.size[1])
    return image.resize((newWidth, newHeight))


def _process_thumb(raw_path: str, out_path: str):
    with Image.open(raw_path) as youtube:
        background = changeImageSize(1280, 720, youtube).convert("RGB")
        background.save(out_path)
    if os.path.exists(raw_path):
        try:
            os.remove(raw_path)
        except Exception:
            pass


async def gen_thumb(videoid: str, thumb_url: str | None = None):
    if not videoid or str(videoid).strip().lower() in ("none", "", "null"):
        return config.STREAM_IMG_URL
    try:
        os.makedirs("cache", exist_ok=True)
        background_path = f"cache/{videoid}_v4.png"
        if os.path.isfile(background_path) and os.path.getsize(background_path) > 0:
            return background_path

        session = await _get_thumb_session()
        img_bytes = None

        candidate_urls = []
        if thumb_url:
            candidate_urls.append(thumb_url)
        candidate_urls.extend([
            f"https://i.ytimg.com/vi/{videoid}/hq720.jpg",
            f"https://i.ytimg.com/vi/{videoid}/hqdefault.jpg",
        ])

        for url in candidate_urls:
            try:
                async with session.get(
                    url, timeout=aiohttp.ClientTimeout(total=5)
                ) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        if data:
                            img_bytes = data
                            break
            except Exception:
                continue

        if img_bytes is None:
            try:
                results = VideosSearch(f"https://www.youtube.com/watch?v={videoid}", limit=1)
                res_data = await results.next()
                if res_data and res_data.get("result"):
                    thumbnail_data = res_data["result"][0].get("thumbnails")
                    if thumbnail_data:
                        fallback_url = thumbnail_data[0]["url"].split("?")[0]
                        async with session.get(
                            fallback_url, timeout=aiohttp.ClientTimeout(total=6)
                        ) as resp:
                            if resp.status == 200:
                                img_bytes = await resp.read()
            except Exception:
                pass

        if not img_bytes:
            return config.STREAM_IMG_URL

        filepath = f"cache/thumb{videoid}.png"
        with open(filepath, "wb") as f:
            f.write(img_bytes)

        await asyncio.get_running_loop().run_in_executor(
            None, _process_thumb, filepath, background_path
        )
        if os.path.isfile(background_path) and os.path.getsize(background_path) > 0:
            return background_path
        return config.STREAM_IMG_URL

    except Exception as e:
        logging.error(f"Error generating thumbnail for video {videoid}: {e}")
        return config.STREAM_IMG_URL
