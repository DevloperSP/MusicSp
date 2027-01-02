import asyncio
import hashlib
import os
import re
import time
from typing import Union
from urllib.parse import parse_qsl, parse_qs, urlencode, urljoin, urlparse, urlsplit, urlunsplit

import aiohttp
from pyrogram.enums import MessageEntityType
from pyrogram.types import Message
from py_yt import Playlist, VideosSearch

import config

API_URL = (os.environ.get("API_URL") or config.API_URL or "https://api.iloveyousufiya.xyz").rstrip("/")

API_KEY = os.environ.get("API_KEY") or config.API_KEY or "YOUR_API_KEY"

_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_DUR_RE = re.compile(r"^\d{1,2}(?::\d{2}){1,2}$")
_WEB_REMIX_URL = "https://music.youtube.com/youtubei/v1/search?prettyPrint=false"
_WEB_REMIX_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
    "Origin": "https://music.youtube.com",
    "Referer": "https://music.youtube.com/",
}
_VARIANT_TERMS = (
    "remix",
    "slowed",
    "reverb",
    "lofi",
    "lo-fi",
    "live",
    "cover",
    "status",
    "karaoke",
    "instrumental",
    "8d",
    "mashup",
    "unplugged",
    "acoustic",
)
_http_session: aiohttp.ClientSession | None = None
_http_session_loop: asyncio.AbstractEventLoop | None = None
_heartbeat_task: asyncio.Task | None = None
_inflight_resolves: dict[str, asyncio.Task] = {}
_inflight_downloads: dict[str, asyncio.Task] = {}
_resolve_cache: dict[str, tuple[float, dict]] = {}
_track_cache: dict[str, tuple[float, dict, str]] = {}
_RESOLVE_CACHE_TTL = 600
_RESOLVE_CACHE_MAX = 500
_TRACK_CACHE_TTL = 1800
_TRACK_CACHE_MAX = 500
_HEARTBEAT_INTERVAL = 25
_DOWNLOAD_DIR = "downloads"
_DOWNLOAD_FIRST = os.environ.get("DOWNLOAD_FIRST", "1").strip().lower() not in ("0", "false", "no", "off")
_MAX_AUDIO_DL_BYTES = 120 * 1024 * 1024
_MAX_VIDEO_DL_BYTES = 250 * 1024 * 1024
_MIN_MEDIA_BYTES = 4096


def _get_api_key() -> str:
    key = str(API_KEY or "").strip()
    return "" if not key or key == "YOUR_API_KEY" else key


def _api_headers() -> dict[str, str]:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
    }
    key = _get_api_key()
    if key:
        headers["X-API-Key"] = key
    return headers


def _with_api_key(raw_url: str) -> str:
    if not raw_url:
        return ""
    full = urljoin(f"{API_URL}/", str(raw_url).strip())
    key = _get_api_key()
    if not key:
        return full
    parsed = urlsplit(full)
    api_host = urlsplit(API_URL).netloc.lower()
    if parsed.netloc.lower() != api_host:
        return full
    q_items = parse_qsl(parsed.query, keep_blank_values=True)
    if any(k.lower() in ("key", "api_key") for k, _ in q_items):
        return full
    q_items.append(("key", key))
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(q_items), parsed.fragment))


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
            limit_per_host=32,
            ttl_dns_cache=300,
            keepalive_timeout=90,
            enable_cleanup_closed=True,
        )
        _http_session = aiohttp.ClientSession(connector=connector)
        _http_session_loop = loop
    return _http_session


async def _heartbeat_loop():
    while True:
        try:
            session = await _get_http_session()
            if API_URL:
                async with session.get(
                    f"{API_URL}/health",
                    timeout=aiohttp.ClientTimeout(total=8, connect=5),
                ) as resp:
                    await resp.read()
            async with session.get(
                "https://music.youtube.com/generate_204",
                headers=_WEB_REMIX_HEADERS,
                timeout=aiohttp.ClientTimeout(total=5, connect=3),
            ) as resp:
                await resp.read()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        await asyncio.sleep(_HEARTBEAT_INTERVAL)


