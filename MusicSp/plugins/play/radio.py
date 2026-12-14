import asyncio
import html
from types import SimpleNamespace

from pyrogram import filters
from pyrogram.enums import ChatMemberStatus, ChatType
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message
from pytgcalls.exceptions import NoActiveGroupCall, NotInCallError

import config
from MusicSp import Radio, app
from MusicSp.core.call import DevSp
from MusicSp.misc import SUDOERS, db
from MusicSp.utils.database import (
    get_authuser_names,
    get_cmode,
    is_active_chat,
    is_maintenance,
    music_on,
    remove_active_chat,
    remove_active_video_chat,
    set_loop,
)
from MusicSp.utils.decorators.language import language, languageCB
from MusicSp.utils.decorators.play import ensure_assistant_in_chat
from MusicSp.utils.exceptions import AssistantErr
from MusicSp.utils.formatters import int_to_alpha
from MusicSp.utils.inline import (
    fm_channels_markup,
    fm_states_markup,
    format_index_caption,
    stream_markup,
)
from MusicSp.utils.logger import play_logs
from MusicSp.utils.stream.autoclear import auto_clean
from MusicSp.utils.stream.queue import put_queue_index
from config import BANNED_USERS, SUPPORT_GROUP, adminlist

_STATES_PER_PAGE = 10
_CHANNELS_PER_PAGE = 8
_fm_chat_locks: dict[int, asyncio.Lock] = {}


def _get_fm_lock(chat_id: int) -> asyncio.Lock:
    lock = _fm_chat_locks.get(chat_id)
    if lock is None:
        lock = asyncio.Lock()
        _fm_chat_locks[chat_id] = lock
    return lock


async def is_admin_or_auth(group_chat_id: int, user_id: int) -> bool:
    """Allow Sudoers, group admins (with manage VC / owner), and group /auth users."""
    if not user_id:
        return False
    if user_id in SUDOERS:
        return True

    cached = adminlist.get(group_chat_id)
    if cached and user_id in cached:
        return True

    try:
        token = await int_to_alpha(user_id)
        auth_users = await get_authuser_names(group_chat_id)
        if token in auth_users:
            return True
    except Exception:
        pass

    try:
        member = await app.get_chat_member(group_chat_id, user_id)
        if member.status == ChatMemberStatus.OWNER:
            return True
        if member.privileges and member.privileges.can_manage_video_chats:
            return True
    except Exception:
        pass

    return False


def _states_header(page: int, total_pages: int, total_states: int) -> str:
    return (
        f"📻 <b>ɪɴᴅɪᴀɴ ғᴍ ʀᴀᴅɪᴏ — sᴇʟᴇᴄᴛ ʀᴇɢɪᴏɴ / sᴛᴀᴛᴇ</b>\n\n"
        f"❖ ᴀᴠᴀɪʟᴀʙʟᴇ ʀᴇɢɪᴏɴs : <code>{total_states}</code>  •  ᴘᴀɢᴇ <code>{page + 1}/{total_pages}</code>\n"
        f"<i>ᴏɴʟʏ ɢʀᴏᴜᴘ ᴀᴅᴍɪɴs & ᴀᴜᴛʜ ᴜsᴇʀs ᴄᴀɴ sᴛᴀʀᴛ ᴏʀ sᴡɪᴛᴄʜ ғᴍ.</i>"
    )


def _channels_header(state_name: str, page: int, total_pages: int, total_channels: int) -> str:
    return (
        f"📻 <b>{html.escape(state_name)} — ғᴍ ᴄʜᴀɴɴᴇʟs</b>\n\n"
        f"❖ ᴄʜᴀɴɴᴇʟs : <code>{total_channels}</code>  •  ᴘᴀɢᴇ <code>{page + 1}/{total_pages}</code>\n"
        f"<i>ᴛᴀᴘ ᴀɴʏ ᴄʜᴀɴɴᴇʟ ᴛᴏ ᴘʟᴀʏ ɪᴍᴍᴇᴅɪᴀᴛᴇʟʏ ɪɴ ᴠᴏɪᴄᴇᴄʜᴀᴛ.</i>"
    )


