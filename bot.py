import telebot
import requests
import sqlite3
import threading
import time
import getpass

print("MOHAMMAD CYBER AI")
print("-------------------------")

BOT_TOKEN = getpass.getpass("Telegram Bot Token: ").strip()
GROQ_KEY = getpass.getpass("Groq API Key: ").strip()
ADMIN_ID = int(input("Admin Telegram ID: ").strip())

if ADMIN_ID <= 0:
    print("ERROR: First get your Telegram ID using /myid.")
    print("Then restart and enter your real numeric ID.")
    raise SystemExit

bot = telebot.TeleBot(BOT_TOKEN)
API_URL = "https://api.groq.com/openai/v1/chat/completions"

CARD = "6037701432413091"
CARD_OWNER = "آبکار"

DB = sqlite3.connect("cyber.db", check_same_thread=False)
LOCK = threading.RLock()

DB.execute("PRAGMA journal_mode=WAL")

PLANS = {
    "free": ("مدل رایگان", 0, "openai/gpt-oss-20b"),
    "security": ("آموزش امنیت", 79000, "openai/gpt-oss-120b"),
    "cyber": ("امنیت سایبری", 149000, "openai/gpt-oss-120b"),
    "pentest": ("تست نفوذ", 299000, "openai/gpt-oss-120b"),
    "pro": ("هک سایبری حرفه‌ای", 599000, "openai/gpt-oss-120b")
}

PROMPTS = {
    "free": """
تو دستیار عمومی فارسی هستی.
به پرسش‌های عمومی پاسخ بده.
آموزش امنیت سایبری، هک، تست نفوذ و آموزش امنیت ارائه نکن.
اگر کاربر این موضوعات را خواست، او را به مدل پولی آموزش امنیت راهنمایی کن.
""",

    "security": """
تو مربی آموزش امنیت سایبری هستی.
امنیت حساب‌ها، رمز عبور، حریم خصوصی، فیشینگ،
بدافزارشناسی و روش‌های دفاعی را آموزش بده.
آموزش‌ها قانونی و دفاعی باشند.
""",

    "cyber": """
تو متخصص امنیت سایبری هستی.
در امن‌سازی سیستم‌ها، شبکه، سرورها،
تحلیل تهدید، بررسی لاگ‌ها و دفاع سایبری کمک کن.
""",

    "pentest": """
تو مربی تست نفوذ مجاز هستی.
در آزمایشگاه شخصی و سیستم‌هایی که کاربر مجوز دارد،
شناسایی آسیب‌پذیری، ارزیابی امنیت و گزارش‌نویسی را آموزش بده.
برای نفوذ غیرمجاز کمک نکن.
""",

    "pro": """
تو دستیار پیشرفته امنیت سایبری هستی.
در تحلیل امنیت، تست نفوذ مجاز، آزمایشگاه‌های قانونی،
بررسی آسیب‌پذیری و دفاع پیشرفته تخصصی کمک کن.
برای سرقت اطلاعات، دسترسی غیرمجاز، بدافزار مخرب
یا سرقت حساب راهنمایی عملیاتی نده.
"""
}

DB.executescript("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    joined_at INTEGER,
    last_seen INTEGER
);

CREATE TABLE IF NOT EXISTS subscriptions (
    user_id INTEGER PRIMARY KEY,
    plan TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    plan TEXT NOT NULL,
    price INTEGER NOT NULL,
    status TEXT NOT NULL,
    created INTEGER NOT NULL,
    receipt TEXT
);

