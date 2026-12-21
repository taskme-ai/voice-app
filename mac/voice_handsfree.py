# -*- coding: utf-8 -*-
"""
音声入力システム フェーズ2（完全ハンズフリー）

合言葉「デシベル」で口述開始 → 話す → 「エンター」でEnter / 「ストップ」で待機に戻る。
常時待機の聞き役は Vosk（軽量・コマンド専用）、本文の文字起こしは Haas（既定）または Whisper。
すべてPC内で完結し、音声は外部に送信されません。

終了: Ctrl+Alt+Q（または黒いウィンドウの「×」）
"""

import hashlib
from pathlib import Path
import sys
import os
import re
import json
import time
import queue
import ctypes
import subprocess
import tempfile
import wave
import threading

# Windowsコンソールが日本語(cp932)でも落ちないようUTF-8に
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

import numpy as np
import platform_mac
from vosk import Model, KaldiRecognizer
from faster_whisper import WhisperModel

# Phase1 の整形・貼り付けを再利用
from voice_input import remove_fillers, insert_text


# ===== 設定（ここを変えるだけで調整できます） =====
BASE = os.path.dirname(os.path.abspath(__file__))
VOSK_MODEL_PATH = os.path.join(BASE, "models", "vosk-model-small-ja-0.22")
# 本文の精度。速度優先に戻すなら "small"（体感で約2.4倍速いが誤変換は増える）
WHISPER_MODEL = "deepdml/faster-whisper-large-v3-turbo-ct2"
COMPUTE_TYPE = "int8"
LANGUAGE = "ja"
SAMPLE_RATE = 16000
INPUT_DEVICE_NAME = None       # None=下の優先マイクを自動選択。マイク名（完全一致）で固定も可
# 起動時に優先して使うマイク（名前にこの語を含むもの）。見つからなければMacの既定
PREFERRED_MIC_WORDS = ["macbook", "mac mini", "内蔵マイク", "built-in", "shokz", "opencomm"]

# マイクの抜き差し対策（録音は audio_capture.py という別プロセスが担当。理由はそちらの説明を参照）
CAPTURE_SCRIPT = os.path.join(BASE, "audio_capture.py")
CHUNK_BYTES = 4000 * 2         # 録音プロセスが送ってくる1回分（0.25秒・int16）
STALL_SEC = 3.0                # 音が来なくなってから、録音プロセスを作り直すまで
START_GRACE_SEC = 15.0         # 起動直後はマイクを開くのに時間がかかるので長めに待つ

WAKE_WORD = "デシベル"           # 口述を始める合言葉
CMD_SEND = "エンター"          # 文字を入れて Enter（一般語の「送信」より誤爆しにくい）
CMD_STOP = "ストップ"          # 文字を入れて待機へ（Enterなし）
MAX_DICTATION_SEC = 600        # 言い忘れ対策: 超えたら自動確定（待機へ）。10分
QUIT_HOTKEY = "<ctrl>+<alt>+q"

# Whisperが答えを何通り試すか。5=候補を5つ比べる／1=いちばん有力な1つだけ。
# 1にすると約1割速い。「雑になるのでは?」と思うところだが、今使っているturboは
# 元々1で動かす前提で作られたモデルなので、5と1で出力は完全に一致した
# （2026-09-11 実測）。迷ったら5に戻してよい。速度が1割変わるだけ。
BEAM_SIZE = 1

