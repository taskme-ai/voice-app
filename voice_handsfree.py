# -*- coding: utf-8 -*-
"""
音声入力システム フェーズ2（完全ハンズフリー）

合言葉「ボイス」で口述開始 → 話す → 「エンター」でEnter / 「ストップ」で待機に戻る。
常時待機の聞き役は Vosk（軽量・コマンド専用）、本文の文字起こしは Whisper。
すべてPC内で完結し、音声は外部に送信されません。

終了: Ctrl+Alt+Q（または黒いウィンドウの「×」）
"""

import sys
import os
import re
import json
import time
import queue
import threading

# Windowsコンソールが日本語(cp932)でも落ちないようUTF-8に
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

import numpy as np
import sounddevice as sd
import keyboard
from vosk import Model, KaldiRecognizer

from engines import WhisperEngine, HaasEngine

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
INPUT_DEVICE = None            # None=下の優先マイクを自動選択。番号で固定も可
# 起動時に優先して使うマイク（名前にこの語を含むもの）。見つからなければWindows既定
PREFERRED_MIC_WORDS = ["スマート・サウンド", "smart sound"]

WAKE_WORD = "ボイス"           # 口述を始める合言葉
CMD_SEND = "エンター"          # 文字を入れて Enter（一般語の「送信」より誤爆しにくい）
CMD_STOP = "ストップ"          # 文字を入れて待機へ（Enterなし）
MAX_DICTATION_SEC = 600        # 言い忘れ対策: 超えたら自動確定（待機へ）。10分
QUIT_HOTKEY = "ctrl+alt+q"

# Whisperが答えを何通り試すか。5=候補を5つ比べる／1=いちばん有力な1つだけ。
# 1にすると約1割速い。「雑になるのでは?」と思うところだが、今使っているturboは
# 元々1で動かす前提で作られたモデルなので、5と1で出力は完全に一致した
# （2026-09-11 実測）。迷ったら5に戻してよい。速度が1割変わるだけ。
BEAM_SIZE = 1

# ===== 文字起こしエンジンの切り替え（2026-12-17 追加）=====
# "haas"（既定・日本語専用で速い）/ "whisper"（予備・これまでの書記）
# 環境変数 VOICE_ENGINE があればそちらが優先。Haas が読み込めない・失敗したときは
# 自動で Whisper に戻る（ログと通知で知らせる）。
ENGINE = os.environ.get("VOICE_ENGINE", "haas").strip().lower()
# Haas の置き場所（haas.py / packing.py / 重みファイルがあるフォルダ）
# Haas-ja-v1.5（4bit版）の置き場所
HAAS_DIR = os.environ.get("HAAS_DIR", r"C:\AI\models\haas-ja\v15")
HAAS_DEVICE = os.environ.get("HAAS_DEVICE", "cpu")
# 計算に使うCPUの数。作者のPC（i5-13420H）の性能コア数に合わせて4
HAAS_THREADS = int(os.environ.get("HAAS_THREADS", "4"))
# Haas専用の追加の誤変換辞書（任意）。{"誤り": "正しい", ...} の JSON。無ければ使わない
HAAS_CORRECTIONS_FILE = os.path.join(BASE, "haas_corrections.json")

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


def find_preferred_mic():
    """PREFERRED_MIC_WORDS に名前が合う入力デバイス番号を返す。無ければ None（=Windows既定）。"""
    try:
        for i, d in enumerate(sd.query_devices()):
            if d.get("max_input_channels", 0) <= 0:
                continue
            low = d.get("name", "").lower()
            if any(w.lower() in low for w in PREFERRED_MIC_WORDS):
                return i
    except Exception:
        pass
    return None

