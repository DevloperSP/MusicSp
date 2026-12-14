import html
import math

try:
    from pyrogram.enums import ButtonStyle
except ImportError:
    class ButtonStyle:
        PRIMARY = None
        SECONDARY = None
        SUCCESS = None
        DANGER = None
        DEFAULT = None
from pyrogram.types import InlineKeyboardButton

from MusicSp.utils.formatters import time_to_seconds


def track_markup(_, videoid, user_id, channel, fplay):
    buttons = [
        [
            InlineKeyboardButton(
                text=_["P_B_1"],
                callback_data=f"MusicStream {videoid}|{user_id}|a|{channel}|{fplay}",
                 style=ButtonStyle.PRIMARY,
            ),
            InlineKeyboardButton(
                text=_["P_B_2"],
                callback_data=f"MusicStream {videoid}|{user_id}|v|{channel}|{fplay}",
                 style=ButtonStyle.SUCCESS,
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data=f"forceclose {videoid}|{user_id}",
                style=ButtonStyle.DANGER,
            )
        ],
    ]
    return buttons


def stream_markup_timer(_, chat_id, played, dur):
    played_sec = time_to_seconds(played)
    duration_sec = time_to_seconds(dur)
    percentage = (played_sec / duration_sec) * 100 if duration_sec > 0 else 0
    umm = math.floor(percentage)
    if 0 < umm <= 10:
        bar = "◉—————————"
    elif 10 < umm < 20:
        bar = "—◉————————"
    elif 20 <= umm < 30:
        bar = "——◉———————"
    elif 30 <= umm < 40:
        bar = "———◉——————"
    elif 40 <= umm < 50:
        bar = "————◉—————"
    elif 50 <= umm < 60:
        bar = "—————◉————"
    elif 60 <= umm < 70:
        bar = "——————◉———"
    elif 70 <= umm < 80:
        bar = "———————◉——"
    elif 80 <= umm < 95:
        bar = "————————◉—"
    else:
        bar = "—————————◉"
    buttons = [
        [
            InlineKeyboardButton(text="▷", callback_data=f"ADMIN Resume|{chat_id}", style=ButtonStyle.PRIMARY),
            InlineKeyboardButton(text="II", callback_data=f"ADMIN Pause|{chat_id}", style=ButtonStyle.PRIMARY),
            InlineKeyboardButton(text="↻", callback_data=f"ADMIN Replay|{chat_id}", style=ButtonStyle.PRIMARY),
            InlineKeyboardButton(text="‣‣I", callback_data=f"ADMIN Skip|{chat_id}", style=ButtonStyle.SUCCESS),
            InlineKeyboardButton(text="▢", callback_data=f"ADMIN Stop|{chat_id}", style=ButtonStyle.DANGER),
        ],
        [
            InlineKeyboardButton(
                text=f"{played} {bar} {dur}",
                callback_data="GetTimer",
                 style=ButtonStyle.PRIMARY,
            )
        ],
        [
            InlineKeyboardButton(
                text="📻 ғᴍ ʀᴀᴅɪᴏ",
                callback_data=f"FMRADIO|S|{chat_id}|0",
                style=ButtonStyle.SUCCESS,
            ),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style=ButtonStyle.DANGER,
            ),
        ],
    ]
    return buttons


def stream_markup(_, chat_id):
    buttons = [
        [
            InlineKeyboardButton(text="▷", callback_data=f"ADMIN Resume|{chat_id}", style=ButtonStyle.PRIMARY),
            InlineKeyboardButton(text="II", callback_data=f"ADMIN Pause|{chat_id}", style=ButtonStyle.PRIMARY),
            InlineKeyboardButton(text="↻", callback_data=f"ADMIN Replay|{chat_id}", style=ButtonStyle.PRIMARY),
            InlineKeyboardButton(text="‣‣I", callback_data=f"ADMIN Skip|{chat_id}", style=ButtonStyle.SUCCESS),
            InlineKeyboardButton(text="▢", callback_data=f"ADMIN Stop|{chat_id}", style=ButtonStyle.DANGER),
        ],
        [
            InlineKeyboardButton(
                text="📻 ғᴍ ʀᴀᴅɪᴏ",
                callback_data=f"FMRADIO|S|{chat_id}|0",
                style=ButtonStyle.SUCCESS,
            ),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style=ButtonStyle.DANGER,
            ),
        ],
    ]
    return buttons


def playlist_markup(_, videoid, user_id, ptype, channel, fplay):
    buttons = [
        [
            InlineKeyboardButton(
                text=_["P_B_1"],
                callback_data=f"DevSpPlaylists {videoid}|{user_id}|{ptype}|a|{channel}|{fplay}",
                 style=ButtonStyle.PRIMARY,
            ),
            InlineKeyboardButton(
                text=_["P_B_2"],
                callback_data=f"DevSpPlaylists {videoid}|{user_id}|{ptype}|v|{channel}|{fplay}",
                 style=ButtonStyle.SUCCESS,
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data=f"forceclose {videoid}|{user_id}",
                style=ButtonStyle.DANGER,
            ),
        ],
    ]
    return buttons