# ===== 先行文字起こし（長い口述の待ち時間を減らす仕組み）=====
#
# 【何をしているか】
#   昔: 「エンター」と言ってから、話した全部をまとめて文字にしていた。
#       → 5分話したら、話し終わってから1分以上待つことになる。
#   今: 話している最中に、文の切れ目で区切って裏で先に文字にしておく。
#       → 「エンター」の時点で残っているのは最後の一区切りだけ。
#         3.2分の口述で 待ち50秒 → 8.8秒 になった（2026-09-11 実測）。
#
# 【なぜ25秒も待ってから区切るのか（ここが直感に反するところ）】
#   Whisperは音声を「30秒のコマ」単位でしか処理できない。5秒の音声を渡しても、
#   残り25秒を空白で埋めて30秒として処理するので、時間は変わらない。
#   実測でも 2秒の音声＝約8秒、16秒の音声＝約8秒と横ばいで、30秒を超えた
#   ところで倍にはね上がる階段状だった。
#   つまり細かく区切るのは損（同じ8秒の処理を回数だけ増やす）。
#   30秒のコマをぎりぎりまで使い切るのが一番効率がいい、というのが25秒の理由。
#
#   この性質のせいで、短い口述（30秒以内）はこの仕組みでは速くならない。
#   ひと言だけ喋っても約8秒かかるのは、Whisperの作りによる下限。
SEG_MIN_SEC = 25.0      # ここまでは区切らない。超えたら次の無音で区切る
SEG_MAX_SEC = 29.0      # 無音が来なくてもここで強制的に区切る（30秒のコマを越えないため）
SILENCE_RMS = 300       # 音の大きさがこれ未満なら「無音」とみなす（マイクが拾う雑音の少し上）
SILENCE_HOLD_SEC = 0.4  # 無音がこれだけ続いたら「文の切れ目」と判断する

# 合図音（ビープ）の設定
BEEP_VOLUME = 40               # 0=無音 〜 100=最大。25→35→40と調整（2026-08-30）
BEEP_FADE_MS = 20              # 音の立ち上がり/終わりをなめらかにする長さ。硬さが取れて耳に優しい

# 誤変換の置換辞書。日本語として存在しない誤りだけを入れること。
# （例:「応答」→「口頭」のように、誤りの側が正しい言葉でもある語は危険なので入れない）
CORRECTIONS = {
    "高へん": "あかへん",
    "たか変": "あかへん",
    "ご知": "誤字",
}
# =================================================

STANDBY, DICTATION = "STANDBY", "DICTATION"
TRANSCRIBING = "TRANSCRIBING"   # 文字起こし〜挿入までの数秒（UI表示用）


_coreaudio = None


def default_input_id():
    """OSが「いま既定にしている入力デバイス」の識別番号。マイクの抜き差しで変わる。
    マイクが1つも無いと 0。調べられなかったときは None。"""
    global _coreaudio
    try:
        if _coreaudio is None:
            lib = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
            lib.AudioObjectGetPropertyData.argtypes = [
                ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                ctypes.c_void_p, ctypes.c_void_p]
            lib.AudioObjectGetPropertyData.restype = ctypes.c_int32
            _coreaudio = lib
        # kAudioObjectSystemObject の 'dIn '（既定の入力デバイス）/ 'glob'（全体）/ 要素0
        address = (ctypes.c_uint32 * 3)(0x64496E20, 0x676C6F62, 0)
        device, size = ctypes.c_uint32(0), ctypes.c_uint32(4)
        status = _coreaudio.AudioObjectGetPropertyData(
            1, ctypes.byref(address), 0, None, ctypes.byref(size), ctypes.byref(device))
        return device.value if status == 0 else None
    except Exception:
        return None


# 末尾に紛れ込んだコマンド語を落とす安全網（Whisperの表記ゆれも吸収）
_TRAIL_WORDS = [
    "エンター", "エンタ", "えんたー", "enter",
    "ストップ", "すとっぷ", "stop",
    "ボイス", "ぼいす", "voice",
    "送信", "そうしん",
]
# 句読点は半角も混ざる（Whisperは半角の ? を出すことがある）。
# 「エンターエンター」と2回言われた場合も落とせるよう (?:...)+ で繰り返しを許す。
_TRAIL_CMD_RE = re.compile(
    r"(?:[、。.,!?！？\s]*(?:" + "|".join(map(re.escape, _TRAIL_WORDS)) + r"))+"
    r"[、。.,!?！？\s]*$",
    re.IGNORECASE,
)