def start_heartbeat():
    global _heartbeat_task
    if not API_URL:
        return
    if _heartbeat_task is not None and not _heartbeat_task.done():
        return
    try:
        _heartbeat_task = asyncio.create_task(_heartbeat_loop())
    except RuntimeError:
        pass


async def stop_heartbeat():
    global _heartbeat_task, _http_session, _http_session_loop
    if _heartbeat_task is not None:
        _heartbeat_task.cancel()
        try:
            await _heartbeat_task
        except asyncio.CancelledError:
            pass
        _heartbeat_task = None
    if _http_session is not None and not _http_session.closed:
        try:
            await _http_session.close()
        except Exception:
            pass
    _http_session = None
    _http_session_loop = None


def time_to_seconds(time_str):
    stringt = str(time_str)
    return sum(int(x) * 60 ** i for i, x in enumerate(reversed(stringt.split(":"))))


def seconds_to_duration(seconds) -> str:
    try:
        total = max(0, int(seconds))
    except (TypeError, ValueError):
        return "0:00"
    if total == 0:
        return "0:00"
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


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


def _resolve_cache_set(key: str, data: dict):
    now = time.monotonic()
    if len(_resolve_cache) >= _RESOLVE_CACHE_MAX:
        oldest_key = next(iter(_resolve_cache))
        _resolve_cache.pop(oldest_key, None)
    _resolve_cache[key] = (now, data)


async def _fetch_resolve(target: str) -> dict | None:
    if not API_URL or not target:
        return None
    target_str = str(target).strip()
    if _YT_ID_RE.match(target_str) or target_str.startswith(("http://", "https://")):
        params = {"v": target_str}
    else:
        params = {"q": target_str}
    key = _get_api_key()
    if key:
        params["key"] = key
    data = None
    for attempt in range(2):
        try:
            session = await _get_http_session()
            async with session.get(
                f"{API_URL}/api/resolve",
                params=params,
                headers=_api_headers(),
                timeout=aiohttp.ClientTimeout(total=15, connect=6),
            ) as resp:
                if resp.status in (502, 503, 504) and attempt == 0:
                    await asyncio.sleep(0.35)
                    continue
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
                break
        except Exception:
            if attempt == 0:
                await asyncio.sleep(0.35)
                continue
            return None
    if not isinstance(data, dict) or not data.get("ok"):
        return None
    _resolve_cache_set(target_str, data)
    vid = str(data.get("video_id") or data.get("id") or "").strip()
    if vid:
        _resolve_cache_set(vid, data)
    return data


async def _api_resolve(target: str, bypass: bool = False) -> dict | None:
    if not API_URL or not target:
        return None
    key = str(target).strip()
    if not bypass:
        cached = _resolve_cache.get(key)
        if cached and (time.monotonic() - cached[0]) < _RESOLVE_CACHE_TTL:
            return cached[1]
    existing = _inflight_resolves.get(key)
    if existing is not None and not existing.done():
        return await asyncio.shield(existing)
    task = asyncio.create_task(_fetch_resolve(key))
    _inflight_resolves[key] = task
    try:
        return await asyncio.shield(task)
    finally:
        if _inflight_resolves.get(key) is task and task.done():
            _inflight_resolves.pop(key, None)


def _is_variant_query(query: str) -> bool:
    low = str(query or "").lower()
    return any(term in low for term in _VARIANT_TERMS)


