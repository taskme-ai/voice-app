# -*- coding: utf-8 -*-
"""
音声入力システム フェーズ1（コア検証版）

使い方:
  ホットキー（既定 Ctrl+Alt+V）を押すと録音開始（ピッと高い音）。
  もう一度押すと録音停止（低い音）→ 文字起こし → フィラー除去 →
  今カーソルがある入力欄に貼り付け。
  Ctrl+Alt+Q で終了。

すべてPC内で完結し、音声は外部に送信されません。
"""

import sys
import time
import threading

# Windowsコンソールが日本語(cp932)でも落ちないようUTF-8に
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

import numpy as np
import sounddevice as sd
import pyperclip
import platform_mac

from faster_whisper import WhisperModel

# ===== 設定（ここを変えるだけで調整できます） =====
MODEL_SIZE = "small"      # 精度を上げたいなら "medium"（ダウンロード約1.5GB・少し遅くなる）
LANGUAGE = "ja"           # 日本語
HOTKEY = "<ctrl>+<alt>+v"  # 録音の開始/停止トグル（Fキーはノートだと衝突しやすい）
QUIT_HOTKEY = "<ctrl>+<alt>+q"
SAMPLE_RATE = 16000       # Whisperは16kHz
INPUT_DEVICE = None       # None=既定マイク。番号を入れると特定マイクを使用
COMPUTE_TYPE = "int8"     # CPU向けの軽量設定

# フィラー（言いよどみ）リスト。
# Whisperは言いよどみを「、」区切りの独立した節として書き出す傾向があるため、
# 「その節がフィラーだけ」のときに節ごと削除する方式にしている。これにより
# 「その本」の「その」のように、語の一部を誤って消すことを防げる。
# 気になる語があればここに足してください（伸ばし棒・促音の重複は自動で吸収）。
FILLERS = [
    "え", "えー", "えっ", "えっと", "えと", "えーと", "えーっと",
    "ええ", "ええと", "ええっと",
    "あ", "あー", "あの", "あのー", "あのう",
    "その", "そのー",
    "う", "うー", "うーん", "ううん",
    "ん", "んー", "んーと",
    "まあ", "まー",
    "なんか",
]
# =================================================

import re


def _normalize(token: str) -> str:
    t = token.strip()
    t = re.sub(r"ー{2,}", "ー", t)   # 伸ばし棒の重複をまとめる
    t = re.sub(r"っ{2,}", "っ", t)   # 促音の重複をまとめる
    return t


_FILLER_SET = {_normalize(f) for f in FILLERS}
_SPLIT_RE = re.compile(r"([、。,.!?！？\s　]+)")


def remove_fillers(text: str) -> str:
    """フィラーだけの節を、その区切り記号ごと削除して整える。"""
    parts = _SPLIT_RE.split(text)
    out = []
    for i in range(0, len(parts), 2):
        clause = parts[i]
        delim = parts[i + 1] if i + 1 < len(parts) else ""
        if _normalize(clause) in _FILLER_SET:
            continue  # フィラーのみの節 → 節も区切りも捨てる
        out.append(clause + delim)
    result = "".join(out)
    result = re.sub(r"[ 　]+([。、！？!?])", r"\1", result)  # 句読点前の空白を除去
    result = re.sub(r"([。、！？!?])[ 　]+", r"\1", result)  # 句読点後の余分な空白を除去
    result = re.sub(r"、{2,}", "、", result)                 # 連続した読点を1つに
    result = re.sub(r"^[、。,.\s　]+", "", result)           # 行頭の句読点・空白を除去
    return result.strip()


# 録音状態
_recording = False
_frames = []
_stream = None
_lock = threading.Lock()
_quit_event = threading.Event()


