"""Runs the real speech model on a recorded voice note. Skipped when the model is not installed."""
import os
import unittest

from kis_defter.asr.transcriber import DEFAULT_MODEL_DIR, PROJECT_ROOT, KisDefterASREngine

SAMPLE = os.path.join(PROJECT_ROOT, "results", "amharic_sample_16k.wav")  # "ሁለት ኬክ በ800 ብር በቴሌብር ተሸጠ"
MODEL_DIR = os.getenv("WHISPER_MODEL_PATH", DEFAULT_MODEL_DIR)


@unittest.skipUnless(os.path.isfile(os.path.join(MODEL_DIR, "model.bin")) and os.path.isfile(SAMPLE),
                     "speech model or sample recording not available")
class TestSpeechModel(unittest.TestCase):
    def test_voice_note_to_transaction(self):
        from kis_defter.nlp import AmharicTransactionParser, PaymentMethod, TransactionType

        engine = KisDefterASREngine(MODEL_DIR, num_workers=1)
        transcript, meta = engine.transcribe(SAMPLE)
        parsed = AmharicTransactionParser().parse(transcript)

        self.assertEqual(parsed.transaction_type, TransactionType.INCOME)
        self.assertEqual(parsed.amount, 800.0)
        self.assertEqual(parsed.quantity, 2)
        self.assertEqual(parsed.payment_method, PaymentMethod.TELEBIRR)
        self.assertLess(meta["latency_ms"], 15000)
