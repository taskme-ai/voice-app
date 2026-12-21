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
import hashlib
import os
import sys


class WhisperEngine:
    name = "whisper"

    def __init__(self, model, compute_type, language, beam_size):
        from faster_whisper import WhisperModel
        self.language = language
        self.beam_size = beam_size
        try:
            # PC内の保存済みモデルだけを使う（アプリは起動中にダウンロードしない）
            self.model = WhisperModel(model, device="cpu", compute_type=compute_type,
                                      local_files_only=True)
        except Exception as e:
            raise RuntimeError(
                "予備の Whisper が入っていません。"
                "入れるには download_models.py --whisper を実行してください。") from e

    def transcribe(self, audio):
        segments, _ = self.model.transcribe(
            audio, language=self.language, beam_size=self.beam_size, vad_filter=True
        )
        return "".join(s.text for s in segments).strip()


class HaasEngine:
    name = "haas"
    # 4bit版の重み。配布元に載っている SHA-256 と一致しなければ使わない
    WEIGHTS = "output/haas-ja-q4.safetensors"
    SHA256 = "559901173f1b651fea2d6c776d3eef2b1b69a857b7a31cb7043a38c05c62443f"

    def __init__(self, haas_dir, device="cpu", threads=4):
        path = os.path.join(haas_dir, self.WEIGHTS)
        if not os.path.exists(path):
            raise FileNotFoundError(
                f"Haas の重みが見つかりません（{path}）。download_models.py を実行してください。")
        digest = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                digest.update(block)
        if digest.hexdigest() != self.SHA256:
            raise ValueError("Haas の重みの SHA-256 が一致しません。download_models.py で取り直してください。")
        # haas.py / packing.py は書き換えずに、そのフォルダから読み込む
        if haas_dir not in sys.path:
            sys.path.insert(0, haas_dir)
        import torch
        from haas import Haas, inference_dtype, segments
        self.torch = torch
        self.segments = segments
        torch.set_num_threads(threads)
        self.weights = self.WEIGHTS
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
