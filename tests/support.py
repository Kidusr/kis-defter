"""Shared fixtures: a throwaway ledger and a bot service that accepts typed text only."""
import tempfile
import unittest
from pathlib import Path

from kis_defter.bot import KisDefterBotService
from kis_defter.db import DatabaseManager, TransactionRepository


class TextOnlyASR:
    """Stands in for the speech model; tests send text, so it is never called."""

    available = True

    def transcribe(self, audio):
        raise AssertionError("tests should send text, not audio")


class LedgerTestCase(unittest.TestCase):
    merchant_id = 4242

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp.name) / "ledger.db")
        self.repo = TransactionRepository(DatabaseManager(self.db_path))
        self.bot = KisDefterBotService(repository=self.repo, asr_engine=TextOnlyASR())

    def tearDown(self):
        self._tmp.cleanup()

    def say(self, text, merchant_id=None, **kwargs):
        return self.bot.process_message(merchant_id or self.merchant_id, text=text, **kwargs)
