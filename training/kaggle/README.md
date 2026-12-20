# Kis Defter training

`train_whisper_amharic.py` fine-tunes `openai/whisper-small` on Amharic and exports the CTranslate2 INT8
model the bot loads. It runs as a Kaggle script on one T4 GPU (about 5 hours).

```bash
# Set "id" in kernel-metadata.json to <your-kaggle-username>/kis-defter-whisper-amharic first.
kaggle kernels push -p training/kaggle --accelerator NvidiaTeslaT4
kaggle kernels output <your-kaggle-username>/kis-defter-whisper-amharic -p results/ \
    --file-pattern "whisper_small_amharic_ct2/.*|metrics.json"
```

`DRY_RUN=1 python training/kaggle/train_whisper_amharic.py` runs a few steps of whisper-tiny on a
handful of clips on the CPU, to check the script end to end before spending GPU time. It needs the
training dependencies the script installs on Kaggle (`torch`, `transformers`, `datasets<4`, `jiwer`,
`ctranslate2`, `librosa`, `accelerate`).
