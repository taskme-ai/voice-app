# -*- coding: utf-8 -*-
"""
文字起こしエンジン（「音声 → 文字列」の係）を差し替えられるようにする部品。

どちらも transcribe(audio) -> str の同じ形で呼べる:
  audio = 16kHz・モノラル・float32 の numpy 配列（-1.0〜1.0）

  HaasEngine    : 日本語専用の Haas-ja-v1.5（4bit版。既定。30秒のコマに縛られない）
  WhisperEngine : faster-whisper（Haas が使えないときの予備）

モデルは作ったときに1回だけ読み込み、あとは使い回す（常駐）。
選ばれた方しか読み込まないので、使わない方のメモリは食わない。
どちらもPC内で完結し、外部へは何も送らない。
"""
import os
import sys


class WhisperEngine:
    name = "whisper"

    def __init__(self, model, compute_type, language, beam_size):
        from faster_whisper import WhisperModel
        self.language = language
        self.beam_size = beam_size
        try:
            # まずPC内の保存済みモデルを使う（ネット接続を待たない＝起動が速く固まらない）
            self.model = WhisperModel(model, device="cpu", compute_type=compute_type,
                                      local_files_only=True)
        except Exception:
            # 保存済みがない（初回など）ときだけダウンロードする
            print("保存済みモデルが見つからないためダウンロードします...")
            self.model = WhisperModel(model, device="cpu", compute_type=compute_type)

    def transcribe(self, audio):
        segments, _ = self.model.transcribe(
            audio, language=self.language, beam_size=self.beam_size, vad_filter=True
        )
        return "".join(s.text for s in segments).strip()


class HaasEngine:
    name = "haas"
    # 置き場所の中で最初に見つかった重みを使う。v1.5 は output\ の下にあり、
    # 精度の高い4bit版を優先（読み込み時に展開されるので、速さとメモリは三値版と同じ）
    WEIGHTS = ["output/haas-ja-q4.safetensors", "output/haas-ja-ternary.safetensors",
               "haas-ja-ternary.safetensors"]

    def __init__(self, haas_dir, device="cpu", threads=4):
        # haas.py / packing.py は書き換えずに、そのフォルダから読み込む
        if haas_dir not in sys.path:
            sys.path.insert(0, haas_dir)
        import torch
        from haas import Haas, inference_dtype, segments
        self.torch = torch
        self.segments = segments
        torch.set_num_threads(threads)
        path = next((p for p in (os.path.join(haas_dir, w) for w in self.WEIGHTS)
                     if os.path.exists(p)), os.path.join(haas_dir, self.WEIGHTS[-1]))
        self.weights = os.path.relpath(path, haas_dir)
        try:
            self.model = Haas.load(path, device=device, dtype=inference_dtype(device))
            self.device = device
        except Exception as e:
            if device == "cpu":
                raise
            # GPU系（mps等）で失敗したら CPU でやり直す
            print(f"  Haas: {device} で読み込めないため CPU に切り替えます: {e}")
            self.model = Haas.load(path, device="cpu", dtype=inference_dtype("cpu"))
            self.device = "cpu"

    def transcribe(self, audio):
        wave = self.torch.from_numpy(audio)
        # 30秒を超える音声は、無音の位置で分けてから文字にする
        return "".join(self.model.transcribe([chunk])[0]
                       for chunk in self.segments(wave)).strip()
