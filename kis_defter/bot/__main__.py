"""
Telegram runner: `python -m kis_defter.bot`.

Receives updates by long polling, so it needs no public URL. Messages from different merchants are
handled concurrently; messages from the same merchant are handled one at a time, in order.
"""
import asyncio
import io
import logging
import os
import tempfile
from collections import defaultdict
from datetime import time
from functools import wraps

from kis_defter.bot.bot_service import KisDefterBotService
from kis_defter.bot.cards import EDIT_PROMPT, HELP_TEXT, NO_RECENT_TRANSACTIONS
from kis_defter.db import DatabaseManager, TransactionRepository
from kis_defter.db.database import UTC_OFFSET_HOURS

logger = logging.getLogger("kis_defter.bot")

COMMANDS = [
    ("today", "የዛሬ ሂሳብ · Today's summary"),
    ("week", "የሳምንቱ ሪፖርት + ግራፍ · Last 7 days"),
    ("month", "የወሩ ሪፖርት + ግራፍ · Last 30 days"),
    ("debts", "የዱቤ መዝገብ · Who owes you"),
    ("undo", "የመጨረሻውን ሰርዝ · Delete last entry"),
    ("export", "Excel ፋይል (30 ቀን) · Download CSV"),
    ("help", "እንዴት ልጠቀም? · How to use"),
]
NIGHTLY_REPORT_HOUR = 20  # local time
TELEGRAM_SEND_INTERVAL = 0.05  # seconds between bulk messages; Telegram allows about 30 per second