# 送信の合図を認識した場合だけ、引用符や分かち書きにも対応する。
_SEND_SUFFIX = re.compile(
    r'(?:[「『“"（(]?'
    r'(?:[エえｴペぺ]\s*[ンんﾝ]\s*[タたﾀ][ーｰ〜～あぁ]*|enter|ｅｎｔｅｒ)'
    r'(?:\s*キー)?[\s、。,.，．!?！？…」』”"）)]*)+$', re.IGNORECASE)
_OUTPUT = object()


class HaasEngine:
    def __init__(self):
        root = Path(os.getenv("HAAS_DIR", "~/AI/models/haas-ja-v1.5-q4")).expanduser().resolve()
        weights = root / "output" / "haas-ja-q4.safetensors"
        with weights.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != "559901173f1b651fea2d6c776d3eef2b1b69a857b7a31cb7043a38c05c62443f":
            raise ValueError("Haas SHA-256 mismatch")

        import torch
        threads = os.getenv("HAAS_THREADS")
        if not threads:
            threads = subprocess.check_output(
                ["/usr/sbin/sysctl", "-n", "hw.perflevel0.physicalcpu"], text=True)
        torch.set_num_threads(int(threads))
        sys.path.insert(0, str(root))
        try:
            from haas import Haas, inference_dtype, segments
            self.cpu = Haas.load(str(weights), device="cpu", dtype=inference_dtype("cpu"))
            self.mps = None
            if os.getenv("DEVICE", "cpu") == "mps":
                try:
                    self.mps = Haas.load(str(weights), device="mps", dtype=inference_dtype("mps"))
                except Exception as exc:
                    print("Haas MPS読み込み失敗、CPUを使用:", type(exc).__name__)
        finally:
            sys.path.remove(str(root))
        self.segments = segments
        self.corrections = {}
        extra = os.getenv("HAAS_CORRECTIONS")
        if extra:
            self.corrections = json.loads(Path(extra).expanduser().read_text(encoding="utf-8"))
            if not isinstance(self.corrections, dict) or not all(
                    k and isinstance(v, str) for k, v in self.corrections.items()):
                raise ValueError("Invalid Haas dictionary")

    def transcribe(self, audio):
        import torch
        if SAMPLE_RATE != 16000:
            from scipy.signal import resample_poly
            audio = resample_poly(audio, 16000, SAMPLE_RATE)
        chunks = list(self.segments(torch.from_numpy(audio.clip(-1, 1))))
        def run(model):
            return "".join(model.transcribe([chunk])[0] for chunk in chunks)

        with torch.inference_mode():
            result = run(self.cpu)
            # 試験用MPSは毎回CPUと比較し、差があれば以後CPUのみ使用
            if self.mps is not None:
                try:
                    candidate = run(self.mps)
                    if candidate == result:
                        return candidate.strip()
                    print("Haas MPS出力差、CPUに戻します")
                except Exception as exc:
                    print("Haas MPS失敗、CPUに戻します:", type(exc).__name__)
                self.mps = None
            return result.strip()


