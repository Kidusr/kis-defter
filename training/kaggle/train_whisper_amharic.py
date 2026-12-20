"""
Fine-tune Whisper-small for Amharic speech recognition on a Kaggle GPU.

Data (all clips under 30 s, so audio and transcript always line up):
  - snapwre/amharic-speech     ~13.8k validated read sentences, 16 kHz, CC-BY-4.0
  - google/fleurs (am_et)      ~3.2k read sentences, CC-BY-4.0

Why not Leyu: every Leyu clip is a 40-70 s paragraph with an ~865-token transcript, past
Whisper's 30 s / 448-token window, so it can only be used after forced alignment.

Output (in /kaggle/working):
  whisper_small_amharic/        Hugging Face model (fp16) + processor
  whisper_small_amharic_ct2/    CTranslate2 INT8 model for faster-whisper (what the bot loads)
  metrics.json                  WER / CER on held-out test sets, with example predictions

Set DRY_RUN=1 to run a few steps of whisper-tiny on a handful of clips (CPU smoke test).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

DRY_RUN = os.environ.get("DRY_RUN") == "1"

if not DRY_RUN:
    # Kaggle's "T4 x2" has two GPUs; one avoids DataParallel problems during generation.
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q",
         # datasets 4.x decodes audio through torchcodec; 3.x uses soundfile, which Kaggle has.
         "datasets>=3.1,<4", "jiwer", "ctranslate2>=4.6", "soundfile", "librosa", "accelerate"],
        check=True,
    )

import numpy as np  # noqa: E402
import torch  # noqa: E402
from datasets import Audio, concatenate_datasets, load_dataset  # noqa: E402
from transformers import (  # noqa: E402
    Seq2SeqTrainer,
    Seq2SeqTrainingArguments,
    WhisperForConditionalGeneration,
    WhisperProcessor,
    WhisperTokenizerFast,
)
import inspect  # noqa: E402

import datasets as hf_datasets  # noqa: E402
import jiwer  # noqa: E402
import transformers  # noqa: E402

print(f"python {sys.version.split()[0]} | torch {torch.__version__} | transformers {transformers.__version__} "
      f"| datasets {hf_datasets.__version__} | cuda {torch.cuda.is_available()}")

BASE_MODEL = "openai/whisper-tiny" if DRY_RUN else "openai/whisper-small"
OUT = "/tmp/kis_defter_dry_run" if DRY_RUN else "/kaggle/working"
MAX_SECONDS = 30.0
MAX_LABEL_TOKENS = 440  # Whisper's decoder holds 448 positions, including the prompt tokens
SR = 16000

# Text normalisation
# Same canonical spelling the bot's parser uses, so labels have one spelling per sound.
HOMOPHONES = str.maketrans({
    "ሐ": "ሀ", "ሑ": "ሁ", "ሒ": "ሂ", "ሓ": "ሃ", "ሔ": "ሄ", "ሕ": "ህ", "ሖ": "ሆ",
    "ኀ": "ሀ", "ኁ": "ሁ", "ኂ": "ሂ", "ኃ": "ሃ", "ኄ": "ሄ", "ኅ": "ህ", "ኆ": "ሆ",
    "ሠ": "ሰ", "ሡ": "ሱ", "ሢ": "ሲ", "ሣ": "ሳ", "ሤ": "ሴ", "ሥ": "ስ", "ሦ": "ሶ", "ሧ": "ሷ",
    "ዐ": "አ", "ዑ": "ኡ", "ዒ": "ኢ", "ዓ": "ኣ", "ዔ": "ኤ", "ዕ": "እ", "ዖ": "ኦ",
    "ፀ": "ጸ", "ፁ": "ጹ", "ፂ": "ጺ", "ፃ": "ጻ", "ፄ": "ጼ", "ፅ": "ጽ", "ፆ": "ጾ",
})
PUNCT = re.compile(r"[፠-፨!?.,;:()\[\]{}\"'«»“”‘’/\\\-–—…]+")


def normalize(text: str) -> str:
    text = (text or "").replace("\xa0", " ").translate(HOMOPHONES)
    text = PUNCT.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


# Data
def load_sources():
    """Return train / eval / test datasets with columns: audio (16 kHz), text, source."""
    def prep(ds, text_col, source):
        ds = ds.cast_column("audio", Audio(sampling_rate=SR))
        ds = ds.map(lambda b: {"text": [normalize(t) for t in b[text_col]], "source": [source] * len(b[text_col])},
                    batched=True)
        return ds.select_columns(["audio", "text", "source"])

    fleurs_files = "hf://datasets/google/fleurs@refs%2Fconvert%2Fparquet/am_et/{split}/*.parquet"

    if DRY_RUN:
        fl = load_dataset("parquet", data_files={"validation": fleurs_files.format(split="validation")})["validation"]
        fl = prep(fl.select(range(24)), "raw_transcription", "fleurs")
        return fl.select(range(16)), fl.select(range(16, 20)), {"fleurs": fl.select(range(20, 24))}

    sw = load_dataset("snapwre/amharic-speech")
    sw = sw.filter(lambda d: d is not None and d <= MAX_SECONDS, input_columns="duration_s")
    fl = load_dataset("parquet", data_files={s: fleurs_files.format(split=s) for s in ("train", "validation", "test")})

    train = concatenate_datasets([prep(sw["train"], "sentence", "snapwre"),
                                  prep(fl["train"], "raw_transcription", "fleurs")])
    evals = concatenate_datasets([prep(sw["validation"], "sentence", "snapwre").shuffle(seed=0).select(range(300)),
                                  prep(fl["validation"], "raw_transcription", "fleurs")])
    tests = {"snapwre": prep(sw["test"], "sentence", "snapwre").shuffle(seed=0).select(range(600)),
             "fleurs": prep(fl["test"], "raw_transcription", "fleurs")}
    return train, evals, tests


processor = WhisperProcessor.from_pretrained(BASE_MODEL, language="amharic", task="transcribe")
tok = processor.tokenizer


def fits(batch):
    """Keep clips that fit Whisper's window: <= 30 s of audio and <= 440 label tokens."""
    keep = []
    for audio, text in zip(batch["audio"], batch["text"]):
        n_tok = len(tok(text).input_ids)
        keep.append(bool(text) and len(audio["array"]) / SR <= MAX_SECONDS and n_tok <= MAX_LABEL_TOKENS)
    return keep


