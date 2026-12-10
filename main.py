import asyncio
import os
import random
import re
import sqlite3
from aiohttp import web
from telethon import TelegramClient, events
from telethon.sessions import StringSession

# --- Render Environment Variables မှ အချက်အလက်များ ယူခြင်း ---
API_ID = int(os.environ.get("API_ID", 0))
API_HASH = os.environ.get("API_HASH", "")
SESSION_STRING = os.environ.get("SESSION_STRING", "")

source_group = 'https://t.me/sel_msg'

# Default Settings (Command ဖြင့် အချိန်မရွေး ပြောင်းလဲနိုင်သည်)
DEFAULT_TARGET_GROUP = -1001234567890
DEFAULT_TARGET_TOPIC = None

DEFAULT_TARGETS = {
    9053799099: "ကိုမေကိုပြန်လိုးသူ",
}

client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

saved_messages = []
message_queue = []

# --- Database စနစ် ---
conn = sqlite3.connect('targets.db')
cursor = conn.cursor()
cursor.execute('''
    CREATE TABLE IF NOT EXISTS target_users (
        user_id INTEGER PRIMARY KEY,
        display_name TEXT
    )
''')
cursor.execute('''
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )
''')

for uid, name in DEFAULT_TARGETS.items():
    cursor.execute("INSERT OR IGNORE INTO target_users (user_id, display_name) VALUES (?, ?)", (uid, name))

cursor.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('target_group', ?)", (str(DEFAULT_TARGET_GROUP),))
cursor.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('target_topic', ?)", (str(DEFAULT_TARGET_TOPIC or ""),))
conn.commit()

# --- Database Helper Functions ---
def get_setting(key: str) -> str:
    cursor.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = cursor.fetchone()
    return row[0] if row else ""

def set_setting(key: str, value: str):
    cursor.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()

def get_target_config() -> tuple[int, int | None]:
    gp_str = get_setting('target_group')
    tp_str = get_setting('target_topic')
    gp_id = int(gp_str) if gp_str and gp_str.lstrip('-').isdigit() else None
    tp_id = int(tp_str) if tp_str and tp_str.isdigit() else None
    return gp_id, tp_id

def get_all_targets() -> dict:
    cursor.execute("SELECT user_id, display_name FROM target_users")
    return {row[0]: row[1] for row in cursor.fetchall()}

def add_target(user_id: int, name: str):
    cursor.execute("INSERT OR REPLACE INTO target_users (user_id, display_name) VALUES (?, ?)", (user_id, name))
    conn.commit()

def remove_target(user_id: int) -> bool:
    cursor.execute("DELETE FROM target_users WHERE user_id = ?", (user_id,))
    conn.commit()
    return cursor.rowcount > 0

# --- စာသား သန့်စင်ခြင်းနှင့် Queue စနစ် ---
def clean_caption_links(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r'https?://\S+|www\.\S+', '', text)
    text = re.sub(r'(?:^|\s)t\.me/\S+', '', text)
    text = re.sub(r'@\w+', '', text)
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join([line for line in lines if line]).strip()

def append_mention(text: str, user_id: int, display_name: str = "Member") -> str:
    name = display_name if display_name else "Member"
    mention = f"[{name}](tg://user?id={user_id})"
    return f"{text}\n\n{mention}" if text else mention

def get_next_message() -> str | None:
    global message_queue
    if not saved_messages:
        return None
    if not message_queue:
        message_queue = saved_messages.copy()
        random.shuffle(message_queue)
        print(f"🔄 စာသား ({len(message_queue)}) ကြောင်းကို အသစ်ပြန်မွှေလိုက်ပါပြီ။")
    return message_queue.pop()

async def load_source_messages():
    global saved_messages, message_queue
    temp_list = []
    print("Source Group မှ စာသားများကို ရယူနေပါသည်...")
    async for message in client.iter_messages(source_group):
        raw_text = message.raw_text or ""
        cleaned_text = clean_caption_links(raw_text)
        if cleaned_text:
            temp_list.append(cleaned_text)
    saved_messages = temp_list
    message_queue = []
    print(f"စုစုပေါင်း စာသား ({len(saved_messages)}) ကြောင်း ရရှိထားပါသည်။")

