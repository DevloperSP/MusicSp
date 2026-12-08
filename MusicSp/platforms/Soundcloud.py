import asyncio
from os import path

from yt_dlp import YoutubeDL

from MusicSp.utils.formatters import seconds_to_min


class SoundAPI:
    def __init__(self):
        self.opts = {
            "outtmpl": "downloads/%(id)s.%(ext)s",
            "format": "best",
            "retries": 3,
            "nooverwrites": False,
            "continuedl": True,
            "quiet": True,
            "no_warnings": True,
        }

    async def valid(self, link: str):
        return "soundcloud" in link

    async def download(self, url):
        def _dl():
            with YoutubeDL(self.opts) as d:
                return d.extract_info(url)

        try:
            info = await asyncio.get_running_loop().run_in_executor(None, _dl)
        except Exception:
            return False
        xyz = path.join("downloads", f"{info['id']}.{info['ext']}")
        duration_min = seconds_to_min(info["duration"])
        track_details = {
            "title": info["title"],
            "duration_sec": info["duration"],
            "duration_min": duration_min,
            "uploader": info["uploader"],
            "filepath": xyz,
        }
        return track_details, xyz