train_ds, eval_ds, test_sets = load_sources()
before = len(train_ds)
train_ds = train_ds.filter(fits, batched=True, batch_size=64)
eval_ds = eval_ds.filter(fits, batched=True, batch_size=64)
print(f"train clips: {len(train_ds)} (dropped {before - len(train_ds)} too long), eval clips: {len(eval_ds)}")


class Collator:
    """Computes log-mel features on the fly (storing them would take ~16 GB) and builds labels."""

    def __call__(self, features):
        arrays = [f["audio"]["array"] for f in features]
        batch = processor.feature_extractor(arrays, sampling_rate=SR, return_tensors="pt")
        labels = tok([f["text"] for f in features], padding=True, return_tensors="pt")
        ids = labels["input_ids"].masked_fill(labels["attention_mask"].ne(1), -100)
        # The tokenizer starts every label with <|startoftranscript|>, and the model prepends it again
        # when shifting labels right, so it is dropped here to avoid training on a doubled prefix.
        if (ids[:, 0] == model.config.decoder_start_token_id).all():
            ids = ids[:, 1:]
        batch["labels"] = ids
        return batch


# Model
model = WhisperForConditionalGeneration.from_pretrained(BASE_MODEL)
model.generation_config.language = "amharic"
model.generation_config.task = "transcribe"
model.generation_config.forced_decoder_ids = None
model.config.forced_decoder_ids = None
model.config.use_cache = False  # required with gradient checkpointing


def compute_metrics(pred):
    ids = pred.predictions
    label_ids = np.where(pred.label_ids == -100, tok.pad_token_id, pred.label_ids)
    hyp = [normalize(t) for t in tok.batch_decode(ids, skip_special_tokens=True)]
    ref = [normalize(t) for t in tok.batch_decode(label_ids, skip_special_tokens=True)]
    pairs = [(r, h) for r, h in zip(ref, hyp) if r]
    refs, hyps = [p[0] for p in pairs], [p[1] or "∅" for p in pairs]
    return {"wer": 100 * jiwer.wer(refs, hyps), "cer": 100 * jiwer.cer(refs, hyps)}


