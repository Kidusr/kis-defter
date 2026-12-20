# Kis Defter (ኪስ ደብተር)

A Telegram bot that keeps the books for small shops in Ethiopia from short Amharic voice notes.
A merchant says *"ሁለት ኬክ በስምንት መቶ ብር በቴሌብር ሸጥኩ"* ("I sold two cakes for 800 birr by telebirr")
and gets back a receipt with the sale recorded; every evening the bot sends the day's totals.

Speech recognition uses a Whisper-small model I fine-tuned on Amharic, running on the CPU with
faster-whisper. The rest is deterministic: a rule-based parser and a SQLite ledger.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB)

## Why

Most small merchants in Addis Ababa track sales in a paper notebook, if at all, and their money arrives
through three channels: cash, telebirr and the bank. Typing Ge'ez on a phone in the middle of serving
customers is slow, and accounting apps are built for accountants. A voice note in Telegram, which they
already use all day, takes a few seconds.

## How it works

```mermaid
flowchart TD
    M(["Merchant sends a message"])
    M -->|voice note| D["Decode audio<br/>Ogg/Opus to 16 kHz WAV"]
    D --> A["Speech recognition<br/>fine-tuned Whisper-small, INT8 on CPU"]
    A -->|Amharic text| N["Normalise<br/>one spelling per sound, spoken numbers to digits"]
    M -->|typed text or forwarded SMS| N
    N --> P["Parse<br/>sale or expense, amount, item, quantity, payment method"]
    P --> L[("SQLite ledger")]
    J["Daily job, 8 PM"] -.-> L
    L --> C["Receipt with Edit and Undo buttons"]
    L -.-> R["Evening report<br/>day's totals and unpaid credit"]
    C --> O(["Merchant"])
    R -.-> O
```

A 4-second voice note takes about 2 seconds to transcribe on a laptop CPU. Parsing and the database
write take a few milliseconds.

Every message goes through the same decision before anything is written:

```mermaid
flowchart TD
    IN["Message text<br/>(typed, or transcribed from a voice note)"] --> E{"Edit button<br/>pressed before?"}
    E -->|yes| U["Update only the fields<br/>the correction mentions"]
    E -->|no| CR{"Credit words<br/>ዱቤ, መለሰ?"}
    CR -->|yes| DB["Add to the customer's<br/>credit balance"]
    CR -->|no| SMS{"Looks like a<br/>payment SMS?"}
    SMS -->|yes| TX["Record the transaction"]
    SMS -->|no| AM{"Amount found?"}
    AM -->|no| ASK["Reply with examples<br/>nothing is recorded"]
    AM -->|yes| V{"Sale or purchase<br/>verb found?"}
    V -->|yes| TX
    V -->|no| Q["Record it and ask:<br/>sale or expense?"]
```

## Features

| The merchant | The bot |
|---|---|
| Says or types *"ሁለት ኬክ በ800 ብር በቴሌብር ሸጥኩ"* | Records a sale of 2 ኬክ for 800 birr via telebirr and replies with a receipt |
| Says something with no verb (*"ቡና 50 ብር"*) | Records it and asks whether it was a sale or an expense |
| Taps **Edit** and says only the change (*"900 ብር"*) | Updates that field and leaves the rest |
| *"አበበ 500 ብር ዱቤ ወሰደ"*, later *"አበበ 300 ብር መለሰ"* | Keeps a credit balance per customer; `/debts` lists who owes what, with each customer's history |
| Forwards a telebirr or bank SMS | Reads the amount, direction and sender and records it |
| `/today`, `/week`, `/month` | Totals by payment method, best day, top items; a profit chart for week and month |
| `/export` | The last 30 days as a CSV that opens in Excel with the Amharic intact |
| `/undo` | Deletes the last entry |
| Nothing | At 8 PM sends the day's report, including unpaid credit older than a week |

Dates are shown in the Ethiopian calendar and times in Ethiopian time (UTC+3, configurable).

A receipt:

```text
✅ ሽያጭ ተመዝግቧል!
──────────────────────────
📦 ዕቃ: ኬክ (2)
💰 ዋጋ: 800 ብር
📱 ክፍያ: ቴሌብር (telebirr)
📅 ቀን: ታኅሣሥ 11, 2019 | 03:38 PM
──────────────────────────
[✏️ አርም / Edit]   [❌ ሰርዝ / Undo]
```

`/week` and `/month` also send a chart with the period's totals, daily income and expenses, income by
payment method and the top-selling items:

![Weekly report chart](docs/images/weekly-report.png)

The evening report:

```text
📊 የዛሬው የሂሳብ መዝገብ (ታኅሣሥ 11)
──────────────────────────
🟢 ጠቅላላ ገቢ:       4,250 ብር
    • ቴሌብር (telebirr):  3,100 ብር
    • ጥሬ ገንዘብ (Cash):   1,150 ብር

🔴 ጠቅላላ ወጪ:       1,800 ብር
    • ማሸጊያ          : 350 ብር
    • ጥሬ እቃ         : 1,450 ብር
──────────────────────────
💎 የተጣራ ትርፍ:     +2,450 ብር

💡 ማስታወሻ: የዛሬ ትርፍዎ ከትላንትናው በ 15% ጨምሯል!

📒 ዱቤ: 2 ሰዎች · 1,300 ብር ያልተከፈለ
```

## Speech model

### Data

Whisper listens to at most 30 seconds of audio and writes at most 448 tokens, and Amharic is expensive
in its tokenizer (about 8 tokens per word), so training clips have to be short sentences.

