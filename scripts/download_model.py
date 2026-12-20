"""
Download the fine-tuned Amharic speech model (CTranslate2 INT8, about 245 MB) from the GitHub release.

    python scripts/download_model.py [--dest results/whisper_small_amharic_ct2]
"""
import argparse
import os
import sys
import urllib.request

RELEASE_URL = "https://github.com/Kidusr/kis-defter/releases/download/model-v1"
FILES = ["model.bin", "config.json", "preprocessor_config.json", "tokenizer.json", "vocabulary.json"]
DEFAULT_DEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "results", "whisper_small_amharic_ct2")


def download(url: str, path: str) -> None:
    partial = path + ".part"
    with urllib.request.urlopen(url) as response, open(partial, "wb") as out:
        total = int(response.headers.get("Content-Length", 0))
        done = 0
        while chunk := response.read(1 << 20):
            out.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r  {os.path.basename(path)}: {done * 100 // total}%", end="", flush=True)
    os.replace(partial, path)
    print(f"\r  {os.path.basename(path)}: done ")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--dest", default=DEFAULT_DEST)
    args = parser.parse_args()

    os.makedirs(args.dest, exist_ok=True)
    for name in FILES:
        path = os.path.join(args.dest, name)
        if os.path.exists(path):
            print(f"  {name}: already present")
            continue
        download(f"{RELEASE_URL}/{name}", path)
    print(f"Model ready in {args.dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
