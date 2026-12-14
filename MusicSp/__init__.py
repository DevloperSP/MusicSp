import asyncio
import sys

# Install uvloop (if available) BEFORE setting the event loop
if sys.platform != "win32":
    try:
        import uvloop
        uvloop.install()
    except Exception:
        pass

# Ensure an active event loop exists on MainThread (Python 3.10 - 3.14 compatible)
try:
    loop = asyncio.get_event_loop()
except RuntimeError:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
else:
    if loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

# Legacy PyTgCalls 0.x patch hook (automatically skipped on PyTgCalls 3.x+)
import MusicSp.core.patch

# --- Original bot imports ---
from MusicSp.core.bot import DevSp
from MusicSp.core.dir import dirr
from MusicSp.core.git import git
from MusicSp.core.userbot import Userbot
from MusicSp.misc import dbb, heroku

from MusicSp.logging import LOGGER


# --- Initialization calls ---
dirr()
git()
dbb()
heroku()


# --- Create bot & userbot instances ---
app = DevSp()
userbot = Userbot()


# --- Platform imports ---
from MusicSp.platforms import *

Apple = AppleAPI()
Carbon = CarbonAPI()
Radio = RadioAPI()
SoundCloud = SoundAPI()
Spotify = SpotifyAPI()
Resso = RessoAPI()
Telegram = TeleAPI()
YouTube = YouTubeAPI()
