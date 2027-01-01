import asyncio
import importlib
import importlib.util
import os
import sys


def _load_lock_module():
    spec = importlib.util.spec_from_file_location(
        "_musicsp_process_lock",
        os.path.join(os.path.dirname(__file__), "utils", "process_lock.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


if __name__ == "__main__":
    _lock_mod = _load_lock_module()
    if not _lock_mod.acquire_instance_lock():
        existing_pid = _lock_mod.read_locked_pid()
        print(
            f"[MusicSp] Duplicate process prevented: another MusicSp instance is already running (PID {existing_pid}).",
            file=sys.stderr,
        )
        sys.exit(1)

# Ensure uvloop and event loop are configured BEFORE importing pytgcalls or plugins
if sys.platform != "win32":
    try:
        import uvloop
        uvloop.install()
    except Exception:
        pass

try:
    loop = asyncio.get_event_loop()
except RuntimeError:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
else:
    if loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

from pyrogram import idle
from pytgcalls.exceptions import NoActiveGroupCall

import config
from MusicSp import LOGGER, YouTube, app, userbot
from MusicSp.core.call import DevSp
from MusicSp.misc import sudo, system_check
from MusicSp.plugins import ALL_MODULES
from MusicSp.utils.database import get_banned_users, get_gbanned
from MusicSp.utils.process_lock import release_instance_lock
from config import BANNED_USERS


async def init():
    if (
        not config.STRING1
        and not config.STRING2
        and not config.STRING3
        and not config.STRING4
        and not config.STRING5
    ):
        LOGGER(__name__).error("Assistant client variables not defined, exiting...")
        exit()
    await sudo()
    try:
        users = await get_gbanned()
        for user_id in users:
            BANNED_USERS.add(user_id)
        users = await get_banned_users()
        for user_id in users:
            BANNED_USERS.add(user_id)
    except Exception:
        pass
    await app.start()
    YouTube.start_heartbeat()
    for all_module in ALL_MODULES:
        importlib.import_module("MusicSp.plugins" + all_module)
    LOGGER("MusicSp.plugins").info("Successfully Imported Modules...")
    await userbot.start()
    await DevSp.start()
    try:
        await asyncio.wait_for(
            DevSp.stream_call("https://te.legra.ph/file/29f784eb49d230ab62e9e.mp4"),
            timeout=6,
        )
    except NoActiveGroupCall:
        LOGGER("MusicSp").warning(
            "Videochat not active in log group. Bot is ready to join group voice chats on command."
        )
    except Exception:
        pass
    await DevSp.decorators()
    LOGGER("MusicSp").info(
        "MusicSp Started Successfully.\n\nDon't forget to visit @MusicSp"
    )
    asyncio.create_task(system_check())
    await idle()
    await YouTube.stop_heartbeat()
    await app.stop()
    await userbot.stop()
    LOGGER("MusicSp").info("Stopping Devloper Sparrow Bot...")


if __name__ == "__main__":
    try:
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
        loop.run_until_complete(init())
    finally:
        release_instance_lock()
