import asyncio
import os
import re
import time
import uuid
from typing import Union
from urllib.parse import parse_qs, urlparse

import aiohttp
import yt_dlp
from pyrogram.enums import MessageEntityType
from pyrogram.types import Message
from py_yt import Playlist, VideosSearch

import config

API_URL = config.API_URL or os.environ.get("MusicSp_API_URL", "https://apisparrow.site")
if API_URL:
    API_URL = API_URL.rstrip("/")
API_KEY = config.API_KEY or os.environ.get("MusicSp_API_KEY", None)

DOWNLOAD_DIR = "downloads"

_http_session: aiohttp.ClientSession | None = None
_http_session_loop: asyncio.AbstractEventLoop | None = None
_inflight_downloads: dict[tuple[str, str], asyncio.Task] = {}
_track_cache: dict[str, tuple[float, dict, str]] = {}
_TRACK_CACHE_TTL = 1800  # 30 minutes
_TRACK_CACHE_MAX = 500


async def _get_http_session() -> aiohttp.ClientSession:
    global _http_session, _http_session_loop
    loop = asyncio.get_running_loop()
    if (
        _http_session is None
        or _http_session.closed
        or _http_session_loop is not loop
    ):
        connector = aiohttp.TCPConnector(
            limit=100,
            limit_per_host=50,
            ttl_dns_cache=300,
            keepalive_timeout=60,
            enable_cleanup_closed=True,
        )
        _http_session = aiohttp.ClientSession(connector=connector)
        _http_session_loop = loop
    return _http_session


def time_to_seconds(time_str):
    stringt = str(time_str)
    return sum(int(x) * 60 ** i for i, x in enumerate(reversed(stringt.split(":"))))


def _extract_video_id(link: str) -> str:
    if not link:
        return ""
    link = str(link).strip()
    if "://" not in link and "/" not in link and "?" not in link:
        return link.split("&")[0]
    try:
        parsed = urlparse(link)
        host = (parsed.netloc or "").lower()
        path_parts = [p for p in (parsed.path or "").split("/") if p]
        if "youtu.be" in host and path_parts:
            return path_parts[0]
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            return qs["v"][0]
        if len(path_parts) >= 2 and path_parts[0] in ("shorts", "live", "embed", "v"):
            return path_parts[1]
    except Exception:
        pass
    if "v=" in link:
        return link.split("v=")[-1].split("&")[0].split("?")[0]
    return link.split("?")[0].split("&")[0].rstrip("/").split("/")[-1]


def _normalize_yt_link(link: str) -> str:
    if "&" in link and "v=" in link:
        return link.split("&")[0]
    if "youtu.be/" in link and "?" in link:
        return link.split("?")[0]
    return link


async def _api_download(video_id: str, media_type: str, file_path: str, timeout_sec: int) -> str | None:
    if not API_URL:
        return None

    params = {"url": video_id, "type": media_type}
    if API_KEY:
        params["api_key"] = API_KEY

    tmp_path = f"{file_path}.{uuid.uuid4().hex[:8]}.part"
    try:
        session = await _get_http_session()
        async with session.get(
            f"{API_URL}/download",
            params=params,
            timeout=aiohttp.ClientTimeout(total=timeout_sec),
        ) as resp:
            if resp.status != 200:
                return None

            content_type = (resp.headers.get("Content-Type") or "").lower()
            if "application/json" in content_type:
                data = await resp.json(content_type=None)
                direct_url = None
                if isinstance(data, dict):
                    direct_url = (
                        data.get("url")
                        or data.get("link")
                        or data.get("download_url")
                        or data.get("stream_url")
                        or (data.get("data") or {}).get("url")
                    )
                if not direct_url:
                    return None
                async with session.get(
                    direct_url,
                    timeout=aiohttp.ClientTimeout(total=timeout_sec),
                ) as media_resp:
                    if media_resp.status != 200:
                        return None
                    with open(tmp_path, "wb") as f:
                        async for chunk in media_resp.content.iter_chunked(262144):
                            f.write(chunk)
            else:
                with open(tmp_path, "wb") as f:
                    async for chunk in resp.content.iter_chunked(262144):
                        f.write(chunk)

        if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
            os.replace(tmp_path, file_path)
            return file_path
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        return None
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        return None