def _extract_web_remix_items(node, out: list[dict], limit: int = 1):
    if len(out) >= limit:
        return
    if isinstance(node, dict):
        item = node.get("musicResponsiveListItemRenderer")
        if isinstance(item, dict):
            vid = str((item.get("playlistItemData") or {}).get("videoId") or "").strip()
            if not vid:
                vid = str(
                    (
                        (
                            (
                                (item.get("overlay") or {}).get("musicItemThumbnailOverlayRenderer")
                                or {}
                            ).get("content")
                            or {}
                        ).get("musicPlayButtonRenderer")
                        or {}
                    )
                    .get("playNavigationEndpoint", {})
                    .get("watchEndpoint", {})
                    .get("videoId")
                    or ""
                ).strip()
            if _YT_ID_RE.match(vid):
                flex = item.get("flexColumns") or []
                title = ""
                if flex:
                    runs = (
                        ((flex[0].get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text") or {}).get("runs")
                        or []
                    )
                    if runs:
                        title = str(runs[0].get("text") or "").strip()
                dur_min = "0:00"
                if len(flex) > 1:
                    sub_runs = (
                        ((flex[1].get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text") or {}).get("runs")
                        or []
                    )
                    for run in reversed(sub_runs):
                        txt = str(run.get("text") or "").strip()
                        if _DUR_RE.match(txt):
                            dur_min = txt
                            break
                thumbs = (
                    ((item.get("thumbnail") or {}).get("musicThumbnailRenderer") or {})
                    .get("thumbnail", {})
                    .get("thumbnails")
                    or []
                )
                thumb = str(thumbs[-1].get("url") or "").split("?")[0] if thumbs else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                out.append(
                    {
                        "title": title,
                        "link": f"https://www.youtube.com/watch?v={vid}",
                        "vidid": vid,
                        "duration_min": dur_min,
                        "thumb": thumb,
                    }
                )
                if len(out) >= limit:
                    return
        for val in node.values():
            _extract_web_remix_items(val, out, limit)
            if len(out) >= limit:
                return
    elif isinstance(node, list):
        for val in node:
            _extract_web_remix_items(val, out, limit)
            if len(out) >= limit:
                return


async def _web_remix_search(query: str, limit: int = 1, video: bool = False) -> list[dict]:
    trimmed = str(query or "").strip()
    if not trimmed or len(trimmed) > 200 or (not video and _is_variant_query(trimmed)):
        return []
    params = "EgWKAQIQAWoMEAMQBBAJEAoQBRAV" if video else "EgWKAQIIAWoMEAMQBBAJEAoQBRAV"
    payload = {
        "query": trimmed,
        "params": params,
        "context": {
            "client": {
                "clientName": "WEB_REMIX",
                "clientVersion": "1.20260213.01.00",
                "gl": "SG",
                "hl": "en",
            }
        },
    }
    try:
        session = await _get_http_session()
        async with session.post(
            _WEB_REMIX_URL,
            json=payload,
            headers=_WEB_REMIX_HEADERS,
            timeout=aiohttp.ClientTimeout(total=1.2, connect=0.8),
        ) as resp:
            if resp.status != 200:
                return []
            data = await resp.json(content_type=None)
    except Exception:
        return []
    items: list[dict] = []
    _extract_web_remix_items(data, items, limit=limit)
    return items


async def _api_search(query: str, limit: int = 1) -> list[dict]:
    if not API_URL or not query:
        return []
    params = {"q": str(query).strip(), "limit": str(limit)}
    key = _get_api_key()
    if key:
        params["key"] = key
    data = None
    for attempt in range(2):
        try:
            session = await _get_http_session()
            async with session.get(
                f"{API_URL}/api/search",
                params=params,
                headers=_api_headers(),
                timeout=aiohttp.ClientTimeout(total=10, connect=5),
            ) as resp:
                if resp.status in (502, 503, 504) and attempt == 0:
                    await asyncio.sleep(0.35)
                    continue
                if resp.status != 200:
                    return []
                data = await resp.json(content_type=None)
                break
        except Exception:
            if attempt == 0:
                await asyncio.sleep(0.35)
                continue
            return []
    if not isinstance(data, dict) or not data.get("ok"):
        return []
    results = data.get("results")
    return results if isinstance(results, list) else []


def _pick_stream_url(data: dict, media_type: str, target_height: int | None = None) -> str | None:
    if not isinstance(data, dict):
        return None
    nested_stream = data.get("stream") if isinstance(data.get("stream"), dict) else {}
    best_audio = data.get("best_audio") if isinstance(data.get("best_audio"), dict) else {}
    best_m4a = data.get("best_m4a") if isinstance(data.get("best_m4a"), dict) else {}
    best_muxed = data.get("best_muxed") if isinstance(data.get("best_muxed"), dict) else {}
    best_video = data.get("best_video") if isinstance(data.get("best_video"), dict) else {}
    video_streams = data.get("video_streams") if isinstance(data.get("video_streams"), list) else []

    def _entry_url(entry: dict) -> str:
        return str(entry.get("proxy_url") or entry.get("url") or "").strip()

    if media_type == "video":
        raw = ""
        if target_height:
            needle = f"{int(target_height)}p"
            picked = next(
                (
                    v for v in video_streams
                    if isinstance(v, dict)
                    and v.get("has_audio")
                    and needle in str(v.get("quality") or v.get("quality_label") or "")
                    and _entry_url(v)
                ),
                None,
            )
            if picked:
                raw = _entry_url(picked)
        if not raw and best_muxed and best_muxed.get("has_audio", True):
            raw = _entry_url(best_muxed)
        if not raw:
            picked = next(
                (v for v in video_streams if isinstance(v, dict) and v.get("has_audio") and _entry_url(v)),
                None,
            )
            if picked:
                raw = _entry_url(picked)
        if not raw:
            raw = str(data.get("stream_video_url") or nested_stream.get("video") or "").strip()
        if not raw and target_height:
            needle = f"{int(target_height)}p"
            picked = next(
                (
                    v for v in video_streams
                    if isinstance(v, dict)
                    and needle in str(v.get("quality") or v.get("quality_label") or "")
                    and _entry_url(v)
                ),
                None,
            )
            if picked:
                raw = _entry_url(picked)
        if not raw and best_video:
            raw = _entry_url(best_video)
    else:
        raw = (
            data.get("stream_audio_url")
            or nested_stream.get("audio")
            or best_audio.get("proxy_url")
            or best_audio.get("url")
            or best_m4a.get("proxy_url")
            or best_m4a.get("url")
        )
    if not raw:
        return None
    return _with_api_key(str(raw))


async def _api_stream_url(link: str, media_type: str, target_height: int | None = None) -> str | None:
    raw = str(link or "").strip()
    if not raw:
        return None
    if "open.spotify.com" in raw or raw.startswith("spotify:"):
        target = raw
    else:
        vid = _extract_video_id(raw)
        target = vid if vid else raw
    data = await _api_resolve(target)
    if not data:
        return None
    return _pick_stream_url(data, media_type, target_height=target_height)


def _media_ext_from_ct(content_type: str, media_type: str) -> str:
    ct = str(content_type or "").lower()
    if media_type == "video":
        return "webm" if "webm" in ct else "mp4"
    if "mpeg" in ct or "mp3" in ct:
        return "mp3"
    if "mp4" in ct or "m4a" in ct or "aac" in ct:
        return "m4a"
    if "ogg" in ct:
        return "ogg"
    return "webm"


def _local_cache_stem(link: str, media_type: str) -> str:
    vid = _extract_video_id(link)
    if vid and _YT_ID_RE.match(vid) and not any(tag in vid for tag in ("vid_", "live_", "index_")):
        safe = vid
    else:
        safe = hashlib.sha1(str(link or "").encode("utf-8", errors="ignore")).hexdigest()[:16]
    return f"{safe}_v" if media_type == "video" else safe


def _find_cached_media(stem: str, media_type: str) -> str | None:
    exts = ("mp4", "webm") if media_type == "video" else ("webm", "m4a", "mp3", "ogg")
    for ext in exts:
        candidate = os.path.join(_DOWNLOAD_DIR, f"{stem}.{ext}")
        try:
            if os.path.isfile(candidate) and os.path.getsize(candidate) >= _MIN_MEDIA_BYTES:
                return candidate
        except OSError:
            pass
    return None


async def _fetch_to_file(url: str, stem: str, media_type: str) -> str | None:
    os.makedirs(_DOWNLOAD_DIR, exist_ok=True)
    cached = _find_cached_media(stem, media_type)
    if cached:
        return cached
    max_bytes = _MAX_VIDEO_DL_BYTES if media_type == "video" else _MAX_AUDIO_DL_BYTES
    timeout_total = 180 if media_type == "video" else 90
    part_path = os.path.join(_DOWNLOAD_DIR, f"{stem}.part")
    ext = "mp4" if media_type == "video" else "webm"
    written = 0
    expected_total: int | None = None
    try:
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass
        session = await _get_http_session()
        with open(part_path, "wb") as fp:
            for attempt in range(4):
                req_headers = _api_headers()
                if written > 0:
                    req_headers["Range"] = f"bytes={written}-"
                try:
                    async with session.get(
                        url,
                        headers=req_headers,
                        timeout=aiohttp.ClientTimeout(total=timeout_total, connect=8, sock_read=20),
                    ) as resp:
                        if resp.status not in (200, 206):
                            if attempt < 3 and resp.status in (429, 500, 502, 503, 504):
                                await asyncio.sleep(0.4 * (attempt + 1))
                                continue
                            return None
                        if written > 0 and resp.status != 206:
                            return None
                        ct = str(resp.headers.get("Content-Type") or "").lower()
                        if any(bad in ct for bad in ("text/", "application/json", "html", "xml")):
                            return None
                        if written == 0:
                            ext = _media_ext_from_ct(ct, media_type)
                            cl_raw = resp.headers.get("Content-Length")
                            if cl_raw and cl_raw.isdigit():
                                total_val = int(cl_raw)
                                if total_val > max_bytes:
                                    return None
                                if total_val > 0:
                                    expected_total = total_val
                        cr_raw = str(resp.headers.get("Content-Range") or "")
                        if "/" in cr_raw:
                            tail = cr_raw.rsplit("/", 1)[-1].strip()
                            if tail.isdigit():
                                total_val = int(tail)
                                if total_val > max_bytes:
                                    return None
                                if total_val > 0:
                                    expected_total = total_val
                        async for chunk in resp.content.iter_chunked(131072):
                            if not chunk:
                                continue
                            if written + len(chunk) > max_bytes:
                                return None
                            fp.write(chunk)
                            written += len(chunk)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    if attempt < 3 and written > 0:
                        await asyncio.sleep(0.35 * (attempt + 1))
                        continue
                    if attempt < 1:
                        await asyncio.sleep(0.35)
                        continue
                    return None
                if expected_total is None or written >= expected_total:
                    break
                if attempt < 3:
                    await asyncio.sleep(0.3)
        if written < _MIN_MEDIA_BYTES:
            return None
        if expected_total is not None and written < expected_total:
            return None
        dest = os.path.join(_DOWNLOAD_DIR, f"{stem}.{ext}")
        os.replace(part_path, dest)
        return dest
    except asyncio.CancelledError:
        raise
    except Exception:
        return None
    finally:
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass


async def _download_to_disk(stream_url: str, link: str, media_type: str) -> str | None:
    stem = _local_cache_stem(link, media_type)
    cached = _find_cached_media(stem, media_type)
    if cached:
        return cached
    existing = _inflight_downloads.get(stem)
    if existing is not None and not existing.done():
        return await asyncio.shield(existing)
    task = asyncio.create_task(_fetch_to_file(stream_url, stem, media_type))
    _inflight_downloads[stem] = task
    try:
        return await asyncio.shield(task)
    finally:
        if _inflight_downloads.get(stem) is task and task.done():
            _inflight_downloads.pop(stem, None)


async def download_song(link: str) -> str | None:
    return await _api_stream_url(link, "audio")


async def download_video(link: str) -> str | None:
    return await _api_stream_url(link, "video", target_height=720)


class YouTubeAPI:
    def __init__(self):
        self.base = "https://www.youtube.com/watch?v="
        self.regex = r"(?:youtube\.com|youtu\.be)"
        self.status = "https://www.youtube.com/oembed?url="
        self.listbase = "https://youtube.com/playlist?list="
        self.reg = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")

    def start_heartbeat(self):
        start_heartbeat()

    async def stop_heartbeat(self):
        await stop_heartbeat()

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

    async def _search_top_track(self, link: str, video: bool = False) -> tuple[dict, str] | None:
        raw = str(link or "").strip()
        if not raw:
            return None
        if raw.startswith(("http://", "https://")):
            data = await _api_resolve(raw)
            if data:
                platform = str(data.get("platform") or "").lower()
                vidid = str(data.get("video_id") or data.get("id") or "").strip()
                title = str(data.get("title") or "").strip()
                artist = str(data.get("artist") or data.get("author") or "").strip()
                if (platform == "spotify" or "open.spotify.com" in raw) and title:
                    yt_match = await self._search_top_track(f"{title} {artist}".strip(), video=video)
                    if yt_match:
                        return yt_match
                raw_dur = data.get("duration")
                if isinstance(raw_dur, str) and ":" in raw_dur:
                    dur_min = raw_dur
                else:
                    dur_min = seconds_to_duration(raw_dur or data.get("duration_sec") or 0)
                thumb = str(data.get("thumbnail") or "").split("?")[0]
                details = {
                    "title": title,
                    "link": f"{self.base}{vidid}" if vidid else raw,
                    "vidid": vidid,
                    "duration_min": dur_min,
                    "thumb": thumb,
                }
                return details, vidid
        else:
            direct_hits = await _web_remix_search(raw, limit=1, video=bool(video))
            if direct_hits:
                top = direct_hits[0]
                return top, top["vidid"]
            hits = await _api_search(raw, limit=1)
            if hits:
                top = hits[0]
                vidid = str(top.get("video_id") or top.get("id") or "").strip()
                raw_dur = top.get("duration")
                if raw_dur:
                    dur_min = str(raw_dur)
                else:
                    dur_min = seconds_to_duration(top.get("duration_sec") or 0)
                thumb = str(top.get("thumbnail") or "").split("?")[0]
                details = {
                    "title": str(top.get("title") or ""),
                    "link": f"{self.base}{vidid}" if vidid else "",
                    "vidid": vidid,
                    "duration_min": dur_min,
                    "thumb": thumb,
                }
                return details, vidid
        results = VideosSearch(raw, limit=1)
        res = await results.next()
        if not res or not res.get("result"):
            return None
        result = res["result"][0]
        title = result.get("title", "")
        duration_min = result.get("duration", "0:00")
        vidid = result.get("id", "")
        yturl = result.get("link", f"{self.base}{vidid}")
        thumbnails = result.get("thumbnails", [])
        thumbnail = thumbnails[0]["url"].split("?")[0] if thumbnails else ""
        details = {
            "title": title,
            "link": yturl,
            "vidid": vidid,
            "duration_min": duration_min,
            "thumb": thumbnail,
        }
        return details, vidid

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
        found = await self._search_top_track(link)
        if not found:
            return "", "0:00", 0, "", ""
        details, vidid = found
        self._cache_store(link, details, vidid)
        if vidid:
            self._cache_store(self.base + vidid, details, vidid)
        dur_min = details.get("duration_min", "0:00")
        dur_sec = int(time_to_seconds(dur_min)) if dur_min else 0
        return details.get("title", ""), dur_min, dur_sec, details.get("thumb", ""), vidid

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
            stream_url = await download_video(link)
            if stream_url:
                return 1, stream_url
            return 0, "Video stream unavailable"
        except Exception as e:
            return 0, f"Video stream error: {e}"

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

    async def track(self, link: str, videoid: Union[bool, str] = None, video: Union[bool, str] = False):
        if videoid:
            link = self.base + link
        link = _normalize_yt_link(link)
        cache_key = f"v:{link}" if video else link
        cached = _track_cache.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _TRACK_CACHE_TTL:
            return dict(cached[1]), cached[2]
        found = await self._search_top_track(link, video=bool(video))
        if not found:
            return {}, ""
        track_details, vidid = found
        self._cache_store(cache_key, track_details, vidid)
        if vidid:
            vid_key = f"v:{self.base + vidid}" if video else self.base + vidid
            self._cache_store(vid_key, track_details, vidid)
        return track_details, vidid

    async def formats(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        link = _normalize_yt_link(link)
        data = await _api_resolve(_extract_video_id(link) or link)
        formats_available = []
        if isinstance(data, dict):
            raw_formats = data.get("formats") or (
                list(data.get("audio_streams") or []) + list(data.get("video_streams") or [])
            )
            for fmt in raw_formats:
                if not isinstance(fmt, dict):
                    continue
                mime = str(fmt.get("mime_type") or fmt.get("mime") or "")
                is_audio_only = bool(fmt.get("is_audio") and not fmt.get("is_video")) or mime.startswith("audio/")
                ext = "webm" if "webm" in mime else "m4a" if "mp4" in mime and is_audio_only else "mp4"
                label = fmt.get("quality_label") or fmt.get("quality") or f"{fmt.get('kbps', 0)}kbps"
                formats_available.append(
                    {
                        "format": f"{fmt.get('itag')} - {label} ({mime})",
                        "filesize": fmt.get("content_length") or fmt.get("size"),
                        "format_id": str(fmt.get("itag") or ""),
                        "ext": ext,
                        "format_note": str(label),
                        "yturl": link,
                    }
                )
        return formats_available, link

    async def slider(self, link: str, query_type: int, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        link = _normalize_yt_link(link)
        direct_hits = await _web_remix_search(link, limit=10)
        if direct_hits and query_type < len(direct_hits):
            item = direct_hits[query_type]
            return item["title"], item["duration_min"], item["thumb"], item["vidid"]
        hits = await _api_search(link, limit=10)
        if hits and query_type < len(hits):
            item = hits[query_type]
            title = str(item.get("title") or "")
            raw_dur = item.get("duration")
            duration_min = str(raw_dur) if raw_dur else seconds_to_duration(item.get("duration_sec") or 0)
            vidid = str(item.get("video_id") or item.get("id") or "")
            thumbnail = str(item.get("thumbnail") or "").split("?")[0]
            return title, duration_min, thumbnail, vidid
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
            await _api_resolve(vidid)
            if _DOWNLOAD_FIRST:
                media_type = "video" if video else "audio"
                stream_url = await (download_video(self.base + vidid) if video else download_song(self.base + vidid))
                if stream_url:
                    await _download_to_disk(stream_url, self.base + vidid, media_type)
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
            media_type = "video" if video else "audio"
            if _DOWNLOAD_FIRST:
                cached = _find_cached_media(_local_cache_stem(link, media_type), media_type)
                if cached:
                    return cached, True
            if video:
                stream_url = await download_video(link)
            else:
                stream_url = await download_song(link)
            if not stream_url:
                return None, False
            if _DOWNLOAD_FIRST:
                local_path = await _download_to_disk(stream_url, link, media_type)
                if local_path:
                    return local_path, True
            return stream_url, True
        except Exception:
            return None, False


YouTube = YouTubeAPI()
