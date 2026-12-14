import asyncio
import hashlib
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import aiohttp

_CACHE_TTL_SECONDS = 3600
_MAX_STATIONS_PER_STATE = 60
_RADIO_BROWSER_MIRRORS = (
    "https://de1.api.radio-browser.info",
    "https://fi1.api.radio-browser.info",
    "https://nl1.api.radio-browser.info",
)
_USER_AGENT = "MusicSpRadio/1.0"

_STATE_KEY_MAP = {
    "all india": ("all", "All India"),
    "andhra pradesh": ("ap", "Andhra Pradesh"),
    "arunachal pradesh": ("ar", "Arunachal Pradesh"),
    "assam": ("as", "Assam"),
    "bihar": ("br", "Bihar"),
    "chhattisgarh": ("cg", "Chhattisgarh"),
    "delhi": ("dl", "Delhi"),
    "goa": ("ga", "Goa"),
    "gujarat": ("gj", "Gujarat"),
    "haryana": ("hr", "Haryana"),
    "himachal pradesh": ("hp", "Himachal Pradesh"),
    "jammu and kashmir": ("jk", "Jammu & Kashmir"),
    "jammu & kashmir": ("jk", "Jammu & Kashmir"),
    "jharkhand": ("jh", "Jharkhand"),
    "karnataka": ("ka", "Karnataka"),
    "kerala": ("kl", "Kerala"),
    "madhya pradesh": ("mp", "Madhya Pradesh"),
    "maharashtra": ("mh", "Maharashtra"),
    "manipur": ("mn", "Manipur"),
    "meghalaya": ("ml", "Meghalaya"),
    "mizoram": ("mz", "Mizoram"),
    "nagaland": ("nl", "Nagaland"),
    "odisha": ("od", "Odisha"),
    "orissa": ("od", "Odisha"),
    "puducherry": ("py", "Puducherry"),
    "pondicherry": ("py", "Puducherry"),
    "punjab": ("pb", "Punjab"),
    "rajasthan": ("rj", "Rajasthan"),
    "sikkim": ("sk", "Sikkim"),
    "tamil nadu": ("tn", "Tamil Nadu"),
    "telangana": ("ts", "Telangana"),
    "tripura": ("tr", "Tripura"),
    "uttar pradesh": ("up", "Uttar Pradesh"),
    "uttarakhand": ("uk", "Uttarakhand"),
    "west bengal": ("wb", "West Bengal"),
}

_CITY_TO_STATE = (
    (re.compile(r"\b(lucknow|kanpur|varanasi|banaras|prayagraj|allahabad|ayodhya|gorakhpur|agra|bareilly|meerut|noida|mathura|jhansi|faizabad|up fm)\b", re.I), "Uttar Pradesh"),
    (re.compile(r"\b(patna|gaya|bhagalpur|darbhanga|muzaffarpur|bhojpuri)\b", re.I), "Bihar"),
    (re.compile(r"\b(new delhi|delhi fm|air delhi|indraprastha)\b", re.I), "Delhi"),
    (re.compile(r"\b(mumbai|pune|nagpur|nashik|aurangabad|kolhapur|marathi)\b", re.I), "Maharashtra"),
    (re.compile(r"\b(kolkata|calcutta|siliguri|asansol|howrah|bengali|bangla)\b", re.I), "West Bengal"),
    (re.compile(r"\b(bengaluru|bangalore|mysuru|mysore|mangalore|kannada)\b", re.I), "Karnataka"),
    (re.compile(r"\b(chennai|madras|madurai|coimbatore|trichy|tiruchirapalli|salem|karaikal|kodai|tamil)\b", re.I), "Tamil Nadu"),
    (re.compile(r"\b(hyderabad|warangal|telangana)\b", re.I), "Telangana"),
    (re.compile(r"\b(vijayawada|visakhapatnam|vizag|tirupati|telugu)\b", re.I), "Andhra Pradesh"),
    (re.compile(r"\b(kochi|cochin|trivandrum|thiruvananthapuram|kozhikode|calicut|thrissur|malayalam)\b", re.I), "Kerala"),
    (re.compile(r"\b(jaipur|alwar|jodhpur|udaipur|kota|bikaner|ajmer|rajasthani)\b", re.I), "Rajasthan"),
    (re.compile(r"\b(ahmedabad|surat|vadodara|rajkot|bhuj|gujarati)\b", re.I), "Gujarat"),
    (re.compile(r"\b(bhopal|indore|gwalior|jabalpur|ujjain)\b", re.I), "Madhya Pradesh"),
    (re.compile(r"\b(chandigarh|ludhiana|amritsar|jalandhar|patiala|punjabi)\b", re.I), "Punjab"),
    (re.compile(r"\b(bhubaneswar|cuttack|rourkela|jeypore|puri|odia)\b", re.I), "Odisha"),
    (re.compile(r"\b(guwahati|dibrugarh|assam|assamese)\b", re.I), "Assam"),
    (re.compile(r"\b(srinagar|jammu|kashmir)\b", re.I), "Jammu and Kashmir"),
    (re.compile(r"\b(dehradun|haridwar|rishikesh|nainital)\b", re.I), "Uttarakhand"),
    (re.compile(r"\b(ranchi|jamshedpur|dhanbad)\b", re.I), "Jharkhand"),
    (re.compile(r"\b(raipur|bilaspur)\b", re.I), "Chhattisgarh"),
    (re.compile(r"\b(panaji|goa|konkani)\b", re.I), "Goa"),
)

