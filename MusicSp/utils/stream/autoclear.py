import os

from config import autoclean


async def auto_clean(popped):
    try:
        rem = popped["file"]
        autoclean.remove(rem)
        count = autoclean.count(rem)
        if count == 0:
            if all(tag not in str(rem) for tag in ("vid_", "live_", "index_")) and not str(rem).startswith("http"):
                try:
                    os.remove(rem)
                except:
                    pass
    except:
        pass
