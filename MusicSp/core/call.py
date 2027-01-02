import asyncio
import inspect
import os
import time
from datetime import datetime, timedelta
from typing import Union

try:
    loop = asyncio.get_event_loop()
except RuntimeError:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
else:
    if loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

from pyrogram import Client
from pyrogram.types import InlineKeyboardMarkup
from pytgcalls import PyTgCalls
from pytgcalls.exceptions import NoActiveGroupCall, NotInCallError
from pytgcalls.filters import chat_update, stream_end
from pytgcalls.types import (
    AudioQuality,
    ChatUpdate,
    MediaStream,
    StreamEnded,
    Update,
    VideoQuality,
)

try:
    from ntgcalls import FileError, TelegramServerError
except ImportError:
    FileError = FileNotFoundError
    TelegramServerError = Exception

try:
    from fastvc import FastVC
except ImportError:
    FastVC = None

# Legacy PyTgCalls 0.x patch hook (no-op on PyTgCalls 3.x+)
import MusicSp.core.patch

import config
from MusicSp import LOGGER, YouTube, app
from MusicSp.misc import db
from MusicSp.utils.database import (
    add_active_chat,
    add_active_video_chat,
    get_lang,
    get_loop,
    group_assistant,
    is_autoend,
    music_on,
    remove_active_chat,
    remove_active_video_chat,
    set_loop,
)
from MusicSp.utils.exceptions import AssistantErr
from MusicSp.utils.formatters import check_duration, seconds_to_min, speed_converter
from MusicSp.utils.inline.play import format_index_caption, stream_markup
from MusicSp.utils.stream.autoclear import auto_clean
from MusicSp.utils.thumbnails import gen_thumb
from strings import get_string

autoend = {}
counter = {}


async def _clear_(chat_id):
    items = list(db.get(chat_id) or [])
    db[chat_id] = []
    for item in items:
        await auto_clean(item)
    await remove_active_video_chat(chat_id)
    await remove_active_chat(chat_id)


def _is_valid_session(val) -> bool:
    return bool(val and str(val).strip() and str(val).strip().lower() != "none")