# --- .sel Command များ ---
@client.on(events.NewMessage(outgoing=True, pattern=r'^\.sel(add|del|list|reload|gp|info)(?:\s+(.*))?$'))
async def command_handler(event):
    cmd = event.pattern_match.group(1)
    args = (event.pattern_match.group(2) or "").strip()

    if cmd == "gp":
        parts = args.split()
        if not parts or not parts[0].lstrip('-').isdigit():
            await event.edit(
                "ပုံစံမှားနေပါသည်။\n"
                "• Group ချည်းပဲဆိုလျှင်: `.selgp -1001234567890`\n"
                "• Topic ပါထည့်လိုလျှင်: `.selgp -1001234567890 123`"
            )
            return

        gp_id = parts[0]
        tp_id = parts[1] if len(parts) > 1 and parts[1].isdigit() else ""

        set_setting('target_group', gp_id)
        set_setting('target_topic', tp_id)

        topic_text = f"Topic ID: `{tp_id}`" if tp_id else "Topic: အားလုံး (All Topics)"
        await event.edit(f"✅ Target Group ပြောင်းလဲပြီးပါပြီ:\nGroup ID: `{gp_id}`\n{topic_text}")

    elif cmd == "add":
        parts = args.split(maxsplit=1)
        if len(parts) < 2 or not parts[0].isdigit():
            await event.edit("ပုံစံမှားနေပါသည်။ ဥပမာ - `.seladd 9053799099 နာမည်`")
            return
        uid = int(parts[0])
        name = parts[1].strip()
        add_target(uid, name)
        await event.edit(f"✅ စာရင်းထဲ ထည့်ပြီးပါပြီ:\nID: `{uid}`\nName: **{name}**")

    elif cmd == "del":
        if not args.isdigit():
            await event.edit("ဖျက်လိုသော ID ထည့်ပါ။ ဥပမာ - `.seldel 9053799099`")
            return
        uid = int(args)
        if remove_target(uid):
            await event.edit(f"🗑️ ID `{uid}` ကို စာရင်းမှ ဖျက်လိုက်ပါပြီ။")
        else:
            await event.edit(f"⚠️ ID `{uid}` ကို စာရင်းထဲတွင် မတွေ့ပါ။")

    elif cmd == "list":
        targets = get_all_targets()
        if not targets:
            await event.edit("လက်ရှိ စာရင်းထဲတွင် မည်သူမျှ မရှိသေးပါ။")
            return
        lines = ["📋 **လက်ရှိ စောင့်ကြည့်နေသော စာရင်း:**\n"]
        for uid, name in targets.items():
            lines.append(f"- `{uid}` : {name}")
        await event.edit("\n".join(lines))

    elif cmd == "info":
        gp_id, tp_id = get_target_config()
        targets = get_all_targets()
        tp_display = f"`{tp_id}`" if tp_id else "All Topics"
        await event.edit(
            f"⚙️ **လက်ရှိ Settings အခြေအနေ**\n"
            f"• Target Group: `{gp_id}`\n"
            f"• Target Topic: {tp_display}\n"
            f"• စောင့်ကြည့်နေသူ: `{len(targets)}` ဦး\n"
            f"• ကျန်ရှိနေသော စာသား Queue: `{len(message_queue)} / {len(saved_messages)}` ကြောင်း"
        )

    elif cmd == "reload":
        await event.edit("🔄 စာသားများကို ပြန်လည်ရယူနေပါသည်...")
        await load_source_messages()
        await event.edit(f"✅ စာသား ({len(saved_messages)}) ကြောင်း အသစ်ရယူပြီးပါပြီ။")

# --- Target Group & Topic စောင့်ကြည့်ခြင်း ---
@client.on(events.NewMessage())
async def auto_reply_handler(event):
    if event.out or not event.is_group:
        return

    target_gp, target_tp = get_target_config()
    if not target_gp or event.chat_id != target_gp:
        return

    if target_tp is not None:
        msg_topic_id = None
        if event.reply_to:
            if getattr(event.reply_to, 'forum_topic', False):
                msg_topic_id = event.reply_to.reply_to_top_id or event.reply_to.reply_to_msg_id
        if msg_topic_id is None:
            msg_topic_id = 1

        if msg_topic_id != target_tp:
            return

    targets = get_all_targets()
    sender_id = event.sender_id
    if sender_id not in targets or not saved_messages:
        return

    next_text = get_next_message()
    if not next_text:
        return

    display_name = targets[sender_id]
    final_text = append_mention(next_text, sender_id, display_name)

    try:
        await asyncio.sleep(2)
        await event.reply(final_text, parse_mode='md')
    except Exception as e:
        print(f"Error: {e}")

# --- Render Web Service အတွက် Dummy Web Server ---
async def health_check(request):
    return web.Response(text="Bot is running!")

async def start_web_server():
    app = web.Application()
    app.router.add_get('/', health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    print(f"Web server started on port {port}")

async def main():
    await start_web_server()
    await client.start()
    await load_source_messages()
    print("Userbot စတင် အလုပ်လုပ်နေပါပြီ...")
    await client.run_until_disconnected()

if __name__ == '__main__':
    asyncio.run(main())