| Dataset | Clips | License |
|---|---|---|
| [snapwre/amharic-speech](https://huggingface.co/datasets/snapwre/amharic-speech) | 13.7k read sentences | CC BY 4.0 |
| [google/fleurs](https://huggingface.co/datasets/google/fleurs), `am_et` | 3.1k read sentences | CC BY 4.0 |

I first trained on the Leyu Addis Ababa corpus, and the model produced unrelated, repeating words.
Every Leyu clip is a 40 to 70 second paragraph with a transcript of around 865 tokens, so Whisper never
saw audio and text that matched. That first version also had a duplicated start token in its labels.
Both problems are fixed in the current training script.

### Training

Full fine-tune of `openai/whisper-small`: 3,000 steps, batch size 32, learning rate 1e-5, fp16, on one
T4 GPU on Kaggle (about 5 hours). The model is exported to CTranslate2 INT8 (245 MB) for
faster-whisper. Details and commands are in [training/kaggle](training/kaggle).

```mermaid
flowchart TD
    SW[("snapwre/amharic-speech<br/>13.7k clips")] --> F
    FL[("FLEURS am_et<br/>3.1k clips")] --> F
    F["Normalise text<br/>keep clips under 30 s and 440 tokens"] --> FT["Fine-tune Whisper-small<br/>Kaggle T4, fp16, 3,000 steps"]
    FT --> EV["Evaluate on held-out test sets"]
    EV --> EX["Export to CTranslate2 INT8, 245 MB"]
    EX --> GH["GitHub release model-v1"]
    GH -->|scripts/download_model.py| BOT["Bot, on CPU"]
```

### Accuracy

On test clips not seen in training, with text normalised the same way as the training labels:

| Test set | Clips | WER | CER | Setup |
|---|---|---|---|---|
| FLEURS Amharic test | 516 | 35.1% | 16.4% | faster-whisper INT8 on CPU, beam 5, as the bot runs it |
| snapwre test (random 600) | 600 | 42.5% | 24.9% | PyTorch on GPU, greedy decoding |

Amharic words carry prefixes and suffixes, so one wrong letter makes the whole word wrong; the
character error rate is the better measure of how readable the output is. Prices usually come out as
words (ስምንት መቶ), which the parser turns into digits.

## Parser

The parser is rule-based, so it needs no GPU and its behaviour is easy to test.

- **Spelling.** Letters that sound the same are written one way (ሐ and ኀ to ሀ, ሠ to ሰ, ዐ to አ, ፀ to ጸ).
- **Numbers.** Spoken numbers become digits, including compounds and everyday forms:
  ሶስት መቶ ሃምሳ is 350, አንድ ሺ አራት መቶ ሀምሳ is 1450, መቶ አምሳ is 150. Ge'ez numerals are converted too.
- **Sale or expense.** Verbs are matched by stem, which covers spoken and misheard forms such as ገዛው
  (for ገዛሁ) and ሸጥቁ (for ሸጥኩ). With no verb, the bot asks.
- **Item, quantity and payment method.** Time words, verbs and currency words are removed from the
  item name. Amounts in dollars or euros are tagged rather than counted as birr.

## Data model

```mermaid
erDiagram
    MERCHANTS ||--o{ TRANSACTIONS : records
    MERCHANTS ||--o{ DEBTS : tracks
    MERCHANTS ||--o{ DAILY_SUMMARIES : "closes each day"
    MERCHANTS {
        int telegram_id PK
        text business_name
        text tier
    }
    TRANSACTIONS {
        int id PK
        int merchant_id FK
        text transaction_type "INCOME or EXPENSE"
        real amount
        text item_description
        text payment_method "CASH, TELEBIRR or CBE_BIRR"
        text raw_transcript
        timestamp created_at "UTC"
    }
    DEBTS {
        int id PK
        int merchant_id FK
        text customer
        real amount "positive taken, negative repaid"
        timestamp created_at
    }
    DAILY_SUMMARIES {
        int id PK
        int merchant_id FK
        text summary_date "local date"
        real total_income
        real total_expense
        real net_profit
    }
```

A customer's credit balance is the sum of their rows in `debts`, so every change is kept as history
and can be undone.

## Multiple merchants

Each Telegram account is a separate merchant. Every query that reads or changes data filters on the
merchant's id, including lookups by entry id, so a forged button press cannot touch another merchant's
records. Messages from different merchants are processed in parallel, while each merchant's own
messages are processed in order. Tests cover both, including eight merchants writing at once.

Transcription is the bottleneck. On an 8-core CPU, four model instances handle about 40 voice notes
per minute, so one machine of that size can serve a few hundred active shops.

## Running it

Requires Python 3.10 or newer.

```bash
git clone https://github.com/Kidusr/kis-defter.git
cd kis-defter
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python main.py                       # demo with sample messages; no token or model needed
python scripts/download_model.py     # speech model, about 245 MB
cp .env.example .env                 # then add your bot token from @BotFather
python -m kis_defter.bot
```

Or with Docker, which downloads the model at build time:

```bash
docker build -t kis-defter .
docker run -d --restart unless-stopped -e TELEGRAM_BOT_TOKEN=... -v "$PWD/data:/app/data" kis-defter
```

The bot uses long polling, so it needs no public URL or open port. Configuration options are listed in
[.env.example](.env.example).

Tests: `python -m pytest`. The speech model test runs only when the model is installed.

## Project layout

```text
kis_defter/
  asr/        speech recognition (faster-whisper)
  audio/      voice note decoding
  nlp/        normalisation, numbers, intent, transaction, credit and SMS parsing
  db/         SQLite schema and repository
  bot/        bot behaviour, message formatting, reports, Telegram runner
training/     fine-tuning script for Kaggle
scripts/      model download
docs/images/  README images
tests/
main.py       command-line demo
```

## License

MIT. The speech model is trained on datasets released under CC BY 4.0 (see above).