@app.on_message(
    filters.command(["radio", "fm", "cradio", "cfm"]) & filters.group & ~BANNED_USERS
)
@language
async def radio_menu_command(client, message: Message, _):
    if await is_maintenance() is False:
        if not message.from_user or message.from_user.id not in SUDOERS:
            return await message.reply_text(
                text=f"{app.mention} ɪs ᴜɴᴅᴇʀ ᴍᴀɪɴᴛᴇɴᴀɴᴄᴇ, ᴠɪsɪᴛ <a href={SUPPORT_GROUP}>sᴜᴘᴘᴏʀᴛ ᴄʜᴀᴛ</a>.",
                disable_web_page_preview=True,
            )

    if message.sender_chat:
        return await message.reply_text(_["general_3"])

    if not await is_admin_or_auth(message.chat.id, message.from_user.id):
        return await message.reply_text(_["admin_14"])

    cmd = message.command[0].lower()
    if cmd.startswith("c"):
        chat_id = await get_cmode(message.chat.id)
        if chat_id is None:
            return await message.reply_text(_["setting_7"])
        try:
            await app.get_chat(chat_id)
        except Exception:
            return await message.reply_text(_["cplay_4"])
    else:
        chat_id = message.chat.id

    try:
        await message.delete()
    except Exception:
        pass

    states, total_pages, total_states = await Radio.get_states(page=0, per_page=_STATES_PER_PAGE)
    buttons = fm_states_markup(_, chat_id, states, 0, total_pages)
    await message.reply_text(
        _states_header(0, total_pages, total_states),
        reply_markup=InlineKeyboardMarkup(buttons),
    )


