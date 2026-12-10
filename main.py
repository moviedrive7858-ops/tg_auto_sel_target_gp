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
DEFAULT_TARGET_GROUP = -1001234567890  # သင့် Target Group ID ထည့်ပါ (ဥပမာ -100...)
DEFAULT_TARGET_TOPIC = None            # Topic ID ရှိလျှင် ဂဏန်းထည့်ပါ (မရှိလျှင် None)

DEFAULT_TARGETS = {
    9053799099: "ကိုမေကိုပြန်လိုးသူ",
}

client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

saved_messages = []
message_queue = []  # တစ်ပတ်မပြည့်မချင်း စာမထပ်စေရန် Queue စနစ်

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
    """စာသားအားလုံး တစ်ပတ်ပြည့် ကုန်သွားမှ အသစ်ပြန်မွှေပြီး ထုတ်ပေးသော Function"""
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
    message_queue = []  # အသစ်ပြန်စုပြီးတိုင်း Queue ကို Reset ချမည်
    print(f"စုစုပေါင်း စာသား ({len(saved_messages)}) ကြောင်း ရရှိထားပါသည်။")

# --- .sel Command များ ---
@client.on(events.NewMessage(outgoing=True, pattern=r'^\.sel(add|del|list|reload|gp|info)(?:\s+(.*))?\$'))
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
