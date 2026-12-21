# -*- coding: utf-8 -*-
"""
音声入力で使うモデルを、配布元から取得するスクリプト（Windows・Mac 共通）。

  必須（引数なしで取得）
    Vosk 日本語モデル small-ja-0.22 … 合言葉・コマンドの聞き取り（約50MB）
    Haas-ja-v1.5 4bit版             … 文字起こし（約340MB）
  任意
    --whisper : Whisper large-v3-turbo … Haas が使えないときの予備（約1.6GB）
    --hotkey  : Whisper small          … ホットキー版（run.bat）用

通信するのは、このスクリプトを動かしたときだけです。アプリは起動中にダウンロードしません。
取得済みのものは取り直しません。Haas は取得後に SHA-256 を照合し、合わなければ消して止まります。

使い方
  Windows（リポジトリ直下で）: .venv\\Scripts\\python.exe download_models.py
  Mac（mac/ の中で）          : .venv/bin/python ../download_models.py
"""
import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")   # 利用情報は送らない

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent
IS_MAC = sys.platform == "darwin"
APP_DIR = ROOT / "mac" if IS_MAC else ROOT   # Vosk はアプリのフォルダの models/ に置く

VOSK_NAME = "vosk-model-small-ja-0.22"
VOSK_URL = f"https://alphacephei.com/vosk/models/{VOSK_NAME}.zip"
VOSK_ZIP_SIZE = 49704573                     # 配布元の zip の大きさ（2026-12-21 確認）

HAAS_REPO = "StudioYebisu-ship-it/Haas-ja-v1.5-Ternary-4bit"
HAAS_REVISION = "fcf26b08e09086a101995644c6d29cfc28cf9563"   # 2026-12-18 の版に固定
HAAS_FILES = ["haas.py", "packing.py", "fetch_data.py", "LICENSE", "NOTICE",
              "output/haas-ja-q4.safetensors"]
HAAS_WEIGHTS = "output/haas-ja-q4.safetensors"
HAAS_SHA256 = "559901173f1b651fea2d6c776d3eef2b1b69a857b7a31cb7043a38c05c62443f"

WHISPER_MODEL = "deepdml/faster-whisper-large-v3-turbo-ct2"   # 予備
HOTKEY_MODEL = "small"                                        # ホットキー版


def haas_dir():
    """アプリと同じ置き場所（環境変数 HAAS_DIR があればそちら）。"""
    env = os.environ.get("HAAS_DIR")
    if env:
        return Path(env).expanduser()
    if IS_MAC:
        return Path("~/AI/models/haas-ja-v1.5-q4").expanduser()
    return Path(r"C:\AI\models\haas-ja\v15")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(url, dest):
    """url を dest に保存する（進み具合を表示）。Mac の python.org 版でも証明書で失敗しないよう certifi を使う。"""
    try:
        import certifi
        import ssl
        context = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        context = None
    with urllib.request.urlopen(url, timeout=60, context=context) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            block = r.read(1 << 20)
            if not block:
                break
            f.write(block)
            done += len(block)
            if total:
                print(f"\r  {done * 100 // total}%（{done // 1_000_000}/{total // 1_000_000}MB）", end="", flush=True)
    print()


def get_vosk():
    dest = APP_DIR / "models" / VOSK_NAME
    if (dest / "graph" / "words.txt").exists():
        print(f"[Vosk] 取得済み: {dest}")
        return
    print(f"[Vosk] 取得中: {VOSK_URL}（約50MB）")
    with tempfile.TemporaryDirectory() as tmp:
        zpath = Path(tmp) / "vosk.zip"
        download(VOSK_URL, zpath)
        if zpath.stat().st_size != VOSK_ZIP_SIZE:
            sys.exit("[Vosk] ファイルの大きさが配布元の値と違います。取得をやめました。")
        with zipfile.ZipFile(zpath) as z:
            names = z.namelist()
            if any(not n.startswith(VOSK_NAME + "/") or ".." in n for n in names):
                sys.exit("[Vosk] zip の中身が想定と違います。取得をやめました。")
            stage = Path(tmp) / "unzipped"
            z.extractall(stage)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(stage / VOSK_NAME), str(dest))
    print(f"[Vosk] 完了: {dest}")


def get_haas():
    d = haas_dir()
    weights = d / HAAS_WEIGHTS
    if weights.exists():
        if all((d / f).exists() for f in HAAS_FILES) and sha256(weights) == HAAS_SHA256:
            print(f"[Haas] 取得済み（SHA-256 一致）: {d}")
            return
        weights.unlink()   # 壊れている・違うものは取り直す
    from huggingface_hub import hf_hub_download
    print(f"[Haas] 取得中: huggingface.co/{HAAS_REPO}（約340MB）→ {d}")
    for name in HAAS_FILES:
        hf_hub_download(HAAS_REPO, name, revision=HAAS_REVISION, local_dir=str(d))
    got = sha256(weights)
    if got != HAAS_SHA256:
        weights.unlink()
        sys.exit(f"[Haas] SHA-256 が一致しません（{got}）。重みファイルを消して止めました。")
    print(f"[Haas] 完了（SHA-256 一致）: {d}")


def get_whisper(name, label):
    from faster_whisper import download_model
    print(f"[{label}] 取得中（取得済みなら確認だけ）: {name}")
    print(f"[{label}] 完了: {download_model(name)}")


def main():
    parser = argparse.ArgumentParser(description="音声入力のモデルを配布元から取得する")
    parser.add_argument("--whisper", action="store_true",
                        help="予備の Whisper large-v3-turbo も取得する（約1.6GB）")
    parser.add_argument("--hotkey", action="store_true",
                        help="ホットキー版（run.bat）用の Whisper small も取得する")
    args = parser.parse_args()

    get_vosk()
    get_haas()
    if args.whisper:
        get_whisper(WHISPER_MODEL, "Whisper（予備）")
    if args.hotkey:
        get_whisper(HOTKEY_MODEL, "Whisper small（ホットキー版）")
    print("\nすべて完了しました。アプリを起動できます。")
    if not args.whisper:
        print("予備の Whisper は取得していません（Haas が使えないときは、アプリが止まって知らせます）。")


if __name__ == "__main__":
    main()
