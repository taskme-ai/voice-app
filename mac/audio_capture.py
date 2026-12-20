# -*- coding: utf-8 -*-
"""
マイクの音を読み取って標準出力へ流すだけの小さなプロセス。voice_handsfree.py が起動する。

【なぜ本体と別プロセスなのか】
macOS では、使っているマイクを抜いた前後に録音を止めようとすると、OS の音声部品
（CoreAudio / PortAudio）の中で永久に固まることがある（実際に音声入力.app が終了
できなくなった）。本体の中で起きるとアプリごと動かなくなるので、録音だけをこの別
プロセスに任せ、固まったら本体が強制終了して作り直せるようにしている。

【出力の形式】
  1行目     : JSON {"name": 使用マイク名, "devices": [[番号, 名前], ...], "via_default": 真偽}
  2行目以降 : 16kHz・モノラル・int16 の生の音声を 8000 バイト（0.25秒）ずつ

【引数】
  --name  使いたいマイクの名前（完全一致）。無ければ次の --prefer、それも無ければ OS の既定
  --prefer  優先するマイク名に含まれる語（カンマ区切り・大文字小文字は区別しない）

終了コード: 2=入力できるマイクが無い / 3=マイクを開けなかった
"""
import argparse
import json
import os
import queue
import sys

SAMPLE_RATE = 16000
BLOCK_FRAMES = 4000


def list_inputs(sd):
    """入力できるデバイス [(番号, 名前), ...]。同じ名前は最初の1件だけ。"""
    out, seen = [], set()
    for i, d in enumerate(sd.query_devices()):
        name = d.get("name", "")
        if d.get("max_input_channels", 0) > 0 and name and name not in seen:
            seen.add(name)
            out.append((i, name))
    return out


def choose(sd, devices, name, prefer):
    """使うマイクを (番号, 名前, 既定を使ったか) で返す。無ければ None。"""
    if name:
        for i, n in devices:
            if n == name:
                return i, n, False
    words = [w.strip().lower() for w in (prefer or "").split(",") if w.strip()]
    for i, n in devices:
        if any(w in n.lower() for w in words):
            return i, n, False
    default = sd.default.device[0]
    for i, n in devices:
        if i == default:
            return i, n, True
    return (devices[0] + (True,)) if devices else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="")
    parser.add_argument("--prefer", default="")
    args = parser.parse_args()

    import sounddevice as sd

    devices = list_inputs(sd)
    picked = choose(sd, devices, args.name, args.prefer)
    if picked is None:
        print("入力できるマイクがありません。", file=sys.stderr)
        os._exit(2)
    index, name, via_default = picked

    audio = queue.Queue()

    def callback(indata, frames, time_info, status):
        audio.put(indata.copy())

    try:
        stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16",
            device=index, callback=callback, blocksize=BLOCK_FRAMES,
        )
        stream.start()
    except Exception as exc:
        print(f"マイクを開けません（{name}）: {exc}", file=sys.stderr)
        os._exit(3)

    out = sys.stdout.buffer
    header = {"name": name, "devices": devices, "via_default": via_default}
    out.write((json.dumps(header, ensure_ascii=False) + "\n").encode("utf-8"))
    out.flush()

    parent = os.getppid()
    while True:
        try:
            data = audio.get(timeout=1.0)
        except queue.Empty:
            if os.getppid() != parent:   # 親（音声入力本体）が消えたら置き去りにならないよう終わる
                os._exit(0)
            continue
        try:
            out.write(data.tobytes())
            out.flush()
        except OSError:                  # 親が受け取りをやめた
            os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"マイク係でエラー: {exc}", file=sys.stderr)
        os._exit(1)
