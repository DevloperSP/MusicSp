import asyncio
from datetime import datetime
from pyrogram.enums import ChatType
from pytgcalls.exceptions import NoActiveGroupCall, NotInCallError
import config
from MusicSp import app
from MusicSp.misc import db
from MusicSp.core.call import DevSp, autoend, counter
from MusicSp.utils.database import get_client, set_loop, is_active_chat, is_autoend, is_autoleave
import logging


def _schedule_bg(coro):
    try:
        asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        asyncio.get_event_loop().create_task(coro)


async def auto_leave():
    while not await asyncio.sleep(900):
        from MusicSp.core.userbot import assistants
        ender = await is_autoleave()
        if not ender:
            continue
        for num in assistants:
            client = await get_client(num)
            left = 0
            try:
                async for i in client.get_dialogs():
                    if i.chat.type in [
                        ChatType.SUPERGROUP,
                        ChatType.GROUP,
                        ChatType.CHANNEL,
                    ]:
                        if (
                            i.chat.id != config.LOG_GROUP_ID
                            and i.chat.id != -1002016928980 and i.chat.id != -1002200386150 and i.chat.id != -1001397779415
                        ):
                            if left == 20:
                                continue
                            if not await is_active_chat(i.chat.id):
                                try:
                                    await client.leave_chat(i.chat.id)
                                    left += 1
                                except Exception as e:
                                    logging.error(f"Error leaving chat {i.chat.id}: {e}")
                                    continue
            except Exception as e:
                logging.error(f"Error processing dialogs: {e}")

_schedule_bg(auto_leave())
                    
async def auto_end():
    global autoend, counter
    while True:
        await asyncio.sleep(60)
        try:
            ender = await is_autoend()
            if not ender:
                continue
            chatss = list(autoend.keys())
            keys_to_remove = []
            nocall = False
            for chat_id in chatss:
                timer = autoend.get(chat_id)
                if isinstance(timer, datetime) and datetime.now() < timer:
                    continue
                try:
                    participants = await DevSp.call_listeners(chat_id)
                    if participants is None:
                        continue
                    users = len(participants)
                except (NoActiveGroupCall, NotInCallError):
                    users = 1
                    nocall = True
                except Exception:
                    users = 100
                if users > 1:
                    keys_to_remove.append(chat_id)
                    continue
                if users <= 1:
                    await set_loop(chat_id, 0)
                    keys_to_remove.append(chat_id)
                    try:
                        await db[chat_id][0]["mystic"].delete()
                    except Exception:
                        pass
                    try:
                        await DevSp.stop_stream(chat_id)
                    except Exception:
                        pass
                    try:
                        if not nocall:
                            await app.send_message(chat_id, "» ʙᴏᴛ ᴀᴜᴛᴏᴍᴀᴛɪᴄᴀʟʟʏ ʟᴇғᴛ ᴠɪᴅᴇᴏᴄʜᴀᴛ ʙᴇᴄᴀᴜsᴇ ɴᴏ ᴏɴᴇ ᴡᴀs ʟɪsᴛᴇɴɪɴɢ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.")
                    except Exception:
                        pass
            for chat_id in keys_to_remove:
                autoend.pop(chat_id, None)
        except Exception as e:
            logging.info(e)

_schedule_bg(auto_end())