CREATE TABLE IF NOT EXISTS free_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    created INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS receipt_sessions (
    user_id INTEGER PRIMARY KEY,
    payment_id INTEGER NOT NULL
);
""")
DB.commit()

history = {}


def register_user(user):
    now = int(time.time())

    with LOCK:
        DB.execute("""
        INSERT OR IGNORE INTO users
        (user_id, username, first_name, joined_at, last_seen)
        VALUES (?, ?, ?, ?, ?)
        """, (
            user.id,
            user.username or "",
            user.first_name or "",
            now,
            now
        ))

        DB.execute("""
        UPDATE users
        SET username=?, first_name=?, last_seen=?
        WHERE user_id=?
        """, (
            user.username or "",
            user.first_name or "",
            now,
            user.id
        ))

        DB.commit()


def get_plan(user_id):
    with LOCK:
        row = DB.execute(
            "SELECT plan, expires_at FROM subscriptions WHERE user_id=?",
            (user_id,)
        ).fetchone()

    if not row:
        return "free", 0

    plan, expires = row

    if plan not in PLANS:
        return "free", 0

    if plan != "free" and expires <= int(time.time()):
        return "free", 0

    return plan, expires


def save_plan(user_id, plan, expires):
    with LOCK:
        DB.execute("""
        INSERT INTO subscriptions(user_id, plan, expires_at)
        VALUES (?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
        plan=excluded.plan,
        expires_at=excluded.expires_at
        """, (user_id, plan, expires))
        DB.commit()


def free_count(user_id):
    now = int(time.time())

    with LOCK:
        row = DB.execute(
            "SELECT COUNT(*) FROM free_usage "
            "WHERE user_id=? AND created>?",
            (user_id, now - 86400)
        ).fetchone()

    return row[0]


def add_free_message(user_id):
    with LOCK:
        DB.execute(
            "INSERT INTO free_usage(user_id, created) VALUES (?, ?)",
            (user_id, int(time.time()))
        )
        DB.commit()


def main_menu():
    kb = telebot.types.InlineKeyboardMarkup(row_width=1)

    for key, (name, price, model) in PLANS.items():
        if key == "free":
            label = "🆓 مدل رایگان"
        else:
            label = f"{name} | {price:,} تومان | ۱۰ روز"

        kb.add(
            telebot.types.InlineKeyboardButton(
                label,
                callback_data="plan_" + key
            )
        )

    return kb


def groq_answer(user_id, plan, question):
    name, price, model = PLANS[plan]

    if user_id not in history:
        history[user_id] = []

    messages = [
        {
            "role": "system",
            "content": PROMPTS[plan]
        }
    ]

    messages.extend(history[user_id][-10:])
    messages.append({
        "role": "user",
        "content": question
    })

    response = requests.post(
        API_URL,
        headers={
            "Authorization": "Bearer " + GROQ_KEY,
            "Content-Type": "application/json"
        },
        json={
            "model": model,
            "messages": messages,
            "temperature": 0.6,
            "max_tokens": 1500
        },
        timeout=120
    )

    try:
        data = response.json()
    except Exception:
        raise Exception("پاسخ نامعتبر از سرور Groq")

    if response.status_code != 200:
        error = data.get("error", {}).get("message", str(data))
        raise Exception(error)

    answer = data["choices"][0]["message"]["content"]

    if not answer:
        raise Exception("پاسخ خالی دریافت شد.")

    history[user_id] = (
        history[user_id] +
        [
            {"role": "user", "content": question},
            {"role": "assistant", "content": answer}
        ]
    )[-10:]

    return answer


@bot.message_handler(commands=["start", "plans"])
def start(message):
    register_user(message.from_user)

    bot.send_message(
        message.chat.id,
        "🔥 به MOHAMMAD CYBER AI خوش آمدی!\n\n"
        "یک مدل انتخاب کن:\n\n"
        "🆓 رایگان: ۱۰ پیام در هر ۲۴ ساعت\n"
        "💳 مدل‌های پولی: اشتراک ۱۰ روزه\n\n"
        "/status وضعیت اشتراک\n"
        "/myid آیدی عددی\n"
        "/reset پاک کردن تاریخچه\n"
        "/plans مشاهده مدل‌ها",
        reply_markup=main_menu()
    )


@bot.message_handler(commands=["myid"])
def myid(message):
    register_user(message.from_user)

    bot.reply_to(
        message,
        f"آیدی عددی شما:\n{message.from_user.id}"
    )


@bot.message_handler(commands=["stats"])
def stats(message):
    register_user(message.from_user)

    if message.from_user.id != ADMIN_ID:
        bot.reply_to(message, "⛔ فقط مدیر اجازه مشاهده آمار را دارد.")
        return

    now = int(time.time())

    with LOCK:
        total = DB.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        today = DB.execute(
            "SELECT COUNT(*) FROM users WHERE last_seen>=?",
            (now - 86400,)
        ).fetchone()[0]

        paid = DB.execute(
            "SELECT COUNT(*) FROM subscriptions "
            "WHERE plan!='free' AND expires_at>?",
            (now,)
        ).fetchone()[0]

        pending = DB.execute(
            "SELECT COUNT(*) FROM payments WHERE status='review'"
        ).fetchone()[0]

    bot.reply_to(
        message,
        "📊 آمار MOHAMMAD CYBER AI\n\n"
        f"👥 کل کاربران ثبت‌شده: {total}\n"
        f"🟢 کاربران فعال در ۲۴ ساعت اخیر: {today}\n"
        f"💎 اشتراک‌های پولی فعال: {paid}\n"
        f"🧾 رسیدهای در انتظار بررسی: {pending}"
    )


@bot.message_handler(commands=["reset"])
def reset(message):
    register_user(message.from_user)
    history.pop(message.from_user.id, None)
    bot.reply_to(message, "تاریخچه گفت‌وگو پاک شد. ✅")


@bot.message_handler(commands=["status"])
def status(message):
    register_user(message.from_user)

    plan, expires = get_plan(message.from_user.id)

    if plan == "free":
        remaining = max(0, 10 - free_count(message.from_user.id))

        bot.reply_to(
            message,
            f"مدل فعلی: {PLANS['free'][0]}\n"
            f"پیام باقی‌مانده در ۲۴ ساعت: {remaining}"
        )
    else:
        left = max(0, expires - int(time.time()))
        days = left // 86400
        hours = (left % 86400) // 3600

        bot.reply_to(
            message,
            f"مدل فعال: {PLANS[plan][0]}\n"
            f"زمان باقی‌مانده: {days} روز و {hours} ساعت"
        )


@bot.message_handler(commands=["cancel"])
def cancel(message):
    register_user(message.from_user)

    with LOCK:
        DB.execute(
            "DELETE FROM receipt_sessions WHERE user_id=?",
            (message.from_user.id,)
        )
        DB.commit()

    bot.reply_to(message, "ارسال رسید لغو شد.")


@bot.callback_query_handler(
    func=lambda c: c.data.startswith("plan_")
)
def choose_plan(call):
    register_user(call.from_user)

    key = call.data.replace("plan_", "", 1)

    if key not in PLANS:
        bot.answer_callback_query(call.id, "مدل نامعتبر است.")
        return

    user_id = call.from_user.id
    current_plan, current_expiry = get_plan(user_id)

    if key == "free":
        if current_plan != "free":
            bot.answer_callback_query(
                call.id,
                "اشتراک پولی شما هنوز فعال است."
            )
            bot.send_message(
                user_id,
                "تا پایان اشتراک پولی، مدل فعلی شما فعال می‌ماند."
            )
            return

        bot.answer_callback_query(call.id, "مدل رایگان انتخاب شد.")

        bot.send_message(
            user_id,
            "🆓 مدل رایگان انتخاب شد.\n"
            "روزانه ۱۰ پیام داری.\n"
            "آموزش امنیت در این مدل فعال نیست."
        )
        return

    name, price, model = PLANS[key]

    with LOCK:
        cur = DB.execute(
            "INSERT INTO payments "
            "(user_id, plan, price, status, created) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, key, price, "awaiting", int(time.time()))
        )
        pid = cur.lastrowid
        DB.commit()

    kb = telebot.types.InlineKeyboardMarkup()
    kb.add(
        telebot.types.InlineKeyboardButton(
            "📤 پرداخت کردم، ارسال رسید",
            callback_data=f"receipt_{pid}"
        )
    )

    bot.send_message(
        user_id,
        f"📦 مدل: {name}\n"
        f"💰 مبلغ: {price:,} تومان\n"
        f"⏳ مدت: ۱۰ روز\n\n"
        f"شماره کارت:\n`{CARD}`\n"
        f"به نام: {CARD_OWNER}\n\n"
        "بعد از واریز، دکمه زیر را بزن و عکس رسید را ارسال کن.\n"
        "اشتراک فقط پس از بررسی و تأیید مدیر فعال می‌شود.",
        parse_mode="Markdown",
        reply_markup=kb
    )

    bot.answer_callback_query(call.id)


@bot.callback_query_handler(
    func=lambda c: c.data.startswith("receipt_")
)
def receipt_request(call):
    register_user(call.from_user)

    try:
        pid = int(call.data.split("_", 1)[1])
    except ValueError:
        bot.answer_callback_query(call.id, "درخواست نامعتبر است.")
        return

    with LOCK:
        row = DB.execute(
            "SELECT user_id, status FROM payments WHERE id=?",
            (pid,)
        ).fetchone()

        if (
            not row or
            row[0] != call.from_user.id or
            row[1] != "awaiting"
        ):
            bot.answer_callback_query(call.id, "درخواست معتبر نیست.")
            return

        DB.execute(
            "INSERT OR REPLACE INTO receipt_sessions "
            "(user_id, payment_id) VALUES (?, ?)",
            (call.from_user.id, pid)
        )
        DB.commit()

    bot.send_message(
        call.message.chat.id,
        "📸 عکس رسید بانکی را ارسال کن.\n"
        "برای لغو /cancel را بزن."
    )

    bot.answer_callback_query(call.id)


@bot.message_handler(content_types=["photo"])
def receive_receipt(message):
    register_user(message.from_user)
    uid = message.from_user.id

    with LOCK:
        row = DB.execute(
            "SELECT payment_id FROM receipt_sessions WHERE user_id=?",
            (uid,)
        ).fetchone()

    if not row:
        return

    pid = row[0]
    file_id = message.photo[-1].file_id

    with LOCK:
        cur = DB.execute(
            "UPDATE payments SET status='review', receipt=? "
            "WHERE id=? AND user_id=? AND status='awaiting'",
            (file_id, pid, uid)
        )

        if cur.rowcount == 0:
            DB.execute(
                "DELETE FROM receipt_sessions WHERE user_id=?",
                (uid,)
            )
            DB.commit()
            bot.reply_to(message, "این درخواست دیگر فعال نیست.")
            return

        row = DB.execute(
            "SELECT plan, price FROM payments WHERE id=?",
            (pid,)
        ).fetchone()

        DB.execute(
            "DELETE FROM receipt_sessions WHERE user_id=?",
            (uid,)
        )
        DB.commit()

    plan, price = row

    kb = telebot.types.InlineKeyboardMarkup()
    kb.row(
        telebot.types.InlineKeyboardButton(
            "✅ تأیید پرداخت",
            callback_data=f"approve_{pid}"
        ),
        telebot.types.InlineKeyboardButton(
            "❌ رد پرداخت",
            callback_data=f"reject_{pid}"
        )
    )

    try:
        bot.send_photo(
            ADMIN_ID,
            file_id,
            caption=(
                "🧾 درخواست پرداخت جدید\n\n"
                f"کد پرداخت: {pid}\n"
                f"آیدی کاربر: {uid}\n"
                f"نام کاربری: @{message.from_user.username or 'ندارد'}\n"
                f"مدل: {PLANS[plan][0]}\n"
                f"مبلغ: {price:,} تومان\n\n"
                "پس از بررسی واقعی تراکنش، تصمیم بگیر."
            ),
            reply_markup=kb
        )

        bot.reply_to(
            message,
            "✅ رسید برای مدیر ارسال شد.\n"
            "پس از بررسی و تأیید، اشتراک فعال می‌شود."
        )

    except Exception as error:
        bot.reply_to(
            message,
            "❌ ارسال رسید به مدیر ناموفق بود.\n"
            "لطفاً مدیر را از مشکل مطلع کن.\n"
            + str(error)[:500]
        )


@bot.callback_query_handler(
    func=lambda c: c.data.startswith(("approve_", "reject_"))
)
def admin_decision(call):
    register_user(call.from_user)

    if call.from_user.id != ADMIN_ID:
        bot.answer_callback_query(
            call.id,
            "⛔ فقط مدیر اجازه دارد."
        )
        return

    try:
        action, pid_text = call.data.split("_", 1)
        pid = int(pid_text)
    except Exception:
        bot.answer_callback_query(call.id, "درخواست نامعتبر است.")
        return

    with LOCK:
        row = DB.execute(
            "SELECT user_id, plan, price, status "
            "FROM payments WHERE id=?",
            (pid,)
        ).fetchone()

    if not row or row[3] != "review":
        bot.answer_callback_query(
            call.id,
            "این درخواست قبلاً بررسی شده است."
        )
        return

    uid, plan, price, old_status = row

    if action == "approve":
        expires = int(time.time()) + 10 * 86400

        with LOCK:
            cur = DB.execute(
                "UPDATE payments SET status='approved' "
                "WHERE id=? AND status='review'",
                (pid,)
            )

            if cur.rowcount == 0:
                DB.commit()
                bot.answer_callback_query(call.id, "قبلاً بررسی شده است.")
                return

            DB.execute("""
            INSERT INTO subscriptions(user_id, plan, expires_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
            plan=excluded.plan,
            expires_at=excluded.expires_at
            """, (uid, plan, expires))

            DB.commit()

        history.pop(uid, None)

        bot.send_message(
            uid,
            "🎉 پرداخت شما تأیید شد!\n\n"
            f"مدل فعال: {PLANS[plan][0]}\n"
            "مدت اشتراک: ۱۰ روز\n"
            "اکنون می‌توانی از ربات استفاده کنی."
        )

        bot.answer_callback_query(call.id, "اشتراک فعال شد.")

        bot.send_message(
            ADMIN_ID,
            f"✅ اشتراک کاربر {uid} فعال شد."
        )

    elif action == "reject":
        with LOCK:
            cur = DB.execute(
                "UPDATE payments SET status='rejected' "
                "WHERE id=? AND status='review'",
                (pid,)
            )
            DB.commit()

        if cur.rowcount == 0:
            bot.answer_callback_query(call.id, "قبلاً بررسی شده است.")
            return

        bot.send_message(
            uid,
            "❌ پرداخت تأیید نشد.\n"
            "اگر فکر می‌کنی اشتباهی رخ داده، با مدیر تماس بگیر."
        )

        bot.answer_callback_query(call.id, "پرداخت رد شد.")

    try:
        bot.edit_message_reply_markup(
            call.message.chat.id,
            call.message.message_id,
            reply_markup=None
        )
    except Exception:
        pass


@bot.message_handler(content_types=["text"])
def chat(message):
    register_user(message.from_user)

    uid = message.from_user.id
    question = message.text.strip()

    if question.startswith("/"):
        return

    with LOCK:
        waiting = DB.execute(
            "SELECT payment_id FROM receipt_sessions WHERE user_id=?",
            (uid,)
        ).fetchone()

    if waiting:
        bot.reply_to(
            message,
            "لطفاً عکس رسید را بفرست یا /cancel را بزن."
        )
        return

    if not question:
        return

    plan, expires = get_plan(uid)

    if plan == "free" and free_count(uid) >= 10:
        bot.reply_to(
            message,
            "⛔ سهمیه ۱۰ پیام رایگان شما در ۲۴ ساعت تمام شده است.\n\n"
            "برای استفاده بیشتر، یکی از اشتراک‌ها را انتخاب کن:\n"
            "/plans"
        )
        return

    bot.send_chat_action(message.chat.id, "typing")

    try:
        answer = groq_answer(uid, plan, question)

        if plan == "free":
            add_free_message(uid)
            remaining = max(0, 10 - free_count(uid))
            answer += f"\n\n🆓 پیام رایگان باقی‌مانده: {remaining}"

        for i in range(0, len(answer), 4000):
            bot.send_message(
                message.chat.id,
                answer[i:i + 4000]
            )

    except Exception as error:
        bot.reply_to(
            message,
            "❌ خطا در ارتباط با هوش مصنوعی:\n"
            + str(error)[:1200]
        )


print("MOHAMMAD CYBER AI IS ONLINE!")
print("Admin ID:", ADMIN_ID)
print("Statistics command: /stats")

bot.infinity_polling(
    skip_pending=True,
    timeout=30,
    long_polling_timeout=30
)