def _beep(freq):
    try:
        sr = 44100
        n = int(sr * 0.15)
        wave = (0.4 ** 2 * 0.5) * np.sin(2 * np.pi * freq * np.arange(n) / sr)
        fade = min(int(sr * 0.02), n // 2)
        wave[:fade] *= np.linspace(0.0, 1.0, fade)
        wave[-fade:] *= np.linspace(1.0, 0.0, fade)
        sd.play(wave.astype(np.float32), sr, blocking=False)
    except Exception:
        pass


def _audio_callback(indata, frames_count, time_info, status):
    if _recording:
        _frames.append(indata.copy())


def start_recording():
    global _recording, _frames, _stream
    _frames = []
    _recording = True
    _stream = sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        device=INPUT_DEVICE,
        callback=_audio_callback,
    )
    _stream.start()
    print(f"● 録音中... （もう一度 {HOTKEY.upper()} で停止）")
    _beep(880)


def stop_and_process():
    global _recording, _stream
    _recording = False
    if _stream is not None:
        _stream.stop()
        _stream.close()
        _stream = None
    _beep(440)

    if not _frames:
        print("（音声がありません）")
        return

    audio = np.concatenate(_frames, axis=0).flatten().astype(np.float32)
    dur = len(audio) / SAMPLE_RATE
    print(f"■ 録音停止（{dur:.1f}秒）→ 文字起こし中...")

    t0 = time.time()
    segments, info = model.transcribe(
        audio,
        language=LANGUAGE,
        beam_size=5,
        vad_filter=True,  # 前後の無音を自動でカット
    )
    raw = "".join(s.text for s in segments).strip()
    elapsed = time.time() - t0

    cleaned = remove_fillers(raw)
    print(f"  認識（{elapsed:.1f}秒）: {raw}")
    print(f"  整形後          : {cleaned}")

    if cleaned:
        insert_text(cleaned)
        print("  → 入力欄に貼り付けました")
    else:
        print("  （除去後に文字が残りませんでした）")


def _copy_with_retry(text, tries=5, wait=0.1):
    """クリップボードが他アプリに一瞬使われていても、少し待ってやり直す。"""
    for i in range(tries):
        try:
            pyperclip.copy(text)
            return
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(wait)


def insert_text(text: str):
    """クリップボード経由でカーソル位置に貼り付け、元のクリップボードを復元。"""
    try:
        prev = pyperclip.paste()
    except Exception:
        prev = None
    _copy_with_retry(text)
    time.sleep(0.05)
    platform_mac.paste()
    time.sleep(0.25)
    if prev is not None:
        try:
            pyperclip.copy(prev)
        except Exception:
            pass


def toggle():
    with _lock:
        if not _recording:
            start_recording()
        else:
            stop_and_process()


def main():
    global model
    platform_mac.prepare_keyboard()
    print(f"音声認識モデル（{MODEL_SIZE}）を読み込み中...")
    try:
        # PC内の保存済みモデルだけを使う（起動中にダウンロードしない）
        model = WhisperModel(MODEL_SIZE, device="cpu", compute_type=COMPUTE_TYPE,
                             local_files_only=True)
    except Exception:
        print(f"モデル（{MODEL_SIZE}）が入っていません。download_models.py --hotkey を実行してください。")
        return
    print("準備完了。")
    print(f"  {HOTKEY.upper()}      : 録音 開始/停止")
    print(f"  {QUIT_HOTKEY.upper()}: 終了（効かない場合はこのウィンドウを閉じてください）")
    # pynput はキー監視の許可が必要なため、フェーズ1起動時だけ読み込む。
    try:
        from pynput import keyboard as pk
        hk = pk.GlobalHotKeys({HOTKEY: toggle, QUIT_HOTKEY: _quit_event.set})
        if not hk.IS_TRUSTED:
            print("ホットキーには入力監視の許可が必要です。声で操作する場合は常駐バーを起動してください。")
            return
        hk.start()
    except Exception as e:
        print(f"ホットキーを利用できません。常駐バーの音声操作をご利用ください: {e}")
        return
    try:
        _quit_event.wait()
    except KeyboardInterrupt:
        pass
    finally:
        hk.stop()
        if _stream is not None:
            _stream.stop()
            _stream.close()
    print("終了します。")


if __name__ == "__main__":
    main()