@app.on_callback_query(filters.regex(r"^FMRADIO\|") & ~BANNED_USERS)
@languageCB
async def fm_radio_callback(client, CallbackQuery, _):
    parts = CallbackQuery.data.strip().split("|")
    if len(parts) < 4:
        return await CallbackQuery.answer("Invalid FM request.", show_alert=True)

    action = parts[1]
    try:
        chat_id = int(parts[2])
    except ValueError:
        return await CallbackQuery.answer("Invalid chat target.", show_alert=True)

    group_chat_id = CallbackQuery.message.chat.id
    user = CallbackQuery.from_user
    if not user:
        return await CallbackQuery.answer(_["general_3"], show_alert=True)

    if await is_maintenance() is False and user.id not in SUDOERS:
        return await CallbackQuery.answer("Bot is under maintenance.", show_alert=True)

    if CallbackQuery.message.chat.type != ChatType.PRIVATE:
        if not await is_admin_or_auth(group_chat_id, user.id):
            return await CallbackQuery.answer(
                "❖ Only group Admins and Authorized users can control FM Radio.",
                show_alert=True,
            )

    if action == "S":
        page = int(parts[3]) if parts[3].isdigit() else 0
        await CallbackQuery.answer()
        states, total_pages, total_states = await Radio.get_states(
            page=page, per_page=_STATES_PER_PAGE
        )
        buttons = fm_states_markup(_, chat_id, states, page, total_pages)
        text = _states_header(page, total_pages, total_states)
        if CallbackQuery.message.photo:
            return await CallbackQuery.message.reply_text(
                text, reply_markup=InlineKeyboardMarkup(buttons)
            )
        return await CallbackQuery.edit_message_text(
            text, reply_markup=InlineKeyboardMarkup(buttons)
        )

    if action == "C" and len(parts) >= 5:
        state_key = parts[3]
        page = int(parts[4]) if parts[4].isdigit() else 0
        await CallbackQuery.answer()
        state_name, channels, total_pages, total_channels = await Radio.get_channels(
            state_key, page=page, per_page=_CHANNELS_PER_PAGE
        )
        if not channels:
            states, s_pages, s_total = await Radio.get_states(page=0, per_page=_STATES_PER_PAGE)
            return await CallbackQuery.edit_message_text(
                _states_header(0, s_pages, s_total),
                reply_markup=InlineKeyboardMarkup(fm_states_markup(_, chat_id, states, 0, s_pages)),
            )
        buttons = fm_channels_markup(_, chat_id, state_key, channels, page, total_pages)
        return await CallbackQuery.edit_message_text(
            _channels_header(state_name, page, total_pages, total_channels),
            reply_markup=InlineKeyboardMarkup(buttons),
        )

    if action == "P" and len(parts) >= 5:
        state_key = parts[3]
        sid = parts[4]
        station = await Radio.get_station(state_key, sid)
        if not station:
            await CallbackQuery.answer("Station not found, refreshing...", show_alert=True)
            states, s_pages, s_total = await Radio.get_states(page=0, per_page=_STATES_PER_PAGE)
            return await CallbackQuery.edit_message_text(
                _states_header(0, s_pages, s_total),
                reply_markup=InlineKeyboardMarkup(fm_states_markup(_, chat_id, states, 0, s_pages)),
            )

        await CallbackQuery.answer(f"📻 Tuning {station.name}...")
        async with _get_fm_lock(chat_id):
            await CallbackQuery.edit_message_text(
                f"📻 <b>ᴛᴜɴɪɴɢ ғᴍ sᴛᴀᴛɪᴏɴ...</b>\n\n"
                f"🎙 <b>ᴄʜᴀɴɴᴇʟ :</b> {html.escape(station.name)}\n"
                f"📍 <b>ʀᴇɢɪᴏɴ :</b> {html.escape(station.state_name)}"
            )

            resolved_url = await Radio.probe_stream(station.url)
            if not resolved_url:
                retry_markup = InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton(
                                text=f"⬅️ Back to {station.state_name}",
                                callback_data=f"FMRADIO|C|{chat_id}|{state_key}|0",
                            )
                        ],
                        [InlineKeyboardButton(text=_["CLOSE_BUTTON"], callback_data="close")],
                    ]
                )
                return await CallbackQuery.edit_message_text(
                    f"❌ <b>{html.escape(station.name)}</b> is currently offline or unreachable.\n\n"
                    f"Please select another station.",
                    reply_markup=retry_markup,
                )

            station_title = f"{station.name} ({station.state_name})"
            active = await is_active_chat(chat_id)
            replaced = False

            if active:
                old_queue = db.get(chat_id)
                old_first = old_queue[0] if old_queue else None
                try:
                    await DevSp.skip_stream(chat_id, resolved_url, video=False)
                    await set_loop(chat_id, 0)
                    await music_on(chat_id)
                    await remove_active_video_chat(chat_id)
                    if db.get(chat_id):
                        popped = db[chat_id].pop(0)
                        await auto_clean(popped)
                    if old_first and old_first.get("mystic"):
                        try:
                            await old_first["mystic"].delete()
                        except Exception:
                            pass
                    await put_queue_index(
                        chat_id,
                        group_chat_id,
                        "index_radio",
                        station_title,
                        "Live FM",
                        user.mention,
                        station.url,
                        "audio",
                        forceplay=True,
                    )
                    replaced = True
                except (NoActiveGroupCall, NotInCallError):
                    await remove_active_video_chat(chat_id)
                    await remove_active_chat(chat_id)
                    active = False
                except Exception as exc:
                    ex_type = type(exc).__name__
                    err = exc if isinstance(exc, AssistantErr) else _["general_2"].format(ex_type)
                    return await CallbackQuery.edit_message_text(str(err))

            if not replaced:
                target_chat = CallbackQuery.message.chat
                if chat_id != group_chat_id:
                    try:
                        target_chat = await app.get_chat(chat_id)
                    except Exception:
                        pass
                ok = await ensure_assistant_in_chat(
                    chat_id, target_chat, CallbackQuery.message.reply_text, _
                )
                if not ok:
                    try:
                        await CallbackQuery.message.delete()
                    except Exception:
                        pass
                    return

                db[chat_id] = []
                try:
                    await DevSp.join_call(
                        chat_id,
                        group_chat_id,
                        resolved_url,
                        video=False,
                    )
                except Exception as exc:
                    ex_type = type(exc).__name__
                    err = exc if isinstance(exc, AssistantErr) else _["general_2"].format(ex_type)
                    return await CallbackQuery.edit_message_text(str(err))

                await put_queue_index(
                    chat_id,
                    group_chat_id,
                    "index_radio",
                    station_title,
                    "Live FM",
                    user.mention,
                    station.url,
                    "audio",
                    forceplay=True,
                )

            try:
                await CallbackQuery.message.delete()
            except Exception:
                pass

            buttons = stream_markup(_, chat_id)
            run = await app.send_photo(
                chat_id=group_chat_id,
                photo=config.STREAM_IMG_URL,
                caption=format_index_caption(_, "index_radio", station_title, user.mention),
                reply_markup=InlineKeyboardMarkup(buttons),
            )
            if db.get(chat_id):
                db[chat_id][0]["mystic"] = run
                db[chat_id][0]["markup"] = "tg"

            try:
                await play_logs(
                    SimpleNamespace(
                        chat=CallbackQuery.message.chat,
                        from_user=user,
                        text=f"/radio {station_title}",
                    ),
                    streamtype="FM Radio",
                )
            except Exception:
                pass