# Verified live streams (ffprobe + strict TLS/HTTP 200 verified) kept as instant 0-latency fallback
_FALLBACK_CATALOG: Tuple[Tuple[str, str, str], ...] = (
    ("All India", "Bollywood Gaane Purane", "https://stream.zeno.fm/6n6ewddtad0uv"),
    ("All India", "Filmy Mirchi", "https://stream-142.zeno.fm/6n6ewddtad0uv?zs=cKmM_ShzRUaR2AGnxhugOg"),
    ("All India", "Radio Hungama Dil Se", "https://stream.zeno.fm/143d7gty24zuv"),
    ("All India", "Kishore Kumar Radio", "https://stream.zeno.fm/0ghtfp8ztm0uv"),
    ("All India", "Kumar Sanu Radio", "https://stream-164.zeno.fm/shxt7qxapy8uv"),
    ("All India", "Fnf.Fm Hindi", "http://192.99.8.192:5032/;stream"),
    ("All India", "Diverse FM", "https://carol.epichosts.co.uk:8570/;"),
    ("Uttar Pradesh", "Radio SD 90.8 FM", "http://uk2.internet-radio.com:8066/stream?listening-from-radio-garden=1657423901"),
    ("Uttar Pradesh", "Suno Sharda 90.8 FM", "https://streamasiacdn.atc-labs.com/shardaradio.aac"),
    ("Uttar Pradesh", "Radio Gyansthali 89.6 FM", "https://streamasiacdn.atc-labs.com/gyansthali.aac"),
    ("Delhi", "Free FM Top 100 India", "https://stream.zeno.fm/a5h7vfret68uv"),
    ("Maharashtra", "New Hits Of Bollywood", "https://stream-146.zeno.fm/rqqps6cbe3quv?zs=loHp_DNyRPiAxC52AL95hg"),
    ("Maharashtra", "Radio 24", "https://s7.everestcast.com:1155/stream"),
    ("Maharashtra", "AIR Kolhapur", "https://air.pc.cdn.bitgravity.com/air/live/pbaudio063/playlist.m3u8"),
    ("Bihar", "Radio Badal", "http://stream.zenolive.com/nhrtcxg09u8uv"),
    ("Rajasthan", "HawaMahal Radio", "https://stream-154.zeno.fm/csw7fv7sz1zuv?zs=ABfIaXh5T-65UHo9uTNoAQ"),
    ("Rajasthan", "AIR Alwar", "https://air.pc.cdn.bitgravity.com/air/live/pbaudio153/playlist.m3u8"),
    ("West Bengal", "MY RADIO DJ", "http://stream.zeno.fm/84h97t3ewg0uv"),
    ("West Bengal", "Radio BollyFm", "http://stream.radiobollyfm.in:8201/hd?t=1526570335"),
    ("West Bengal", "Dipak FM", "http://stream.zeno.fm/2k6xfu1pvs8uv"),
    ("Tamil Nadu", "M S Viswanathan FM", "http://stream.zeno.fm/x7wc1xgllvsvv"),
    ("Tamil Nadu", "AIR Kodai FM", "https://air.pc.cdn.bitgravity.com/air/live/pbaudio051/chunklist.m3u8"),
    ("Punjab", "Jap Radio", "http://stream.zeno.fm/r3m0whh0kxquv"),
    ("Punjab", "Sikhnet Radio", "http://radio2.sikhnet.com:8010/stream"),
)