def load_env_file(path: str = ".env") -> None:
    """Read KEY=VALUE lines from a .env file into os.environ without overriding variables already set."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = (part.strip() for part in line.split("=", 1))
            value = value.strip("'\"")
            if key and value:
                os.environ.setdefault(key, value)


def build_application(token: str):
    from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
    from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

    repo = TransactionRepository(DatabaseManager())
    service = KisDefterBotService(repository=repo)
    if not service.asr.available:
        logger.warning("Voice notes will be rejected: %s", service.asr.load_error)

    merchant_locks = defaultdict(asyncio.Lock)

    def one_at_a_time_per_merchant(handler):
        @wraps(handler)
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
            async with merchant_locks[update.effective_user.id]:
                return await handler(update, context)
        return wrapper

    def markup(rows):
        if not rows:
            return None
        return InlineKeyboardMarkup(
            [[InlineKeyboardButton(b["text"], callback_data=b["callback_data"]) for b in row] for row in rows]
        )

    def register(update: Update) -> int:
        user = update.effective_user
        repo.get_or_create_merchant(user.id, f"ሱቅ ({user.first_name or 'ነጋዴ'})")
        return user.id

    async def send_period_report(message, merchant_id: int, period: str):
        report = await asyncio.to_thread(service.period_report, merchant_id, period)
        if report["chart"]:
            await message.reply_photo(io.BytesIO(report["chart"]), caption=report["text"][:1024])
        else:
            await message.reply_text(report["text"])
        if report["csv"]:
            await message.reply_document(io.BytesIO(report["csv"]), filename=report["csv_name"],
                                         caption="📄 ሙሉ ዝርዝር (Excel ውስጥ ይከፈታል)")

    # Commands

    async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        register(update)
        name = update.effective_user.first_name or "ነጋዴ"
        await update.message.reply_text(f"👋 ሰላም {name}! ወደ ኪስ ደብተር እንኳን በደህና መጡ።\n\n{HELP_TEXT}")

    async def help_(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text(HELP_TEXT)

    async def today(update: Update, context: ContextTypes.DEFAULT_TYPE):
        text, keyboard = await asyncio.to_thread(service.nightly_report, register(update))
        await update.message.reply_text(text, reply_markup=markup(keyboard))

    async def week(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await send_period_report(update.message, register(update), "week")

    async def month(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await send_period_report(update.message, register(update), "month")

    async def export(update: Update, context: ContextTypes.DEFAULT_TYPE):
        report = await asyncio.to_thread(service.period_report, register(update), "month")
        if not report["csv"]:
            await update.message.reply_text(NO_RECENT_TRANSACTIONS)
            return
        await update.message.reply_document(io.BytesIO(report["csv"]), filename=report["csv_name"],
                                            caption="📄 ያለፉት 30 ቀናት ግብይቶች (Excel ውስጥ ይከፈታል)")

    async def debts(update: Update, context: ContextTypes.DEFAULT_TYPE):
        text, keyboard = service.debts_overview(register(update))
        await update.message.reply_text(text, reply_markup=markup(keyboard))

    async def undo(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text(service.undo_last(register(update)))

    # Voice notes and text

    async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE, audio_path=None, text=None):
        merchant_id = register(update)
        edit_tx_id = context.user_data.pop("edit_tx_id", None)
        reply = await asyncio.to_thread(service.process_message, merchant_id, audio_path=audio_path, text=text,
                                        edit_tx_id=edit_tx_id)
        if reply.error:
            logger.error("Message %s could not be processed: %s", update.message.message_id, reply.error)
        else:
            logger.info("Message %s: %s in %.0f ms (speech %.0f ms)",
                        update.message.message_id, reply.kind, reply.total_ms, reply.asr_ms)
            # Transcripts are merchants' financial records, so they are only logged when debugging.
            logger.debug("Message %s heard %r, parsed %s", update.message.message_id, reply.transcript,
                         reply.parsed.to_dict() if reply.parsed else None)
        await update.message.reply_text(reply.text, reply_markup=markup(reply.keyboard))

    async def voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
        message = update.message
        media = message.voice or message.audio
        if message.voice:
            suffix = ".oga"
        else:
            suffix = os.path.splitext(message.audio.file_name or "")[1] or ".audio"
        fd, path = tempfile.mkstemp(prefix="kisdefter_", suffix=suffix)
        os.close(fd)
        try:
            await (await media.get_file()).download_to_drive(path)
            await handle_message(update, context, audio_path=path)
        finally:
            for leftover in (path, os.path.splitext(path)[0] + "_16k.wav"):
                if os.path.exists(leftover):
                    os.remove(leftover)

    async def text_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
        text = (update.message.text or "").strip()
        if text:
            await handle_message(update, context, text=text)

    # Buttons

    async def button(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        await query.answer()
        data = query.data or ""
        merchant_id = update.effective_user.id
        action, _, arg = data.partition("_")

        if action == "undo":
            _, text = service.undo_transaction(merchant_id, int(arg))
            await query.edit_message_text(text)
        elif action == "edit":
            context.user_data["edit_tx_id"] = int(arg)
            await query.message.reply_text(EDIT_PROMPT.format(tx_id=arg))
        elif action == "type":
            tx_id, _, tx_type = arg.partition("_")
            _, text, keyboard = service.set_transaction_type(merchant_id, int(tx_id), tx_type)
            await query.edit_message_text(text, reply_markup=markup(keyboard))
        elif action == "undodebt":
            await query.edit_message_text(service.undo_debt_entry(merchant_id, int(arg)))
        elif action == "debts":
            text, keyboard = service.debts_overview(merchant_id)
            await query.message.reply_text(text, reply_markup=markup(keyboard))
        elif action == "dview":
            text, keyboard = service.debt_detail(merchant_id, arg)
            await query.message.reply_text(text, reply_markup=markup(keyboard))
        elif action == "dpay":
            await query.edit_message_text(service.settle_debt(merchant_id, arg))
        elif data == "report_week":
            await send_period_report(query.message, merchant_id, "week")

    # Scheduled

    async def nightly_reports(context: ContextTypes.DEFAULT_TYPE):
        for merchant_id in repo.list_merchant_ids():
            try:
                if not repo.get_transactions_for_day(merchant_id):
                    continue
                text, keyboard = service.nightly_report(merchant_id)
                await context.bot.send_message(chat_id=merchant_id, text=text, reply_markup=markup(keyboard))
                await asyncio.sleep(TELEGRAM_SEND_INTERVAL)
            except Exception:
                logger.exception("Nightly report to %s failed", merchant_id)

    async def post_init(app):
        await app.bot.set_my_commands([BotCommand(name, description) for name, description in COMMANDS])

    concurrency = int(os.getenv("BOT_CONCURRENCY", "8"))
    app = Application.builder().token(token).post_init(post_init).concurrent_updates(concurrency).build()

    commands = {"start": start, "help": help_, "today": today, "week": week, "month": month,
                "export": export, "debts": debts, "undo": undo}
    for name, handler in commands.items():
        app.add_handler(CommandHandler(name, one_at_a_time_per_merchant(handler)))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, one_at_a_time_per_merchant(voice)))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, one_at_a_time_per_merchant(text_message)))
    app.add_handler(CallbackQueryHandler(one_at_a_time_per_merchant(button)))

    if app.job_queue:
        # The job queue runs in UTC.
        utc_hour = (NIGHTLY_REPORT_HOUR - UTC_OFFSET_HOURS) % 24
        app.job_queue.run_daily(nightly_reports, time=time(hour=utc_hour))
    else:
        logger.warning("No job queue (install python-telegram-bot[job-queue]); nightly reports are disabled.")
    return app


def main() -> None:
    load_env_file()
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # otherwise logs every poll request
    logging.getLogger("kis_defter").setLevel(os.getenv("LOG_LEVEL", "INFO").upper())

    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set. Copy .env.example to .env and add your bot token.")
    app = build_application(token)
    logger.info("Kis Defter bot started")
    app.run_polling()


if __name__ == "__main__":
    main()