class HandsFree:
    def _load_whisper(self):
        print(f"Whisper（{WHISPER_MODEL}）読み込み中...")
        try:
            # PC内の保存済みモデルだけを使う（アプリは起動中にダウンロードしない）
            self.whisper = WhisperModel(
                WHISPER_MODEL, device="cpu", compute_type=COMPUTE_TYPE,
                local_files_only=True,
            )
        except Exception as exc:
            raise RuntimeError(
                "予備の Whisper が入っていません。"
                "入れるには download_models.py --whisper を実行してください。") from exc

    def _fallback(self, reason):
        print("Haas失敗:", reason, flush=True)
        try:
            self._load_whisper()
        except Exception as exc:
            if self.haas is not None:
                # 口述の途中で失敗した。Whisper が無いので Haas のまま続け、この区切りは飛ばす
                platform_mac.message_box(
                    f"Haasでエラーが出たため、この部分は文字にできませんでした。\n理由: {reason}\n{exc}")
                raise
            # 起動時: Haas も予備の Whisper も使えない
            raise RuntimeError(f"Haasを読み込めませんでした（{reason}）。\n{exc}") from exc
        self.haas = None
        platform_mac.message_box("Haasを使用できないためWhisperに切り替えました。")

    def _load_engine(self):
        self.haas = None
        if os.getenv("VOICE_ENGINE", "haas") != "haas":
            self._load_whisper()
            return
        try:
            self.haas = HaasEngine()
            print("Haas v1.5 4bit 準備完了")
            return
        except Exception as exc:
            reason = f"読み込み {type(exc).__name__}: {exc}"
        self._fallback(reason)

    def __init__(self):
        self._load_engine()
        print("Vosk（合言葉・コマンド）読み込み中...")
        try:
            self.vmodel = Model(VOSK_MODEL_PATH)
        except Exception as exc:
            raise FileNotFoundError(
                f"Vosk の日本語モデルを読み込めません（{VOSK_MODEL_PATH}）。"
                "download_models.py を実行してください。") from exc
        grammar = json.dumps([WAKE_WORD, CMD_SEND, CMD_STOP, "[unk]"], ensure_ascii=False)
        self.rec = KaldiRecognizer(self.vmodel, SAMPLE_RATE, grammar)

        self.q = queue.Queue()
        self.state = STANDBY
        self.buffer = []           # int16 numpy chunks
        self.dict_start = 0.0
        self.running = True
        self.quit_event = threading.Event()
        self.start_event = threading.Event()
        self.cancel_event = threading.Event()  # UIの停止ボタン（口述を出力せず破棄）
        self.on_state = None       # UIへ状態を通知するコールバック（STANDBY/DICTATION を渡す）
        self.on_device = None      # UIへ使用中マイク名を通知するコールバック
        self.device_name = INPUT_DEVICE_NAME  # 指定したマイク名（None=自動）
        self.current_name = "不明"  # 実際に使っているマイク名
        self.devices = []          # 入力できるマイク [(番号, 名前)]。録音プロセスを作るたびに更新
        self._via_default = True   # 今のマイクはOSの既定を使ったものか（優先語・指定ではない）
        self._capture = None       # 録音プロセス（audio_capture.py）
        self._restart_capture = threading.Event()  # 立てると録音プロセスを作り直す

        # 先行文字起こし用の道具4つ。seg_q が「順番待ちの列」、parts が「できあがった文字」。
        # 列に並べた順に1人の係が処理するので、結果は話した順どおりに並ぶ。
        self.seg_q = queue.Queue()
        self.parts = []            # (世代, 文字起こし結果) の並び
        self.gen = 0               # 口述の世代。中断した口述の結果を捨てるために使う
        self.silence_run = 0.0     # 連続した無音の長さ（秒）
        self.seg_sec = 0.0         # 現在の区切りにたまっている音声の長さ（秒）

    def _beep(self, freq, dur=150):
        """合図音を鳴らす。音声部品(PortAudio)を本体で使うと、マイクの抜き差しで固まる
        恐れがあるため、WAVを作って macOS 標準の afplay に任せる。"""
        if BEEP_VOLUME <= 0:
            return
        try:
            path = os.path.join(tempfile.gettempdir(),
                                f"voice-app-beep-{freq}-{dur}-{BEEP_VOLUME}.wav")
            if not os.path.exists(path):
                sr = 44100
                n = int(sr * dur / 1000)
                amp = (BEEP_VOLUME / 100.0) ** 2 * 0.5   # 耳の感じ方に合わせて二乗で効かせる
                wave_data = amp * np.sin(2 * np.pi * freq * np.arange(n) / sr)
                fade = min(int(sr * BEEP_FADE_MS / 1000), n // 2)
                if fade > 0:
                    wave_data[:fade] *= np.linspace(0.0, 1.0, fade)
                    wave_data[-fade:] *= np.linspace(1.0, 0.0, fade)
                with wave.open(path, "wb") as f:
                    f.setnchannels(1)
                    f.setsampwidth(2)
                    f.setframerate(sr)
                    f.writeframes((wave_data * 32767).astype(np.int16).tobytes())
            subprocess.Popen(["/usr/bin/afplay", path], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

    @staticmethod
    def _trailing_command(text):
        """Vosk結果の「最後のトークン」だけを返す。
        本物のコマンドは必ず言い終わりに来る（例: '[unk] [unk] ストップ'）。
        一方「ステップ」のような似た音は文中で拾われるため後ろに語が続く
        （例: '[unk] ストップ [unk] [unk]'）。末尾限定にすることでこれを弾く。"""
        tokens = text.split()
        return tokens[-1] if tokens else ""

    def _transcribe(self, audio_i16):
        """ひと区切りの音声を文字にする（整形前の生テキスト）。"""
        audio = audio_i16.astype(np.float32) / 32768.0
        if self.haas is not None:
            try:
                return self.haas.transcribe(audio)
            except Exception as exc:
                reason = "文字起こし " + type(exc).__name__
            self._fallback(reason)
        segments, _ = self.whisper.transcribe(
            audio, language=LANGUAGE, beam_size=BEAM_SIZE, vad_filter=True
        )
        return "".join(s.text for s in segments).strip()

    def _transcriber(self):
        """裏で動き続ける「文字起こし係」。区切られた音声を、届いた順に文字にする。

        アプリ起動中ずっと動いている担当者のようなもの。seg_q（＝順番待ちの列）に
        音声が置かれるのを待ち、置かれたら1つずつ処理して結果を parts に積む。
        係は1人だけなので、話した順番どおりに並ぶ（複数人にすると順番が狂う）。
        """
        while self.running:
            item = self.seg_q.get()
            if item is None:
                self.seg_q.task_done()
                continue
            gen, audio_i16 = item
            try:
                text = self._transcribe(audio_i16)
            except Exception as e:
                print(f"  文字起こし失敗（この区切りは飛ばします）: {e}")
                text = ""
            self.parts.append((gen, text))
            self.seg_q.task_done()

    def _flush_segment(self):
        """今たまっている音声を、ひと区切りとして文字起こし係の列に並べる。

        gen（＝何回目の口述か）を一緒に渡しておく。停止ボタンで捨てられた口述の
        結果が、次の口述に混ざらないようにするための札のようなもの。
        """
        if not self.buffer:
            return
        self.seg_q.put((self.gen, np.concatenate(self.buffer).reshape(-1)))
        self.buffer = []
        self.seg_sec = 0.0
        self.silence_run = 0.0

    def _collect_text(self, send=False):
        """全部の区切りが文字になるのを待って、つなげて仕上げる。

        「エンター」と言った時点で、たいていは最後の一区切りだけが処理中。
        seg_q.join() がその終わりを待つ（ここが体感の待ち時間＝約8秒）。
        つないだ後に、末尾のコマンド語の除去・誤変換の修正・フィラー除去を
        まとめてかける。区切りごとにやらないのは、文がまたいでいる可能性が
        あるため（例:「えーっと」が区切りの境目で分断されている場合）。
        """
        self.seg_q.join()
        # 札（gen）が今の口述と同じものだけを拾う＝捨てた口述の残りは混ざらない
        raw = "".join(t for g, t in self.parts if g == self.gen)
        self.parts = []
        if send:
            raw = _SEND_SUFFIX.sub("", raw)
        raw = _TRAIL_CMD_RE.sub("", raw)   # 末尾のコマンド語を除去
        for wrong, right in CORRECTIONS.items():
            raw = raw.replace(wrong, right)
        if self.haas is not None:
            for wrong, right in self.haas.corrections.items():
                raw = raw.replace(wrong, right)
        text = remove_fillers(raw)
        return _SEND_SUFFIX.sub("", text).rstrip() if send else text

    def _maybe_cut(self, chunk):
        """いま来た音の一切れを見て、「ここで区切る」かどうかを決める。

        マイクからは0.25秒ずつ音が届くので、その都度ここを通る。判断は2つだけ:
          ・25秒を超えていて、0.4秒の無音（＝文の切れ目）が来た → 区切る
          ・無音が来ないまま29秒たった → 待たずに区切る（30秒のコマを越えないため）
        区切ると、そこまでの音声が裏の文字起こし係に渡される。
        """
        self.seg_sec += len(chunk) / SAMPLE_RATE
        # 音の大きさを測る。RMS=その一切れの音の平均的な振れ幅。静かなら小さい値になる
        rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
        if rms < SILENCE_RMS:
            self.silence_run += len(chunk) / SAMPLE_RATE   # 無音が続いている
        else:
            self.silence_run = 0.0                          # 声が出たら数え直し
        if self.seg_sec >= SEG_MAX_SEC or (
            self.seg_sec >= SEG_MIN_SEC and self.silence_run >= SILENCE_HOLD_SEC
        ):
            self._flush_segment()

    def _drain(self):
        try:
            while True:
                self.q.get_nowait()
        except queue.Empty:
            pass

    def _finalize(self, send):
        print("  文字起こし中...")
        if self.on_state:
            self.on_state(TRANSCRIBING)   # この後 _to_standby() で待機表示に戻る
        self._flush_segment()          # 残りを回し、全区切りの完了を待つ
        text = self._collect_text(send)
        if text:
            try:
                insert_text(text)
                if send:
                    time.sleep(0.05)
                    platform_mac.press_enter()
                print(f"  挿入: {text}" + ("  → 送信(Enter)" if send else ""))
            except Exception as e:
                # 貼り付け失敗（クリップボード等）でもアプリは止めない
                print(f"  貼り付け失敗（内容: {text}）: {e}")
        else:
            print("  （文字なし）")
        # 文字起こし中に溜まった音声を破棄し、認識器をリセット
        self._drain()
        self.rec.Reset()

    def _enter_dictation(self):
        self.state = DICTATION
        self.buffer = []
        self.gen += 1
        self.parts = []
        self.seg_sec = 0.0
        self.silence_run = 0.0
        self.dict_start = time.time()
        self._beep(880)
        print(f"● 口述中...（『{CMD_SEND}』でEnter / 『{CMD_STOP}』で待機へ）")
        if self.on_state:
            self.on_state(DICTATION)

    def _to_standby(self):
        self.state = STANDBY
        self._beep(440)
        print(f"○ 待機中...（『{WAKE_WORD}』で開始）")
        if self.on_state:
            self.on_state(STANDBY)

    def _handle(self, word):
        if self.state == STANDBY:
            if word == WAKE_WORD:
                self._enter_dictation()
        else:  # DICTATION
            if word in (CMD_SEND, CMD_STOP):
                # コマンド語の音声も本文バッファに残したまま全体を Whisper に渡す。
                # （手前で切り詰めると文末が欠けるため。）文字起こし後に末尾の
                # コマンド語を _TRAIL_CMD_RE で落とす。
                send = (word == CMD_SEND)
                # 受付合図（この後、文字起こし→挿入。数秒かかるので鳴らす）
                self._beep(988 if send else 660)
                self._finalize(send=send)
                self._to_standby()

    def _worker(self):
        while self.running:
            try:
                self._worker_step()
            except Exception as e:
                # 想定外のエラーでも聞き役スレッドを死なせない（最後の安全網）
                print(f"  エラーが発生しましたが継続します: {e}")
                self.buffer = []
                self._drain()
                self.rec.Reset()
                if self.state != STANDBY:
                    self._to_standby()

    def start_dictation(self):
        if self.state == STANDBY:
            self.start_event.set()

    def output_dictation(self):
        # 先に届いた音声を処理してから、同じ口述だけを確定する。
        if self.state == DICTATION:
            self.q.put((_OUTPUT, self.gen))

    def cancel_dictation(self):
        """UIの停止ボタン用: 口述内容を出力せずに捨てて待機へ戻す。"""
        self.cancel_event.set()

    def _worker_step(self):
        if self.start_event.is_set():
            self.start_event.clear()
            if self.state == STANDBY:
                self.rec.Reset()
                self._handle(WAKE_WORD)
        if self.cancel_event.is_set():
            self.cancel_event.clear()
            if self.state == DICTATION:
                print("  （停止ボタン: この口述は出力せず破棄）")
                self.buffer = []
                self.gen += 1      # 処理中の区切りの結果は世代違いとして捨てられる
                self.parts = []
                self._drain()
                self.rec.Reset()
                self._to_standby()
        try:
            data = self.q.get(timeout=0.2)
        except queue.Empty:
            if self.state == DICTATION and time.time() - self.dict_start > MAX_DICTATION_SEC:
                print("  （長時間のため自動確定）")
                self._finalize(send=False)
                self._to_standby()
            return

        if isinstance(data, tuple) and data[0] is _OUTPUT:
            if self.state == DICTATION and data[1] == self.gen:
                self._finalize(send=False)
                self._to_standby()
            return
        if self.state == DICTATION:
            chunk = data.reshape(-1)
            self.buffer.append(chunk)
            self._maybe_cut(chunk)
            if time.time() - self.dict_start > MAX_DICTATION_SEC:
                print("  （長時間のため自動確定）")
                self._finalize(send=False)
                self._to_standby()
                return

        if self.rec.AcceptWaveform(data.reshape(-1).tobytes()):
            res = json.loads(self.rec.Result())
            word = self._trailing_command(res.get("text", ""))
            if self.state == DICTATION and word in (CMD_SEND, CMD_STOP):
                self._handle(word)
            elif self.state == STANDBY and word == WAKE_WORD:
                self._handle(word)

    # --- マイク（入力デバイス）---
    # 録音は audio_capture.py の別プロセスが行い、ここはその音を受け取って見張る。
    # 次の場合は録音プロセスを強制終了して作り直す（抜き差しからの自動復帰）:
    #   ・OSの既定マイクが変わった（抜いた・挿し直した・別のマイクに切り替わった）
    #   ・音が3秒以上届かない（録音が止まった）／録音プロセスが終了した
    #   ・UIでマイクを選び直した
    @property
    def device(self):
        """UIのラジオボタン用。指定または優先語で選んだマイクの番号。OSの既定なら None。"""
        if self._via_default:
            return None
        for index, name in self.devices:
            if name == self.current_name:
                return index
        return None

    def list_input_devices(self):
        """入力可能なデバイス [(番号, 名前), ...]。録音プロセスを作った時点の一覧。"""
        return list(self.devices)

    def set_device(self, index):
        """マイクを切り替える（待機中のみ有効）。録音プロセスの作り直しは裏で行う。"""
        if self.state != STANDBY:
            return False
        self.device_name = dict(self.devices).get(index) if index is not None else None
        print(f"  マイク切替: {self.device_name or '自動'}")
        self._restart_capture.set()
        return True

    def _announce_mic(self, name):
        self.current_name = name
        if self.on_device:
            self.on_device(name)

    def _spawn_capture(self):
        cmd = [sys.executable, CAPTURE_SCRIPT, "--prefer", ",".join(PREFERRED_MIC_WORDS)]
        if self.device_name:
            cmd += ["--name", self.device_name]
        try:
            errors = sys.stderr if sys.stderr.fileno() >= 0 else subprocess.DEVNULL
        except Exception:
            errors = subprocess.DEVNULL   # ログに出せない環境（端末なし等）では捨てる
        try:
            return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=errors)
        except Exception as e:
            print(f"  録音プロセスを起動できません: {e}")
            return None

    def _read_capture(self, proc, state):
        """録音プロセスの音を読み取り self.q に入れる（プロセスごとの読み取り係）。"""
        try:
            state["info"] = json.loads(proc.stdout.readline())
            while True:
                buf = proc.stdout.read(CHUNK_BYTES)
                if len(buf) < CHUNK_BYTES:
                    break
                chunk = np.frombuffer(buf, dtype=np.int16).reshape(-1, 1)
                if not state["last"]:
                    state["first_rms"] = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
                state["last"] = time.time()
                self.q.put(chunk)
        except Exception:
            pass
        finally:
            try:
                proc.stdout.close()
            except Exception:
                pass

    @staticmethod
    def _kill_capture(proc):
        """録音プロセスを強制終了する。固まっていても確実に消すため kill を使う。"""
        if proc is None:
            return
        try:
            proc.kill()
            proc.wait(timeout=3)
        except Exception:
            pass

    def stop_capture(self):
        """終了時用。録音プロセスを置き去りにしない。"""
        self._kill_capture(self._capture)

    def _capture_supervisor(self):
        while self.running:
            device_id = default_input_id()
            if device_id == 0:            # マイクが1つも無い（抜けている）。挿されるまで待つ
                if self.current_name != "（マイクなし）":
                    print("  マイクが見つかりません。接続を待っています。")
                    self._announce_mic("（マイクなし）")
                time.sleep(1.0)
                continue
            proc = self._spawn_capture()
            if proc is None:
                time.sleep(2.0)
                continue
            self._capture = proc
            self._restart_capture.clear()
            state = {"info": None, "last": 0.0, "first_rms": 0.0}
            threading.Thread(target=self._read_capture, args=(proc, state), daemon=True).start()
            started, announced = time.time(), False
            reason = "終了"
            while self.running:
                time.sleep(0.5)
                if self._restart_capture.is_set():
                    reason = "マイクを切り替えます"
                    break
                if proc.poll() is not None:
                    reason = f"録音プロセスが終了しました（コード {proc.returncode}）"
                    break
                if not announced and state["last"]:
                    info = state["info"]
                    self.devices = [tuple(d) for d in info["devices"]]
                    self._via_default = info["via_default"]
                    self._announce_mic(info["name"])
                    print(f"  マイク接続: {info['name']}（入力レベル {state['first_rms']:.0f}）")
                    announced = True
                idle = time.time() - (state["last"] or started)
                if idle > (STALL_SEC if state["last"] else START_GRACE_SEC):
                    reason = "音が届かなくなりました"
                    break
                if default_input_id() != device_id:
                    reason = "OSの既定マイクが変わりました"
                    break
            self._kill_capture(proc)
            if self.running:
                print(f"  録音をやり直します: {reason}")
                time.sleep(1.0)           # OS側のデバイス変更が落ち着くのを待つ

    def run(self):
        worker = threading.Thread(target=self._worker, daemon=True)
        worker.start()
        threading.Thread(target=self._transcriber, daemon=True).start()
        # 終了ホットキーは補助機能。入力監視が未許可でも声とバーで操作できる。
        hk = None
        try:
            from pynput import keyboard as pk
            candidate = pk.GlobalHotKeys({QUIT_HOTKEY: self.quit_event.set})
            if candidate.IS_TRUSTED:
                candidate.start()
                hk = candidate
            else:
                print("入力監視が未許可のため終了ホットキーは無効です。バーから終了できます。")
        except Exception as e:
            print(f"終了ホットキーを利用できません。バーから終了できます: {e}")
        threading.Thread(target=self._capture_supervisor, daemon=True).start()
        print("準備完了。")
        self._to_standby()
        print(f"  {QUIT_HOTKEY.upper()}: 終了")
        try:
            self.quit_event.wait()
        except KeyboardInterrupt:
            pass
        self.running = False
        if hk is not None:
            hk.stop()
        self.stop_capture()
        print("終了します。")


def main():
    platform_mac.prepare_keyboard()
    HandsFree().run()


if __name__ == "__main__":
    main()