class Call:
    def __init__(self):
        self._chat_locks: dict[int, asyncio.Lock] = {}
        self._ended_guard: dict[int, tuple[int, float]] = {}
        self._fastvc_by_client: dict[int, object] = {}
        self._fastvc_chats: set[int] = set()
        self._fastvc_enabled = os.getenv("USE_FASTVC", "0").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )

        self.userbot1, self.one = self._create_client("DevSpCall1", config.STRING1)
        self.userbot2, self.two = self._create_client("DevSpCall2", config.STRING2)
        self.userbot3, self.three = self._create_client("DevSpCall3", config.STRING3)
        self.userbot4, self.four = self._create_client("DevSpCall4", config.STRING4)
        self.userbot5, self.five = self._create_client("DevSpCall5", config.STRING5)

    def _client_pairs(self):
        return [
            (ub, cl)
            for ub, cl in (
                (self.userbot1, self.one),
                (self.userbot2, self.two),
                (self.userbot3, self.three),
                (self.userbot4, self.four),
                (self.userbot5, self.five),
            )
            if ub is not None and cl is not None
        ]

    def _get_fastvc(self, assistant):
        if not self._fastvc_enabled or assistant is None:
            return None
        return self._fastvc_by_client.get(id(assistant))

    @staticmethod
    def _is_http_url(link) -> bool:
        return str(link or "").startswith(("http://", "https://"))

    async def _leave_fastvc_if_active(self, assistant, chat_id: int):
        if chat_id in self._fastvc_chats:
            self._fastvc_chats.discard(chat_id)
            fvc = self._get_fastvc(assistant)
            if fvc is not None:
                try:
                    await fvc.leave(chat_id)
                except Exception:
                    pass

    async def prejoin(self, chat_id: int, video: bool = False):
        if video or not self._fastvc_enabled:
            return
        try:
            assistant = await group_assistant(self, chat_id)
            fvc = self._get_fastvc(assistant)
            if fvc is None:
                return
            await fvc.prejoin(chat_id, is_video=False)
        except Exception:
            pass

    async def abort_prejoin(self, chat_id: int):
        try:
            assistant = await group_assistant(self, chat_id)
            fvc = self._get_fastvc(assistant)
            if fvc is not None:
                await fvc.abort_prejoin(chat_id)
        except Exception:
            pass

    @staticmethod
    def _create_client(name: str, session_string):
        if not _is_valid_session(session_string):
            return None, None
        userbot = Client(
            name=name,
            api_id=config.API_ID,
            api_hash=config.API_HASH,
            session_string=str(session_string),
            in_memory=True,
        )
        pytg = PyTgCalls(userbot)
        return userbot, pytg

    def _active_clients(self):
        return [
            client
            for client in (self.one, self.two, self.three, self.four, self.five)
            if client is not None
        ]

    def _get_lock(self, chat_id: int) -> asyncio.Lock:
        lock = self._chat_locks.get(chat_id)
        if lock is None:
            lock = asyncio.Lock()
            self._chat_locks[chat_id] = lock
        return lock

    @staticmethod
    def _build_stream(
        link: str,
        video: Union[bool, str] = False,
        ffmpeg_parameters: str | None = None,
    ) -> MediaStream:
        if video:
            return MediaStream(
                link,
                audio_parameters=AudioQuality.HIGH,
                video_parameters=VideoQuality.HD_720p,
                ffmpeg_parameters=ffmpeg_parameters,
            )
        return MediaStream(
            link,
            audio_parameters=AudioQuality.HIGH,
            video_flags=MediaStream.Flags.IGNORE,
            ffmpeg_parameters=ffmpeg_parameters,
        )

    @staticmethod
    def _schedule_prefetch(chat_id: int):
        check = db.get(chat_id)
        if check and len(check) > 1:
            nxt = check[1]
            nxt_file = str(nxt.get("file", ""))
            nxt_vidid = nxt.get("vidid")
            if nxt_vidid and "vid_" in nxt_file:
                is_vid = str(nxt.get("streamtype", "")) == "video"
                asyncio.create_task(YouTube.prefetch(nxt_vidid, video=is_vid))

    async def pause_stream(self, chat_id: int):
        assistant = await group_assistant(self, chat_id)
        if chat_id in self._fastvc_chats:
            fvc = self._get_fastvc(assistant)
            if fvc is not None:
                return await fvc.pause(chat_id)
        await assistant.pause(chat_id)

    async def resume_stream(self, chat_id: int):
        assistant = await group_assistant(self, chat_id)
        if chat_id in self._fastvc_chats:
            fvc = self._get_fastvc(assistant)
            if fvc is not None:
                return await fvc.resume(chat_id)
        await assistant.resume(chat_id)

    async def stop_stream(self, chat_id: int):
        assistant = await group_assistant(self, chat_id)
        try:
            await _clear_(chat_id)
            if chat_id in self._fastvc_chats:
                await self._leave_fastvc_if_active(assistant, chat_id)
            else:
                await assistant.leave_call(chat_id)
        except Exception:
            pass

    async def stop_stream_force(self, chat_id: int):
        for client in self._active_clients():
            try:
                fvc = self._get_fastvc(client)
                if fvc is not None:
                    await fvc.leave(chat_id)
            except Exception:
                pass
            try:
                await client.leave_call(chat_id)
            except Exception:
                pass
        self._fastvc_chats.discard(chat_id)
        try:
            await _clear_(chat_id)
        except Exception:
            pass

    async def speedup_stream(self, chat_id: int, file_path, speed, playing):
        assistant = await group_assistant(self, chat_id)
        if str(speed) != "1.0":
            base = os.path.basename(file_path)
            chatdir = os.path.join(os.getcwd(), "playback", str(speed))
            os.makedirs(chatdir, exist_ok=True)
            out = os.path.join(chatdir, base)
            if not os.path.isfile(out):
                speed_map = {"0.5": 2.0, "0.75": 1.3333, "1.5": 0.6667, "2.0": 0.5}
                vs = speed_map.get(str(speed), 1.0)
                if playing[0]["streamtype"] == "video":
                    cmd = [
                        "ffmpeg",
                        "-y",
                        "-i",
                        file_path,
                        "-filter:v",
                        f"setpts={vs}*PTS",
                        "-filter:a",
                        f"atempo={speed}",
                        out,
                    ]
                else:
                    cmd = [
                        "ffmpeg",
                        "-y",
                        "-i",
                        file_path,
                        "-vn",
                        "-filter:a",
                        f"atempo={speed}",
                        out,
                    ]
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await proc.communicate()
                if proc.returncode != 0 or not os.path.isfile(out):
                    try:
                        os.remove(out)
                    except OSError:
                        pass
                    raise AssistantErr("Failed to adjust playback speed.")
        else:
            out = file_path

        dur = await asyncio.get_running_loop().run_in_executor(None, check_duration, out)
        dur = int(dur) if isinstance(dur, (int, float)) else 0
        played, con_seconds = speed_converter(playing[0]["played"], speed)
        duration = seconds_to_min(dur)
        stream = self._build_stream(
            out,
            video=(playing[0]["streamtype"] == "video"),
            ffmpeg_parameters=f"-ss {played} -to {duration}",
        )
        if str(db[chat_id][0]["file"]) == str(file_path):
            await self._leave_fastvc_if_active(assistant, chat_id)
            await assistant.play(chat_id, stream)
        else:
            raise AssistantErr("Umm")
        if str(db[chat_id][0]["file"]) == str(file_path):
            exis = (playing[0]).get("old_dur")
            if not exis:
                db[chat_id][0]["old_dur"] = db[chat_id][0]["dur"]
                db[chat_id][0]["old_second"] = db[chat_id][0]["seconds"]
            db[chat_id][0]["played"] = con_seconds
            db[chat_id][0]["dur"] = duration
            db[chat_id][0]["seconds"] = dur
            db[chat_id][0]["speed_path"] = out
            db[chat_id][0]["speed"] = speed

    async def force_stop_stream(self, chat_id: int):
        assistant = await group_assistant(self, chat_id)
        try:
            check = db.get(chat_id)
            check.pop(0)
        except Exception:
            pass
        await remove_active_video_chat(chat_id)
        await remove_active_chat(chat_id)
        try:
            if chat_id in self._fastvc_chats:
                await self._leave_fastvc_if_active(assistant, chat_id)
            else:
                await assistant.leave_call(chat_id)
        except Exception:
            pass

    async def skip_stream(
        self,
        chat_id: int,
        link: str,
        video: Union[bool, str] = None,
        image: Union[bool, str] = None,
    ):
        if not link:
            raise AssistantErr("Invalid or unavailable stream link.")
        assistant = await group_assistant(self, chat_id)
        fvc = self._get_fastvc(assistant)
        if fvc is not None and not video and self._is_http_url(link):
            try:
                if chat_id in self._fastvc_chats:
                    await fvc.change_stream(chat_id, link, is_video=False)
                else:
                    await fvc.join_and_play(chat_id, link, is_video=False)
                    self._fastvc_chats.add(chat_id)
                await remove_active_video_chat(chat_id)
                self._schedule_prefetch(chat_id)
                return
            except Exception as exc:
                LOGGER(__name__).warning(f"FastVC skip fallback to PyTgCalls in {chat_id}: {exc}")
                await self._leave_fastvc_if_active(assistant, chat_id)
        await self._leave_fastvc_if_active(assistant, chat_id)
        stream = self._build_stream(link, video=bool(video))
        await assistant.play(chat_id, stream)
        if video:
            await add_active_video_chat(chat_id)
        else:
            await remove_active_video_chat(chat_id)
        self._schedule_prefetch(chat_id)

    async def seek_stream(self, chat_id, file_path, to_seek, duration, mode):
        assistant = await group_assistant(self, chat_id)
        await self._leave_fastvc_if_active(assistant, chat_id)
        stream = self._build_stream(
            file_path,
            video=(mode == "video"),
            ffmpeg_parameters=f"-ss {to_seek} -to {duration}",
        )
        await assistant.play(chat_id, stream)

    async def stream_call(self, link):
        assistant = await group_assistant(self, config.LOG_GROUP_ID)
        await assistant.play(
            config.LOG_GROUP_ID,
            self._build_stream(link, video=True),
        )
        await asyncio.sleep(0.2)
        try:
            await assistant.leave_call(config.LOG_GROUP_ID)
        except Exception:
            pass

    async def call_listeners(self, chat_id: int):
        assistant = await group_assistant(self, chat_id)
        if chat_id in self._fastvc_chats:
            fvc = self._get_fastvc(assistant)
            if fvc is not None:
                cnt = await fvc.participant_count(chat_id)
                if cnt is None:
                    return None
                return [None] * cnt
        participants = await assistant.get_participants(chat_id)
        return participants or []

    async def join_call(
        self,
        chat_id: int,
        original_chat_id: int,
        link,
        video: Union[bool, str] = None,
        image: Union[bool, str] = None,
    ):
        if not link:
            language = await get_lang(chat_id)
            _ = get_string(language)
            raise AssistantErr(_["play_14"])

        assistant = await group_assistant(self, chat_id)
        language = await get_lang(chat_id)
        _ = get_string(language)
        fvc = self._get_fastvc(assistant)
        joined_fastvc = False
        if fvc is not None and not video and self._is_http_url(link):
            try:
                await fvc.join_and_play(chat_id, link, is_video=False)
                self._fastvc_chats.add(chat_id)
                joined_fastvc = True
            except Exception as exc:
                LOGGER(__name__).warning(f"FastVC join fallback to PyTgCalls in {chat_id}: {exc}")
                await self._leave_fastvc_if_active(assistant, chat_id)
        if not joined_fastvc:
            await self._leave_fastvc_if_active(assistant, chat_id)
            stream = self._build_stream(link, video=bool(video))
            try:
                await assistant.play(chat_id, stream)
            except NoActiveGroupCall:
                raise AssistantErr(_["call_8"])
            except (FileError, FileNotFoundError):
                raise AssistantErr(_["play_14"])
            except TelegramServerError:
                raise AssistantErr(_["call_10"])
            except Exception as exc:
                LOGGER(__name__).error(f"Error joining call in {chat_id}: {exc}")
                err_name = type(exc).__name__.lower()
                if "already" in err_name:
                    raise AssistantErr(_["call_9"])
                if "noactive" in err_name or "groupcall" in err_name:
                    raise AssistantErr(_["call_8"])
                raise AssistantErr(_["call_10"])

        await add_active_chat(chat_id)
        await music_on(chat_id)
        if video:
            await add_active_video_chat(chat_id)
        if await is_autoend():
            counter[chat_id] = {}
            try:
                participants = await self.call_listeners(chat_id)
                if participants is not None:
                    users = len(participants)
                    if users <= 1:
                        autoend[chat_id] = datetime.now() + timedelta(minutes=1)
                    else:
                        autoend.pop(chat_id, None)
            except Exception:
                pass

    async def change_stream(self, client, chat_id):
        async with self._get_lock(chat_id):
            check = db.get(chat_id)
            if not check:
                try:
                    await _clear_(chat_id)
                    if chat_id in self._fastvc_chats:
                        return await self._leave_fastvc_if_active(client, chat_id)
                    return await client.leave_call(chat_id)
                except Exception:
                    return

            now = time.monotonic()
            current_obj_id = id(check[0])
            last_obj_id, last_ts = self._ended_guard.get(chat_id, (0, 0.0))
            if current_obj_id == last_obj_id and (now - last_ts) < 2.0:
                return
            self._ended_guard[chat_id] = (current_obj_id, now)

            popped = None
            loop_count = await get_loop(chat_id)
            try:
                if loop_count == 0:
                    popped = check.pop(0)
                else:
                    loop_count = loop_count - 1
                    await set_loop(chat_id, loop_count)
                await auto_clean(popped)
                if not check:
                    await _clear_(chat_id)
                    if chat_id in self._fastvc_chats:
                        return await self._leave_fastvc_if_active(client, chat_id)
                    return await client.leave_call(chat_id)
            except Exception:
                try:
                    await _clear_(chat_id)
                    if chat_id in self._fastvc_chats:
                        return await self._leave_fastvc_if_active(client, chat_id)
                    return await client.leave_call(chat_id)
                except Exception:
                    return

            self._schedule_prefetch(chat_id)

            queued = check[0]["file"]
            language = await get_lang(chat_id)
            _ = get_string(language)
            title = (check[0]["title"]).title()
            user = check[0]["by"]
            original_chat_id = check[0]["chat_id"]
            streamtype = check[0]["streamtype"]
            videoid = check[0]["vidid"]
            db[chat_id][0]["played"] = 0
            exis = (check[0]).get("old_dur")
            if exis:
                db[chat_id][0]["dur"] = exis
                db[chat_id][0]["seconds"] = check[0]["old_second"]
                db[chat_id][0]["speed_path"] = None
                db[chat_id][0]["speed"] = 1.0
            video = str(streamtype) == "video"
            if video:
                await add_active_video_chat(chat_id)
            else:
                await remove_active_video_chat(chat_id)

            if "live_" in queued:
                n, link = await YouTube.video(videoid, True)
                if n == 0 or not link:
                    return await app.send_message(
                        original_chat_id,
                        text=_["call_6"],
                    )
                await self._leave_fastvc_if_active(client, chat_id)
                stream = self._build_stream(link, video=video)
                try:
                    await client.play(chat_id, stream)
                except Exception:
                    return await app.send_message(
                        original_chat_id,
                        text=_["call_6"],
                    )
                img = await gen_thumb(videoid)
                button = stream_markup(_, chat_id)
                run = await app.send_photo(
                    chat_id=original_chat_id,
                    photo=img,
                    caption=_["stream_1"].format(
                        f"https://t.me/{app.username}?start=info_{videoid}",
                        title[:23],
                        check[0]["dur"],
                        user,
                    ),
                    reply_markup=InlineKeyboardMarkup(button),
                )
                db[chat_id][0]["mystic"] = run
                db[chat_id][0]["markup"] = "tg"
            elif "vid_" in queued:
                mystic = await app.send_message(original_chat_id, _["call_7"])
                try:
                    file_path, direct = await YouTube.download(
                        videoid,
                        mystic,
                        videoid=True,
                        video=video,
                    )
                except Exception:
                    file_path = None
                if not file_path:
                    return await mystic.edit_text(
                        _["call_6"], disable_web_page_preview=True
                    )
                thumb_task = asyncio.create_task(gen_thumb(videoid))
                fvc = self._get_fastvc(client)
                swapped_fastvc = False
                if fvc is not None and not video and self._is_http_url(file_path):
                    try:
                        if chat_id in self._fastvc_chats:
                            await fvc.change_stream(chat_id, file_path, is_video=False)
                        else:
                            await fvc.join_and_play(chat_id, file_path, is_video=False)
                            self._fastvc_chats.add(chat_id)
                        swapped_fastvc = True
                    except Exception as exc:
                        LOGGER(__name__).warning(f"FastVC change_stream fallback in {chat_id}: {exc}")
                        await self._leave_fastvc_if_active(client, chat_id)
                if not swapped_fastvc:
                    await self._leave_fastvc_if_active(client, chat_id)
                    stream = self._build_stream(file_path, video=video)
                    try:
                        await client.play(chat_id, stream)
                    except Exception:
                        thumb_task.cancel()
                        return await app.send_message(
                            original_chat_id,
                            text=_["call_6"],
                        )
                img = await thumb_task
                button = stream_markup(_, chat_id)
                try:
                    await mystic.delete()
                except Exception:
                    pass
                run = await app.send_photo(
                    chat_id=original_chat_id,
                    photo=img,
                    caption=_["stream_1"].format(
                        f"https://t.me/{app.username}?start=info_{videoid}",
                        title[:23],
                        check[0]["dur"],
                        user,
                    ),
                    reply_markup=InlineKeyboardMarkup(button),
                )
                db[chat_id][0]["mystic"] = run
                db[chat_id][0]["markup"] = "stream"
            elif "index_" in queued:
                await self._leave_fastvc_if_active(client, chat_id)
                stream = self._build_stream(videoid, video=(str(streamtype) == "video"))
                try:
                    await client.play(chat_id, stream)
                except Exception:
                    return await app.send_message(
                        original_chat_id,
                        text=_["call_6"],
                    )
                button = stream_markup(_, chat_id)
                run = await app.send_photo(
                    chat_id=original_chat_id,
                    photo=config.STREAM_IMG_URL,
                    caption=format_index_caption(_, queued, check[0]["title"], user),
                    reply_markup=InlineKeyboardMarkup(button),
                )
                db[chat_id][0]["mystic"] = run
                db[chat_id][0]["markup"] = "tg"
            else:
                thumb_task = (
                    asyncio.create_task(gen_thumb(videoid))
                    if videoid not in ("telegram", "soundcloud")
                    else None
                )
                fvc = self._get_fastvc(client)
                swapped_fastvc = False
                if fvc is not None and not video and self._is_http_url(queued):
                    try:
                        if chat_id in self._fastvc_chats:
                            await fvc.change_stream(chat_id, queued, is_video=False)
                        else:
                            await fvc.join_and_play(chat_id, queued, is_video=False)
                            self._fastvc_chats.add(chat_id)
                        swapped_fastvc = True
                    except Exception as exc:
                        LOGGER(__name__).warning(f"FastVC queued fallback in {chat_id}: {exc}")
                        await self._leave_fastvc_if_active(client, chat_id)
                if not swapped_fastvc:
                    await self._leave_fastvc_if_active(client, chat_id)
                    stream = self._build_stream(queued, video=video)
                    try:
                        await client.play(chat_id, stream)
                    except Exception:
                        if thumb_task:
                            thumb_task.cancel()
                        return await app.send_message(
                            original_chat_id,
                            text=_["call_6"],
                        )
                if videoid == "telegram":
                    button = stream_markup(_, chat_id)
                    run = await app.send_photo(
                        chat_id=original_chat_id,
                        photo=config.TELEGRAM_AUDIO_URL
                        if str(streamtype) == "audio"
                        else config.TELEGRAM_VIDEO_URL,
                        caption=_["stream_1"].format(
                            config.SUPPORT_GROUP, title[:23], check[0]["dur"], user
                        ),
                        reply_markup=InlineKeyboardMarkup(button),
                    )
                    db[chat_id][0]["mystic"] = run
                    db[chat_id][0]["markup"] = "tg"
                elif videoid == "soundcloud":
                    button = stream_markup(_, chat_id)
                    run = await app.send_photo(
                        chat_id=original_chat_id,
                        photo=config.SOUNCLOUD_IMG_URL,
                        caption=_["stream_1"].format(
                            config.SUPPORT_GROUP, title[:23], check[0]["dur"], user
                        ),
                        reply_markup=InlineKeyboardMarkup(button),
                    )
                    db[chat_id][0]["mystic"] = run
                    db[chat_id][0]["markup"] = "tg"
                else:
                    img = await thumb_task if thumb_task else await gen_thumb(videoid)
                    button = stream_markup(_, chat_id)
                    run = await app.send_photo(
                        chat_id=original_chat_id,
                        photo=img,
                        caption=_["stream_1"].format(
                            f"https://t.me/{app.username}?start=info_{videoid}",
                            title[:23],
                            check[0]["dur"],
                            user,
                        ),
                        reply_markup=InlineKeyboardMarkup(button),
                    )
                    db[chat_id][0]["mystic"] = run
                    db[chat_id][0]["markup"] = "stream"

    async def ping(self):
        pings = []
        for client in self._active_clients():
            try:
                val = client.ping
                if inspect.isawaitable(val):
                    val = await val
                pings.append(float(val))
            except Exception:
                pass
        if not pings:
            return "0"
        return str(round(sum(pings) / len(pings), 3))

    async def start(self):
        LOGGER(__name__).info("Starting PyTgCalls Client...\n")
        for ub, client in self._client_pairs():
            await client.start()
            if FastVC is not None and self._fastvc_enabled:
                def _make_end_cb(cl):
                    async def _on_end(chat_id: int, _is_video: bool):
                        if chat_id in self._fastvc_chats:
                            await self.change_stream(cl, chat_id)
                    return _on_end

                def _make_disc_cb(cl):
                    async def _on_disc(chat_id: int):
                        if chat_id in self._fastvc_chats:
                            await _clear_(chat_id)
                            await self._leave_fastvc_if_active(cl, chat_id)
                    return _on_disc

                try:
                    self._fastvc_by_client[id(client)] = FastVC(
                        ub,
                        on_stream_end=_make_end_cb(client),
                        on_disconnect=_make_disc_cb(client),
                    )
                    LOGGER(__name__).info("FastVC accelerator enabled for assistant")
                except Exception as exc:
                    LOGGER(__name__).warning(f"FastVC disabled (using PyTgCalls): {exc}")

    async def decorators(self):
        for client in self._active_clients():
            @client.on_update(chat_update(ChatUpdate.Status.LEFT_CALL))
            async def stream_services_handler(_, update: Update):
                if update.chat_id in self._fastvc_chats:
                    return
                await self.stop_stream(update.chat_id)

            @client.on_update(stream_end())
            async def stream_end_handler1(cl, update: Update):
                if not isinstance(update, StreamEnded):
                    return
                if update.chat_id in self._fastvc_chats:
                    return
                await self.change_stream(cl, update.chat_id)


DevSp = Call()