# 末尾に紛れ込んだコマンド語を落とす安全網（Whisperの表記ゆれも吸収）
# 本命は「文字にする前に音声からコマンド語を切り落とす」方（_finalize の trim_sec）。
# こちらは切り落とせなかったときの予備。ペンタ/ペンターは Haas の聞き違い（2026-12 のログ）
_TRAIL_WORDS = [
    "エンター", "エンタ", "えんたー", "enter", "ペンター", "ペンタ",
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


class HandsFree:
    def __init__(self):
        self.on_notice = None      # UIへお知らせ（Whisperへの切替など）を出すコールバック
        self._pending_notice = None
        self.engine = None
        self.extra_corrections = {}
        haas_error = None
        if ENGINE == "haas":
            try:
                t0 = time.time()
                print(f"Haas（{HAAS_DIR}・{HAAS_DEVICE}）読み込み中...")
                self.engine = HaasEngine(HAAS_DIR, HAAS_DEVICE, HAAS_THREADS)
                print(f"  Haas 読み込み完了（{time.time() - t0:.1f}秒・{self.engine.device}）")
                if os.path.exists(HAAS_CORRECTIONS_FILE):
                    with open(HAAS_CORRECTIONS_FILE, encoding="utf-8") as f:
                        self.extra_corrections = json.load(f)
            except Exception as e:
                self.engine = None
                haas_error = e
                self._pending_notice = f"Haas を読み込めなかったため Whisper で動きます。\n理由: {e}"
                print(f"  Haas 読み込み失敗 → Whisper に切り替えます: {e}")
        elif ENGINE != "whisper":
            print(f"  VOICE_ENGINE='{ENGINE}' は不明なので Whisper を使います")
        if self.engine is None:
            try:
                self._load_whisper()
            except Exception as e:
                if haas_error is None:
                    raise
                # Haas も予備の Whisper も使えない。両方の理由を伝える
                raise RuntimeError(f"Haas を読み込めませんでした（{haas_error}）。\n{e}") from e
        print("Vosk（合言葉・コマンド）読み込み中...")
        try:
            self.vmodel = Model(VOSK_MODEL_PATH)
        except Exception as exc:
            raise FileNotFoundError(
                f"Vosk の日本語モデルを読み込めません（{VOSK_MODEL_PATH}）。"
                "download_models.py を実行してください。") from exc
        grammar = json.dumps([WAKE_WORD, CMD_SEND, CMD_STOP, "[unk]"], ensure_ascii=False)
        self.rec = KaldiRecognizer(self.vmodel, SAMPLE_RATE, grammar)
        # 単語ごとの時刻も返させる。コマンド語を「言い始めた時刻」で音声を切るのに使う
        self.rec.SetWords(True)
        # Vosk に渡した音声の通算の長さ（サンプル数）。Vosk の時刻は Reset() しても
        # 0 に戻らず、起動からの通算で数える（2026-12-19 実測）ので、こちらも通算で数える
        self.rec_fed = 0

        self.q = queue.Queue()
        self.state = STANDBY
        self.buffer = []           # int16 numpy chunks
        self.dict_start = 0.0
        self.running = True
        self.quit_event = threading.Event()
        self.cancel_event = threading.Event()  # UIの停止ボタン（口述を出力せず破棄）
        self.start_event = threading.Event()   # UIの開始ボタン（「ボイス」と言うのと同じ）
        self.output_event = threading.Event()  # UIの出力ボタン（「ストップ」と言うのと同じ）
        self.on_state = None       # UIへ状態を通知するコールバック（STANDBY/DICTATION を渡す）
        self.device = INPUT_DEVICE # 使用中の入力デバイス番号（None=既定マイク）
        self.stream = None         # 録音ストリーム（マイク切替で張り替える）
        self.on_device = None      # UIへ使用中マイク名を通知するコールバック

        # 先行文字起こし用の道具4つ。seg_q が「順番待ちの列」、parts が「できあがった文字」。
        # 列に並べた順に1人の係が処理するので、結果は話した順どおりに並ぶ。
        self.seg_q = queue.Queue()
        self.parts = []            # (世代, 文字起こし結果) の並び
        self.gen = 0               # 口述の世代。中断した口述の結果を捨てるために使う
        self.silence_run = 0.0     # 連続した無音の長さ（秒）
        self.seg_sec = 0.0         # 現在の区切りにたまっている音声の長さ（秒）

    # --- マイクのコールバック（軽く保つ：キューに入れるだけ）---
    def _callback(self, indata, frames, time_info, status):
        self.q.put(indata.copy())

    def _beep(self, freq, dur=150):
        # サイン波を自前で鳴らす。winsound.Beep と違い音量を指定できる。
        if BEEP_VOLUME <= 0:
            return
        try:
            sr = 44100
            n = int(sr * dur / 1000)
            amp = (BEEP_VOLUME / 100.0) ** 2 * 0.5   # 耳の感じ方に合わせて二乗で効かせる
            wave = amp * np.sin(2 * np.pi * freq * np.arange(n) / sr)
            fade = min(int(sr * BEEP_FADE_MS / 1000), n // 2)
            if fade > 0:
                wave[:fade] *= np.linspace(0.0, 1.0, fade)
                wave[-fade:] *= np.linspace(1.0, 0.0, fade)
            sd.play(wave.astype(np.float32), sr, blocking=False)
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

    def _load_whisper(self):
        t0 = time.time()
        print(f"Whisper（{WHISPER_MODEL}）読み込み中...")
        self.engine = WhisperEngine(WHISPER_MODEL, COMPUTE_TYPE, LANGUAGE, BEAM_SIZE)
        self.extra_corrections = {}
        print(f"  Whisper 読み込み完了（{time.time() - t0:.1f}秒）")

    def _notify(self, message):
        print(f"  お知らせ: {message}")
        if self.on_notice:
            try:
                self.on_notice(message)
            except Exception:
                pass

    def _transcribe(self, audio_i16):
        """ひと区切りの音声を文字にする（整形前の生テキスト）。
        エンジンの違いはここ（と engines.py）の中に閉じ込めてある。"""
        audio = audio_i16.astype(np.float32) / 32768.0
        try:
            return self.engine.transcribe(audio)
        except Exception as e:
            if self.engine.name != "haas":
                raise
            # Haas が失敗したら Whisper に切り替えて、同じ区切りをやり直す
            print(f"  Haas 文字起こし失敗 → Whisper に切り替えます: {e}")
            haas = self.engine
            try:
                self._load_whisper()
            except Exception as e2:
                # 予備の Whisper が入っていない。Haas のまま続け、この区切りは飛ばす
                self.engine = haas
                self._notify(f"Haas でエラーが出たため、この部分は文字にできませんでした。\n"
                             f"理由: {e}\n{e2}")
                raise
            self._notify(f"Haas でエラーが出たため Whisper に切り替えました。\n理由: {e}")
            return self.engine.transcribe(audio)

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

    def _collect_text(self):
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
        raw = _TRAIL_CMD_RE.sub("", raw)   # 末尾のコマンド語を除去
        for wrong, right in {**CORRECTIONS, **self.extra_corrections}.items():
            raw = raw.replace(wrong, right)
        return remove_fillers(raw)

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

    def _trim_tail(self, trim_sec):
        """録音の末尾から trim_sec 秒を捨てる（＝コマンド語の音声を文字にしない）。
        コマンド語がすでに裏の文字起こしに回した区切りにまたがっている等、
        切り落とせないときは何もしない（末尾の文字を消す予備の仕組みに任せる）。"""
        cut = int(trim_sec * SAMPLE_RATE)
        total = sum(len(c) for c in self.buffer)
        if not (0 < trim_sec <= 4.0 and cut <= total):
            print(f"  （コマンド語の音声は切り落とせず: {trim_sec:.2f}秒）")
            return
        audio = np.concatenate(self.buffer).reshape(-1)[:total - cut]
        self.buffer = [audio] if len(audio) else []
        print(f"  コマンド語の音声を切り落とし（末尾 {trim_sec:.2f}秒）")

    def _finalize(self, send, trim_sec=None):
        print("  文字起こし中...")
        if self.on_state:
            self.on_state(TRANSCRIBING)   # この後 _to_standby() で待機表示に戻る
        if trim_sec is not None:
            self._trim_tail(trim_sec)
        self._flush_segment()          # 残りを回し、全区切りの完了を待つ
        text = self._collect_text()
        if text:
            try:
                insert_text(text)
                if send:
                    time.sleep(0.05)
                    keyboard.send("enter")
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
        print("○ 待機中...（『ボイス』で開始）")
        if self.on_state:
            self.on_state(STANDBY)

    def _handle(self, word, trim_sec=None):
        if self.state == STANDBY:
            if word == WAKE_WORD:
                self._enter_dictation()
        else:  # DICTATION
            if word in (CMD_SEND, CMD_STOP):
                # コマンド語は文字にしたくないので、Vosk が教えてくれた「言い始めた時刻」
                # から後ろの音声を切り落としてから文字にする（trim_sec＝末尾から何秒か）。
                # 時刻で切るので文末は欠けない（昔は決め打ちで切って文末が欠けた）。
                # 切り落とせなかったときは、文字起こし後に _TRAIL_CMD_RE で落とす。
                send = (word == CMD_SEND)
                # 受付合図（この後、文字起こし→挿入。数秒かかるので鳴らす）
                self._beep(988 if send else 660)
                self._finalize(send=send, trim_sec=trim_sec)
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

    def cancel_dictation(self):
        """UIの停止ボタン用: 口述内容を出力せずに捨てて待機へ戻す。"""
        self.cancel_event.set()

    def start_dictation(self):
        """UIの開始ボタン用: 「ボイス」と言ったのと同じく口述を始める（待機中のみ）。"""
        self.start_event.set()

    def output_dictation(self):
        """UIの出力ボタン用: 話した内容を文字にして貼り付け、待機へ戻る（Enterは押さない）。"""
        self.output_event.set()

    def _worker_step(self):
        if self.start_event.is_set():
            self.start_event.clear()
            if self.state == STANDBY:
                print("  （開始ボタン）")
                self._drain()
                self.rec.Reset()
                self._enter_dictation()
        if self.output_event.is_set():
            self.output_event.clear()
            if self.state == DICTATION:
                print("  （出力ボタン）")
                self._beep(660)
                self._finalize(send=False)   # ボタンなのでコマンド語の切り落としは不要
                self._to_standby()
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

        if self.state == DICTATION:
            chunk = data.reshape(-1)
            self.buffer.append(chunk)
            self._maybe_cut(chunk)
            if time.time() - self.dict_start > MAX_DICTATION_SEC:
                print("  （長時間のため自動確定）")
                self._finalize(send=False)
                self._to_standby()
                return

        accepted = self.rec.AcceptWaveform(data.reshape(-1).tobytes())
        self.rec_fed += len(data)
        if accepted:
            res = json.loads(self.rec.Result())
            word = self._trailing_command(res.get("text", ""))
            if self.state == DICTATION and word in (CMD_SEND, CMD_STOP):
                # コマンド語を言い始めた時刻 → 「今から何秒前か」に直す
                words = res.get("result") or []
                trim_sec = None
                if words and words[-1].get("word") == word:
                    trim_sec = self.rec_fed / SAMPLE_RATE - words[-1]["start"]
                self._handle(word, trim_sec)
            elif self.state == STANDBY and word == WAKE_WORD:
                self._handle(word)

    # --- マイク（入力デバイス）---
    def _open_stream(self):
        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16",
            device=self.device, callback=self._callback, blocksize=4000,
        )
        self.stream.start()

    def _close_stream(self):
        try:
            if self.stream is not None:
                self.stream.stop()
                self.stream.close()
        except Exception:
            pass
        self.stream = None

    def current_device_name(self):
        try:
            idx = self.device if self.device is not None else sd.default.device[0]
            return sd.query_devices(idx)["name"]
        except Exception:
            return "不明"

    def list_input_devices(self):
        """入力可能なデバイス [(番号, 名前), ...]。重複名は最初の1件に集約。"""
        out, seen = [], set()
        try:
            for i, d in enumerate(sd.query_devices()):
                name = d.get("name", "")
                if d.get("max_input_channels", 0) > 0 and name and name not in seen:
                    seen.add(name)
                    out.append((i, name))
        except Exception:
            pass
        return out

    def set_device(self, index):
        """マイクを切り替える（待機中のみ有効）。成功で True。"""
        if self.state != STANDBY:
            return False
        self.device = index
        self._close_stream()
        self._drain()
        self.rec.Reset()
        try:
            self._open_stream()
        except Exception as e:
            print(f"  マイク切替失敗: {e}")
            return False
        if self.on_device:
            self.on_device(self.current_device_name())
        print(f"  マイク切替: {self.current_device_name()}")
        return True

    def run(self):
        worker = threading.Thread(target=self._worker, daemon=True)
        worker.start()
        threading.Thread(target=self._transcriber, daemon=True).start()
        keyboard.add_hotkey(QUIT_HOTKEY, lambda: self.quit_event.set(), suppress=True)
        if self.device is None:
            self.device = find_preferred_mic()  # PC内蔵マイクを起動時の既定にする
        self._open_stream()
        print(f"準備完了。（エンジン: {self.engine.name}）")
        if self._pending_notice:
            self._notify(self._pending_notice)
        self._to_standby()
        if self.on_device:
            self.on_device(self.current_device_name())
        print(f"  {QUIT_HOTKEY.upper()}: 終了")
        try:
            self.quit_event.wait()
        except KeyboardInterrupt:
            pass
        self.running = False
        self._close_stream()
        print("終了します。")


def main():
    HandsFree().run()


if __name__ == "__main__":
    main()
