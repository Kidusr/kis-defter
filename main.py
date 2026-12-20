"""
Command-line demo: runs a few sample messages through the parser and ledger and prints the replies.

Uses a temporary database and typed text, so it needs neither a bot token nor the speech model.
"""
import os
import tempfile

from kis_defter.bot import KisDefterBotService
from kis_defter.db import DatabaseManager, TransactionRepository

SAMPLES = [
    "ሁለት ኬክ በስምንት መቶ ብር በቴሌብር ሸጥኩ",
    "ማሸጊያ በሶስት መቶ ሃምሳ ብር በካሽ ገዛሁ",
    "3 ሸሚዝ በ1500 ብር በባንክ ሸጥኩ",
    "ቡና 50 ብር",
    "አበበ 500 ብር ዱቤ ወሰደ",
]


class _NoSpeechModel:
    available = False


def run_demo() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        repo = TransactionRepository(DatabaseManager(os.path.join(tmp, "demo.db")))
        bot = KisDefterBotService(repository=repo, asr_engine=_NoSpeechModel())
        merchant_id = 1

        for text in SAMPLES:
            reply = bot.process_message(merchant_id, text=text)
            buttons = [b["text"] for row in reply.keyboard for b in row]
            print(f"\n> {text}\n{reply.text}\n{buttons}  ({reply.total_ms} ms)")

        text, _ = bot.nightly_report(merchant_id)
        print(f"\n> (8 PM report)\n{text}")


if __name__ == "__main__":
    run_demo()