def livestream_markup(_, videoid, user_id, mode, channel, fplay):
    buttons = [
        [
            InlineKeyboardButton(
                text=_["P_B_3"],
                callback_data=f"LiveStream {videoid}|{user_id}|{mode}|{channel}|{fplay}",
                 style=ButtonStyle.PRIMARY,
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data=f"forceclose {videoid}|{user_id}",
                style=ButtonStyle.DANGER,
            ),
        ],
    ]
    return buttons


def slider_markup(_, videoid, user_id, query, query_type, channel, fplay):
    query = f"{query[:20]}"
    buttons = [
        [
            InlineKeyboardButton(
                text=_["P_B_1"],
                callback_data=f"MusicStream {videoid}|{user_id}|a|{channel}|{fplay}",
                 style=ButtonStyle.PRIMARY,
            ),
            InlineKeyboardButton(
                text=_["P_B_2"],
                callback_data=f"MusicStream {videoid}|{user_id}|v|{channel}|{fplay}",
                 style=ButtonStyle.SUCCESS,
            ),
        ],
        [
            InlineKeyboardButton(
                text="◁",
                callback_data=f"slider B|{query_type}|{query}|{user_id}|{channel}|{fplay}",
                 style=ButtonStyle.PRIMARY,
            ),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data=f"forceclose {query}|{user_id}",
                style=ButtonStyle.DANGER,
            ),
            InlineKeyboardButton(
                text="▷",
                callback_data=f"slider F|{query_type}|{query}|{user_id}|{channel}|{fplay}",
                 style=ButtonStyle.PRIMARY,
            ),
        ],
    ]
    return buttons


def format_index_caption(_, queued, title, user):
    if str(queued) == "index_radio":
        safe_title = html.escape(str(title or "Indian FM Radio"))
        return (
            f"📻 <b>ʟɪᴠᴇ ғᴍ ʀᴀᴅɪᴏ sᴛʀᴇᴀᴍɪɴɢ</b>\n\n"
            f"🎙 <b>ᴄʜᴀɴɴᴇʟ :</b> {safe_title}\n"
            f"⏱ <b>ᴅᴜʀᴀᴛɪᴏɴ :</b> ʟɪᴠᴇ ғᴍ\n"
            f"🎧 <b>ʀᴇǫᴜᴇsᴛᴇᴅ ʙʏ :</b> {user}"
        )
    return _["stream_2"].format(user)


def fm_states_markup(_, chat_id, states, page, total_pages):
    buttons = []
    row = []
    for skey, sname, count in states:
        label = f"📍 {sname} ({count})" if count else f"📍 {sname}"
        row.append(
            InlineKeyboardButton(
                text=label,
                callback_data=f"FMRADIO|C|{chat_id}|{skey}|0",
                style=ButtonStyle.PRIMARY,
            )
        )
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    nav_row = []
    if page > 0:
        nav_row.append(
            InlineKeyboardButton(
                text="◁ ᴘʀᴇᴠ",
                callback_data=f"FMRADIO|S|{chat_id}|{page - 1}",
                style=ButtonStyle.PRIMARY,
            )
        )
    nav_row.append(
        InlineKeyboardButton(
            text=_["CLOSE_BUTTON"],
            callback_data="close",
            style=ButtonStyle.DANGER,
        )
    )
    if page + 1 < total_pages:
        nav_row.append(
            InlineKeyboardButton(
                text="ɴᴇxᴛ ▷",
                callback_data=f"FMRADIO|S|{chat_id}|{page + 1}",
                style=ButtonStyle.PRIMARY,
            )
        )
    buttons.append(nav_row)
    return buttons


def fm_channels_markup(_, chat_id, state_key, channels, page, total_pages):
    buttons = []
    for st in channels:
        buttons.append(
            [
                InlineKeyboardButton(
                    text=f"📻 {st.name}",
                    callback_data=f"FMRADIO|P|{chat_id}|{state_key}|{st.sid}",
                    style=ButtonStyle.PRIMARY,
                )
            ]
        )

    nav_row = []
    if page > 0:
        nav_row.append(
            InlineKeyboardButton(
                text="◁ ᴘʀᴇᴠ",
                callback_data=f"FMRADIO|C|{chat_id}|{state_key}|{page - 1}",
                style=ButtonStyle.PRIMARY,
            )
        )
    nav_row.append(
        InlineKeyboardButton(
            text=f"⬅️ {_['BACK_BUTTON']}",
            callback_data=f"FMRADIO|S|{chat_id}|0",
            style=ButtonStyle.SUCCESS,
        )
    )
    if page + 1 < total_pages:
        nav_row.append(
            InlineKeyboardButton(
                text="ɴᴇxᴛ ▷",
                callback_data=f"FMRADIO|C|{chat_id}|{state_key}|{page + 1}",
                style=ButtonStyle.PRIMARY,
            )
        )
    buttons.append(nav_row)
    buttons.append(
        [
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style=ButtonStyle.DANGER,
            )
        ]
    )
    return buttons