async def _dedup_download(video_id: str, media_type: str, ext: str, timeout_sec: int) -> str | None:
    if not video_id or len(video_id) < 3:
        return None

    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    file_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.{ext}")
    if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
        return file_path

    key = (video_id, media_type)
    existing = _inflight_downloads.get(key)
    if existing is not None and not existing.done():
        return await asyncio.shield(existing)

    task = asyncio.create_task(_api_download(video_id, media_type, file_path, timeout_sec))
    _inflight_downloads[key] = task
    try:
        return await asyncio.shield(task)
    finally:
        if _inflight_downloads.get(key) is task and task.done():
            _inflight_downloads.pop(key, None)


async def download_song(link: str) -> str | None:
    video_id = _extract_video_id(link)
    return await _dedup_download(video_id, "audio", "mp3", 180)


async def download_video(link: str) -> str | None:
    video_id = _extract_video_id(link)
    return await _dedup_download(video_id, "video", "mp4", 300)


class YouTubeAPI:
    def __init__(self):
        self.base = "https://www.youtube.com/watch?v="
        self.regex = r"(?:youtube\.com|youtu\.be)"
        self.status = "https://www.youtube.com/oembed?url="
        self.listbase = "https://youtube.com/playlist?list="
        self.reg = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")

    async def exists(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        return bool(re.search(self.regex, link))

    async def url(self, message_1: Message) -> Union[str, None]:
        messages = [message_1]
        if message_1.reply_to_message:
            messages.append(message_1.reply_to_message)
        for message in messages:
            if message.entities:
                for entity in message.entities:
                    if entity.type == MessageEntityType.URL:
                        text = message.text or message.caption
                        return text[entity.offset : entity.offset + entity.length]
            elif message.caption_entities:
                for entity in message.caption_entities:
                    if entity.type == MessageEntityType.TEXT_LINK:
                        return entity.url
        return None

    async def details(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        link = _normalize_yt_link(link)
        cached = _track_cache.get(link)
        if cached and (time.monotonic() - cached[0]) < _TRACK_CACHE_TTL:
            det, vid = cached[1], cached[2]
            dur_min = det.get("duration_min", "0:00")
            dur_sec = int(time_to_seconds(dur_min)) if dur_min else 0
            return det.get("title", ""), dur_min, dur_sec, det.get("thumb", ""), vid

        results = VideosSearch(link, limit=1)
        res = await results.next()
        if not res or not res.get("result"):
            return "", "0:00", 0, "", ""
        result = res["result"][0]
        title = result.get("title", "")
        duration_min = result.get("duration", "0:00")
        thumbnails = result.get("thumbnails", [])
        thumbnail = thumbnails[0]["url"].split("?")[0] if thumbnails else ""
        vidid = result.get("id", "")
        duration_sec = int(time_to_seconds(duration_min)) if duration_min else 0
        self._cache_store(
            link,
            {
                "title": title,
                "link": result.get("link", f"{self.base}{vidid}"),
                "vidid": vidid,
                "duration_min": duration_min,
                "thumb": thumbnail,
            },
            vidid,
        )
        return title, duration_min, duration_sec, thumbnail, vidid

    async def title(self, link: str, videoid: Union[bool, str] = None):
        title, _, _, _, _ = await self.details(link, videoid)
        return title

    async def duration(self, link: str, videoid: Union[bool, str] = None):
        _, duration_min, _, _, _ = await self.details(link, videoid)
        return duration_min

    async def thumbnail(self, link: str, videoid: Union[bool, str] = None):
        _, _, _, thumbnail, _ = await self.details(link, videoid)
        return thumbnail

    async def video(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        link = _normalize_yt_link(link)
        try:
            downloaded_file = await download_video(link)
            if downloaded_file:
                return 1, downloaded_file
            return 0, "Video download failed"
        except Exception as e:
            return 0, f"Video download error: {e}"

    async def playlist(self, link, limit, user_id, videoid: Union[bool, str] = None):
        if videoid:
            link = self.listbase + link
        if "&" in link:
            link = link.split("&")[0]
        try:
            plist = await Playlist.get(link)
        except Exception:
            return []
        videos = plist.get("videos") or []
        ids = []
        for data in videos[:limit]:
            if not data:
                continue
            vid = data.get("id")
            if not vid:
                continue
            ids.append(vid)
        return ids

    @staticmethod
    def _cache_store(key: str, track_details: dict, vidid: str):
        now = time.monotonic()
        if len(_track_cache) >= _TRACK_CACHE_MAX:
            oldest_key = next(iter(_track_cache))
            _track_cache.pop(oldest_key, None)
        _track_cache[key] = (now, track_details, vidid)

    async def track(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        link = _normalize_yt_link(link)

        cached = _track_cache.get(link)
        if cached and (time.monotonic() - cached[0]) < _TRACK_CACHE_TTL:
            return dict(cached[1]), cached[2]

        results = VideosSearch(link, limit=1)
        res = await results.next()
        if not res or not res.get("result"):
            return {}, ""
        result = res["result"][0]
        title = result.get("title", "")
        duration_min = result.get("duration", "0:00")
        vidid = result.get("id", "")
        yturl = result.get("link", "")
        thumbnails = result.get("thumbnails", [])
        thumbnail = thumbnails[0]["url"].split("?")[0] if thumbnails else ""
        track_details = {
            "title": title,
            "link": yturl,
            "vidid": vidid,
            "duration_min": duration_min,
            "thumb": thumbnail,
        }
        self._cache_store(link, track_details, vidid)
        if vidid:
            self._cache_store(self.base + vidid, track_details, vidid)
        return track_details, vidid

    async def formats(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        link = _normalize_yt_link(link)
        ytdl_opts = {"quiet": True}
        ydl = yt_dlp.YoutubeDL(ytdl_opts)
        with ydl:
            formats_available = []
            r = ydl.extract_info(link, download=False)
            for fmt in r["formats"]:
                try:
                    if "dash" not in str(fmt["format"]).lower():
                        formats_available.append(
                            {
                                "format": fmt["format"],
                                "filesize": fmt.get("filesize"),
                                "format_id": fmt["format_id"],
                                "ext": fmt["ext"],
                                "format_note": fmt["format_note"],
                                "yturl": link,
                            }
                        )
                except Exception:
                    continue
        return formats_available, link

    async def slider(self, link: str, query_type: int, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        link = _normalize_yt_link(link)
        a = VideosSearch(link, limit=10)
        res = await a.next()
        result = res.get("result") if res else []
        if not result or query_type >= len(result):
            return "", "0:00", "", ""
        title = result[query_type].get("title", "")
        duration_min = result[query_type].get("duration", "0:00")
        vidid = result[query_type].get("id", "")
        thumbnails = result[query_type].get("thumbnails", [])
        thumbnail = thumbnails[0]["url"].split("?")[0] if thumbnails else ""
        return title, duration_min, thumbnail, vidid

    async def prefetch(self, link: str, video: bool = False):
        try:
            vidid = _extract_video_id(link)
            if not vidid:
                return
            if video:
                await download_video(vidid)
            else:
                await download_song(vidid)
        except Exception:
            pass

    async def download(
        self,
        link: str,
        mystic,
        video: Union[bool, str] = None,
        videoid: Union[bool, str] = None,
        songaudio: Union[bool, str] = None,
        songvideo: Union[bool, str] = None,
        format_id: Union[bool, str] = None,
        title: Union[bool, str] = None,
    ) -> tuple[str | None, bool]:
        if videoid:
            link = self.base + link
        try:
            if video:
                downloaded_file = await download_video(link)
            else:
                downloaded_file = await download_song(link)
            if downloaded_file:
                return downloaded_file, True
            return None, False
        except Exception:
            return None, False


YouTube = YouTubeAPI()