args = Seq2SeqTrainingArguments(
    output_dir=f"{OUT}/checkpoints",
    per_device_train_batch_size=2 if DRY_RUN else 16,
    gradient_accumulation_steps=1 if DRY_RUN else 2,
    per_device_eval_batch_size=2 if DRY_RUN else 16,
    learning_rate=1e-5,
    warmup_steps=0 if DRY_RUN else 300,
    max_steps=4 if DRY_RUN else 3000,
    lr_scheduler_type="linear",
    gradient_checkpointing=not DRY_RUN,
    fp16=torch.cuda.is_available(),
    eval_strategy="steps",
    eval_steps=2 if DRY_RUN else 500,
    save_steps=2 if DRY_RUN else 500,
    save_total_limit=2,
    load_best_model_at_end=True,
    metric_for_best_model="wer",
    greater_is_better=False,
    predict_with_generate=True,
    generation_max_length=225,
    logging_steps=1 if DRY_RUN else 50,
    dataloader_num_workers=0 if DRY_RUN else 2,
    remove_unused_columns=False,
    report_to=["none"],
)

trainer = Seq2SeqTrainer(
    model=model,
    args=args,
    train_dataset=train_ds,
    eval_dataset=eval_ds,
    data_collator=Collator(),
    compute_metrics=compute_metrics,
    # renamed from `tokenizer` to `processing_class` in newer transformers
    **({"processing_class": processor.feature_extractor}
       if "processing_class" in inspect.signature(Seq2SeqTrainer.__init__).parameters
       else {"tokenizer": processor.feature_extractor}),
)

t0 = time.time()
trainer.train()
train_minutes = (time.time() - t0) / 60

# Evaluation on held-out test sets
model = trainer.model
model.config.use_cache = True
model.eval()
results = {"base_model": BASE_MODEL, "train_clips": len(train_ds), "train_minutes": round(train_minutes, 1),
           "best_eval": trainer.state.best_metric, "log_history": trainer.state.log_history, "tests": {}}
device = model.device
for name, ds in test_sets.items():
    refs, hyps = [], []
    for i in range(0, len(ds), 16):
        chunk = ds[i:i + 16]
        feats = processor.feature_extractor([a["array"] for a in chunk["audio"]], sampling_rate=SR,
                                            return_tensors="pt").input_features.to(device, model.dtype)
        with torch.no_grad():
            out = model.generate(feats, language="amharic", task="transcribe", max_new_tokens=225)
        hyps += [normalize(t) for t in tok.batch_decode(out, skip_special_tokens=True)]
        refs += chunk["text"]
    pairs = [(r, h or "∅") for r, h in zip(refs, hyps) if r]
    results["tests"][name] = {
        "clips": len(pairs),
        "wer": round(100 * jiwer.wer([p[0] for p in pairs], [p[1] for p in pairs]), 2),
        "cer": round(100 * jiwer.cer([p[0] for p in pairs], [p[1] for p in pairs]), 2),
        "examples": [{"ref": r, "hyp": h} for r, h in pairs[:15]],
    }
    print(name, results["tests"][name]["wer"], results["tests"][name]["cer"])

# Export
hf_dir, ct2_dir = f"{OUT}/whisper_small_amharic", f"{OUT}/whisper_small_amharic_ct2"
if torch.cuda.is_available():
    model.half()
model.save_pretrained(hf_dir)
processor.save_pretrained(hf_dir)
# faster-whisper and the CTranslate2 converter read preprocessor_config.json and tokenizer.json;
# newer transformers folds the former into processor_config.json, and only the fast tokenizer
# writes the latter, so write both explicitly.
processor.feature_extractor.to_json_file(os.path.join(hf_dir, "preprocessor_config.json"))
WhisperTokenizerFast.from_pretrained(BASE_MODEL, language="amharic", task="transcribe").save_pretrained(hf_dir)
subprocess.run(["ct2-transformers-converter", "--model", hf_dir, "--output_dir", ct2_dir,
                "--quantization", "int8", "--copy_files", "tokenizer.json", "preprocessor_config.json",
                "--force"], check=not DRY_RUN)

with open(f"{OUT}/metrics.json", "w", encoding="utf-8") as f:
    json.dump(results, f, ensure_ascii=False, indent=2)
shutil.rmtree(f"{OUT}/checkpoints", ignore_errors=True)
print(json.dumps({k: v for k, v in results.items() if k != "log_history"}, ensure_ascii=False, indent=2)[:4000])