@dataclass(frozen=True)
class RadioStation:
    sid: str
    name: str
    state_key: str
    state_name: str
    url: str
    codec: str = ""
    bitrate: int = 0


def _strip_accents(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)
    )


def _normalize_state(raw_state: str, name: str = "", tags: str = "") -> Tuple[str, str]:
    clean = re.sub(r"\s+", " ", _strip_accents(raw_state)).strip()
    lower = clean.lower()
    if lower in _STATE_KEY_MAP:
        return _STATE_KEY_MAP[lower]

    if not clean:
        combined = _strip_accents(f"{name} {tags}")
        for pattern, matched_state in _CITY_TO_STATE:
            if pattern.search(combined):
                return _STATE_KEY_MAP[matched_state.lower()]
        return _STATE_KEY_MAP["all india"]

    slug = re.sub(r"[^a-z0-9]+", "", lower)[:10] or "other"
    return slug, clean[:28]


def _make_station_id(state_key: str, url: str) -> str:
    return hashlib.sha1(f"{state_key}:{url}".encode("utf-8")).hexdigest()[:8]


def _clean_station_name(raw_name: str) -> str:
    name = re.sub(r"\s+", " ", (raw_name or "").strip())
    return name[:48] if name else "Indian FM Radio"


class RadioAPI:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._last_refresh = 0.0
        self._states: Dict[str, str] = {}
        self._channels: Dict[str, List[RadioStation]] = {}
        self._station_lookup: Dict[Tuple[str, str], RadioStation] = {}
        self._seed_fallback()

    def _add_station(
        self,
        buckets: Dict[str, List[RadioStation]],
        states: Dict[str, str],
        seen_urls: Dict[str, set],
        skey: str,
        sname: str,
        name: str,
        url: str,
        codec: str = "",
        bitrate: int = 0,
    ) -> None:
        if len(buckets.get(skey, ())) >= _MAX_STATIONS_PER_STATE:
            return
        if url in seen_urls.get(skey, ()):
            return
        states[skey] = sname
        sid = _make_station_id(skey, url)
        st = RadioStation(
            sid=sid,
            name=name,
            state_key=skey,
            state_name=sname,
            url=url,
            codec=codec,
            bitrate=bitrate,
        )
        buckets.setdefault(skey, []).append(st)
        seen_urls.setdefault(skey, set()).add(url)
        self._station_lookup[(skey, sid)] = st

    def _seed_fallback(self):
        buckets: Dict[str, List[RadioStation]] = {}
        states: Dict[str, str] = {}
        seen_urls: Dict[str, set] = {}
        for raw_state, name, url in _FALLBACK_CATALOG:
            skey, sname = _normalize_state(raw_state)
            self._add_station(buckets, states, seen_urls, skey, sname, _clean_station_name(name), url)
        self._states = states
        self._channels = buckets

    async def _fetch_live_stations(self) -> Optional[List[dict]]:
        timeout = aiohttp.ClientTimeout(total=10, connect=4, sock_read=6)
        headers = {"User-Agent": _USER_AGENT}
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            for base in _RADIO_BROWSER_MIRRORS:
                url = f"{base}/json/stations/bycountryexact/India?hidebroken=true"
                try:
                    async with session.get(url) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            if isinstance(data, list) and data:
                                return data
                except Exception:
                    continue
        return None

    async def ensure_loaded(self, force: bool = False):
        now = time.monotonic()
        if not force and self._last_refresh and (now - self._last_refresh) < _CACHE_TTL_SECONDS:
            return
        async with self._lock:
            now = time.monotonic()
            if not force and self._last_refresh and (now - self._last_refresh) < _CACHE_TTL_SECONDS:
                return
            data = await self._fetch_live_stations()
            self._last_refresh = time.monotonic()
            if not data:
                return

            buckets: Dict[str, List[RadioStation]] = {}
            states: Dict[str, str] = {}
            seen_urls: Dict[str, set] = {}

            for raw_state, name, url in _FALLBACK_CATALOG:
                skey, sname = _normalize_state(raw_state)
                self._add_station(buckets, states, seen_urls, skey, sname, _clean_station_name(name), url)

            sorted_rows = sorted(
                (
                    row
                    for row in data
                    if isinstance(row, dict) and row.get("lastcheckok", 1)
                ),
                key=lambda r: int(r.get("clickcount") or 0),
                reverse=True,
            )

            for row in sorted_rows:
                stream_url = (row.get("url_resolved") or row.get("url") or "").strip()
                if not stream_url.startswith(("http://", "https://")):
                    continue
                raw_name = _clean_station_name(row.get("name") or "")
                skey, sname = _normalize_state(
                    row.get("state") or "",
                    name=raw_name,
                    tags=row.get("tags") or "",
                )
                self._add_station(
                    buckets,
                    states,
                    seen_urls,
                    skey,
                    sname,
                    raw_name,
                    stream_url,
                    codec=str(row.get("codec") or ""),
                    bitrate=int(row.get("bitrate") or 0),
                )

            if buckets:
                self._states = states
                self._channels = buckets

    async def get_states(
        self, page: int = 0, per_page: int = 10
    ) -> Tuple[List[Tuple[str, str, int]], int, int]:
        await self.ensure_loaded()
        other_states = sorted(
            ((k, name, len(self._channels.get(k, []))) for k, name in self._states.items() if k != "all"),
            key=lambda item: item[1].lower(),
        )
        ordered: List[Tuple[str, str, int]] = []
        if "all" in self._states:
            ordered.append(("all", self._states["all"], len(self._channels.get("all", []))))
        ordered.extend(other_states)

        total = len(ordered)
        total_pages = max(1, (total + per_page - 1) // per_page)
        page = max(0, min(page, total_pages - 1))
        start = page * per_page
        return ordered[start : start + per_page], total_pages, total

    async def get_channels(
        self, state_key: str, page: int = 0, per_page: int = 8
    ) -> Tuple[str, List[RadioStation], int, int]:
        await self.ensure_loaded()
        state_name = self._states.get(state_key, "India")
        items = self._channels.get(state_key, [])
        total = len(items)
        total_pages = max(1, (total + per_page - 1) // per_page)
        page = max(0, min(page, total_pages - 1))
        start = page * per_page
        return state_name, items[start : start + per_page], total_pages, total

    async def get_station(self, state_key: str, sid: str) -> Optional[RadioStation]:
        await self.ensure_loaded()
        st = self._station_lookup.get((state_key, sid))
        if st:
            return st
        for ch in self._channels.get(state_key, []):
            if ch.sid == sid:
                return ch
        return None

    @staticmethod
    async def probe_stream(url: str) -> Optional[str]:
        if not url or not url.startswith(("http://", "https://")):
            return None
        timeout = aiohttp.ClientTimeout(total=6, connect=3, sock_read=4)
        headers = {"User-Agent": _USER_AGENT, "Icy-MetaData": "0"}
        try:
            async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
                async with session.get(url, allow_redirects=True) as resp:
                    if resp.status >= 400:
                        return None
                    chunk = await resp.content.readany()
                    if not chunk:
                        return None
                    if chunk.lstrip().lower().startswith((b"<html", b"<!doctype")):
                        return None
                    return str(resp.url)
        except Exception:
            return None
