from pyrogram import Client, filters
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message
from pyrogram.enums import ParseMode
from MusicSp import app
import config

@app.on_message(filters.command("privacy"))
async def privacy(client, message: Message):
    bot_name = getattr(app, "mention", "MusicSp")
    text = (
        f"🔒 <b>Privacy Policy for {bot_name} !</b>\n\n"
        f"Your privacy is important to us. To learn more about how we collect, use, and protect your data, "
        f'please review our Privacy Policy here: <a href="{config.PRIVACY_LINK}">Privacy Policy</a>.\n\n'
        f'If you have any questions or concerns, feel free to reach out to our <a href="{config.SUPPORT_GROUP}">support team</a>.'
    )
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "View Privacy Policy", url=config.SUPPORT_GROUP
                )
            ]
        ]
    )
    await message.reply_text(
        text,
        reply_markup=keyboard,
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )

