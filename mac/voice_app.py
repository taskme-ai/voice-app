# -*- coding: utf-8 -*-
"""
音声入力システム（フローティングUI版・黒い窓なし）

デスクトップのアイコンからダブルクリックで起動。画面右上に小さなバーが出て、
  読み込み中=オレンジ / 待機中=グレー / 口述中=赤
で状態が分かる。「✕ 終了」で完全終了、バーをドラッグで移動。

二重起動はしない（すでに起動していれば、そちらのバーを右上に呼び戻して終わる）。
バーが見当たらないときは、デスクトップのアイコンをもう一度ダブルクリックすれば戻る。

バー右の「▼」で下に折りたたみパネルが開き、使用中マイクの確認と切り替えが
できる（切り替えは待機中のみ）。

操作は voice_handsfree と同じ:
  「デシベル」で口述開始 → 話す → 「エンター」で送信 / 「ストップ」で待機へ
動作ログは voice.log に出力されます。
"""
import os
import sys
import time
import platform_mac
import threading

BASE = os.path.dirname(os.path.abspath(__file__))
SMOKE = os.environ.get("VOICE_APP_SMOKE") == "1"
# 2回目の起動が「バーを右上に出して」と伝えるための合図ファイル
SHOW_FILE = os.path.join(BASE, ".show_request")

# pythonw(黒い窓なし)では標準出力が無いので、ログをファイルに逃がす
# 肥大化対策: 1MBを超えていたら voice.log.old に退避して新しく始める
# （直近の履歴は .old に残るので、合計でも最大2MB程度に収まる）
if not SMOKE:
    try:
        _log_path = os.path.join(BASE, "voice.log")
        if os.path.exists(_log_path) and os.path.getsize(_log_path) > 1_000_000:
            os.replace(_log_path, _log_path + ".old")
        # buffering=1（行ごとに書き出し）: 終了時に書き残しが消えないようにする
        _log = open(_log_path, "a", encoding="utf-8", buffering=1)
        sys.stdout = _log
        sys.stderr = _log
    except Exception:
        pass

import tkinter as tk

from voice_handsfree import HandsFree, STANDBY, DICTATION, TRANSCRIBING

LOADING = "LOADING"

# 状態ごとの表示（テキスト, 色）
STYLE = {
    LOADING:      ("● 読み込み中", "#e0a030"),
    STANDBY:      ("● 待機中",     "#9aa0a6"),
    DICTATION:    ("● 口述中",     "#e0413a"),
    TRANSCRIBING: ("● 記述中",     "#4a90d9"),
}

BG = "#202124"
FG = "#e8eaed"
SUB = "#9aa0a6"
BAR_W = 300
PANEL_W = 310

ui_state = [LOADING]          # 別スレッドから書き換える共有変数
ui_device = ["（取得中）"]     # 使用中マイク名（engine から通知）


def _pretty_name(name):
    """生のデバイス名を短く読みやすい表示名に整える。"""
    low = name.lower()
    if "shokz" in low or "opencomm" in low:
        return "ヘッドセット (Shokz)"
    if any(token in low for token in ("macbook", "mac mini", "built-in", "内蔵")):
        return "Mac内蔵マイク"
    return " ".join(name.split())   # 改行・余分な空白をならす


def _is_preferred(name):
    """普段使う2つ（PC内蔵・Shokz）だけを既定表示にするための判定。"""
    return _pretty_name(name) in (
        "ヘッドセット (Shokz)",
        "Mac内蔵マイク",
    )


class FloatingMic:
    def __init__(self, root):
        self.root = root
        self.hf = None
        self._expanded = False
        self._show_all = False     # True で全デバイス、False で普段使う2つだけ
        self._radios = []
        self._tick = 0             # 見張り（_ensure_visible）を数秒おきに走らせる用
        self.dev_var = tk.IntVar(value=-1)

        root.overrideredirect(True)        # 枠なし
        root.attributes("-topmost", True)  # 常に手前
        root.configure(bg=BG)
        try:
            root.attributes("-alpha", 0.95)
        except Exception:
            pass

        # 画面右上に配置
        sw = root.winfo_screenwidth()
        root.geometry(f"{BAR_W}x40+{sw - BAR_W - 16}+32")

        # --- 上部バー ---
        self.bar = tk.Frame(root, bg=BG)
        self.bar.pack(side="top", fill="x")

        self.label = tk.Label(self.bar, text=STYLE[LOADING][0], fg=STYLE[LOADING][1],
                              bg=BG, font=(platform_mac.UI_FONT, 11, "bold"))
        self.label.pack(side="left", padx=(10, 4), pady=8)

        close = tk.Label(self.bar, text="✕ 終了", fg=FG, bg=BG,
                         font=(platform_mac.UI_FONT, 10, "bold"), cursor="hand2")
        close.pack(side="right", padx=(4, 8))
        close.bind("<Button-1>", lambda e: self.quit())

        self.toggle = tk.Label(self.bar, text="▼", fg=SUB, bg=BG,
                               font=(platform_mac.UI_FONT, 9, "bold"), cursor="hand2")
        self.toggle.pack(side="right", padx=(4, 0))
        self.toggle.bind("<Button-1>", lambda e: self._toggle_panel())

        # 停止ボタン: 誤って口述中になったとき、内容を出力せず捨てて待機へ戻す
        # （声の「ストップ」は内容を出力してから待機へ。こちらは破棄する点が違う）
        self.stop = tk.Label(self.bar, text="■停止", fg=SUB, bg=BG,
                             font=(platform_mac.UI_FONT, 9, "bold"), cursor="hand2")
        self.stop.pack(side="right", padx=(4, 2))
        self.stop.bind("<Button-1>", lambda e: self._cancel())

        self._last_action = 0.0
        self._target = None
        self.start = tk.Label(self.bar, text="▶開始", fg=SUB, bg=BG,
                              font=(platform_mac.UI_FONT, 9, "bold"), cursor="hand2")
        self.start.pack(side="right", padx=(4, 2))
        self.start.bind("<Button-1>", self._start)


        # --- 折りたたみパネル（既定は非表示）---
        self.panel = tk.Frame(root, bg=BG)
        self.cur_label = tk.Label(self.panel, text="", fg=FG, bg=BG, anchor="w",
                                  justify="left", font=(platform_mac.UI_FONT, 9),
                                  wraplength=PANEL_W - 24)
        self.cur_label.pack(side="top", fill="x", padx=12, pady=(0, 4))
        self.note = tk.Label(self.panel, text="", fg="#e0a030", bg=BG, anchor="w",
                             font=(platform_mac.UI_FONT, 8))
        self.note.pack(side="top", fill="x", padx=12)
        self.list_frame = tk.Frame(self.panel, bg=BG)
        self.list_frame.pack(side="top", fill="x", padx=8, pady=(2, 8))

        # バーのドラッグで移動
        for widget in (root, self.bar, self.label):
            widget.bind("<Button-1>", self._drag_start)
            widget.bind("<B1-Motion>", self._drag_move)
        # 右クリックでも終了
        root.bind("<Button-3>", lambda e: self.quit())

        self._poll()

    def _drag_start(self, e):
        self._dx, self._dy = e.x, e.y

    def _drag_move(self, e):
        x = self.root.winfo_x() + e.x - self._dx
        y = self.root.winfo_y() + e.y - self._dy
        self.root.geometry(f"+{x}+{y}")

    # --- 折りたたみパネル ---
    def _toggle_panel(self):
        if self._expanded:
            self.panel.pack_forget()
            self._expanded = False
            self.toggle.config(text="▼")
        else:
            self._build_list()
            self.panel.pack(side="top", fill="x")
            self._expanded = True
            self.toggle.config(text="▲")
        self._resize()

    def _resize(self):
        # 右端の位置を固定したまま、開閉でウィンドウサイズを変える
        self.root.update_idletasks()
        right = self.root.winfo_x() + self.root.winfo_width()
        if self._expanded:
            w = PANEL_W
            h = self.bar.winfo_reqheight() + self.panel.winfo_reqheight()
        else:
            w, h = BAR_W, 40
        x = max(0, right - w)
        y = self.root.winfo_y()
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _build_list(self):
        for w in self.list_frame.winfo_children():
            w.destroy()
        self._radios = []
        if self.hf is None:
            tk.Label(self.list_frame, text="読み込み中...", fg=SUB, bg=BG,
                     font=(platform_mac.UI_FONT, 9)).pack(anchor="w")
            return
        cur = self.hf.device
        self.dev_var.set(-1 if cur is None else cur)

        devs = self.hf.list_input_devices()
        if not self._show_all:
            devs = [(i, n) for (i, n) in devs if _is_preferred(n)]
        # 表示名で重複排除（内蔵マイクは複数の接続方式で重複して出るため）
        items, seen = [(-1, "既定のマイク")], set()
        for idx, name in devs:
            disp = _pretty_name(name)
            if disp in seen:
                continue
            seen.add(disp)
            items.append((idx, disp))

        for idx, disp in items:
            rb = tk.Radiobutton(
                self.list_frame, text=disp, value=idx, variable=self.dev_var,
                command=self._on_pick, bg=BG, fg=FG, selectcolor=BG,
                activebackground=BG, activeforeground=FG, highlightthickness=0,
                font=(platform_mac.UI_FONT, 9), anchor="w", justify="left",
                wraplength=PANEL_W - 40,
            )
            rb.pack(anchor="w", fill="x")
            self._radios.append(rb)

        link_text = "▾ 普段のマイクだけ表示" if self._show_all else "▸ すべてのマイクを表示"
        link = tk.Label(self.list_frame, text=link_text, fg=SUB, bg=BG,
                        cursor="hand2", font=(platform_mac.UI_FONT, 8))
        link.pack(anchor="w", pady=(6, 0))
        link.bind("<Button-1>", lambda e: self._toggle_all())

        self._refresh_enabled()

    def _toggle_all(self):
        self._show_all = not self._show_all
        self._build_list()
        self._resize()

    def _remember_target(self):
        from AppKit import NSWorkspace
        front = NSWorkspace.sharedWorkspace().frontmostApplication()
        if front and front.processIdentifier() != os.getpid():
            self._target = front
            return True
        return False

    def _start(self, event):
        if self.hf is None or time.monotonic() - self._last_action < 0.45:
            return
        state = ui_state[0]
        if state not in (STANDBY, DICTATION) or self.hf.state != state:
            return
        self._last_action = time.monotonic()
        # バーのクリックで音声入力が最前面になった場合だけ入力先へ戻す。
        if not self._remember_target() and self._target and not self._target.isTerminated():
            from AppKit import NSApplicationActivateIgnoringOtherApps
            self._target.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
        if state == STANDBY:
            self.hf.start_dictation()
        else:
            self.hf.output_dictation()

    def _cancel(self):
        if self.hf is not None and ui_state[0] == DICTATION:
            self.hf.cancel_dictation()

    def _on_pick(self):
        if self.hf is None or ui_state[0] != STANDBY:
            return
        v = self.dev_var.get()
        self.hf.set_device(None if v == -1 else v)

    def _refresh_enabled(self):
        standby = (ui_state[0] == STANDBY)
        state = "normal" if standby else "disabled"
        for rb in self._radios:
            rb.config(state=state)
        self.note.config(text="" if standby else "口述中は切り替えできません")

    def _ensure_visible(self):
        """バーを見失わないための見張り。常に手前を保ち、画面外に出ていたら右上へ戻す。
        起動アイコンをもう一度ダブルクリックしたとき（合図ファイル）も右上へ戻す。"""
        called_back = False
        try:
            if os.path.exists(SHOW_FILE):
                os.remove(SHOW_FILE)
                called_back = True
        except Exception:
            pass
        try:
            self.root.attributes("-topmost", True)   # 他アプリに前面を奪われても戻す
        except Exception:
            pass
        x, y = self.root.winfo_x(), self.root.winfo_y()
        w, h = self.root.winfo_width(), self.root.winfo_height()
        vx, vy, vw, vh = platform_mac.virtual_screen(self.root)
        # モニタを外した等で座標が画面の外に残ることがある。少しでも見えていればそのまま
        onscreen = (x + w > vx + 60 and x < vx + vw - 60
                    and y + h > vy + 20 and y < vy + vh - 20)
        if called_back or not onscreen:
            sw = self.root.winfo_screenwidth()
            self.root.geometry(f"+{max(0, sw - w - 16)}+32")
            self.root.deiconify()
            self.root.lift()

    def _poll(self):
        # Ctrl+Alt+Q でエンジンを止めたときは、バーも閉じてプロセスごと終わる
        if self.hf is not None and self.hf.quit_event.is_set():
            self.quit()
            return
        self._tick += 1
        if self._tick % 20 == 0:      # 3秒おき
            self._ensure_visible()
        text, color = STYLE.get(ui_state[0], STYLE[LOADING])
        self.label.config(text=text, fg=color)
        # 停止ボタンは口述中だけ赤く（押せることが分かるように）
        self._remember_target()
        self.start.config(text="✓出力" if ui_state[0] == DICTATION else "▶開始",
                          fg="#61d58c" if ui_state[0] in (STANDBY, DICTATION) else SUB)
        self.stop.config(fg="#e0413a" if ui_state[0] == DICTATION else SUB)
        if self._expanded:
            # 読み込み完了後に開いていたらリストを一度だけ作り直す
            if self.hf is not None and not self._radios:
                self._build_list()
                self._resize()
            self.cur_label.config(text=f"使用中: {ui_device[0]}")
            self._refresh_enabled()
        self.root.after(150, self._poll)

    def quit(self):
        try:
            if self.hf is not None:
                self.hf.quit_event.set()
                self.hf.stop_capture()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass
        # 読み込み中に閉じた場合など、聞き役だけが裏に残らないよう確実に終了する
        os._exit(0)


def start_engine(app):
    """別スレッド: モデル読み込み → 常時待機ループ。"""
    try:
        hf = HandsFree()
    except Exception as e:
        # 読み込み中のまま固まらないよう、理由を知らせて終了する
        print(f"起動できませんでした: {e}", flush=True)
        platform_mac.message_box(
            f"音声入力を起動できませんでした。\n\n理由: {e}\n\n"
            "モデルの入れ方は README の「モデル」の手順を見てください。")
        os._exit(1)
    hf.on_state = lambda s: ui_state.__setitem__(0, s)
    hf.on_device = lambda n: ui_device.__setitem__(0, _pretty_name(n))
    app.hf = hf
    hf.run()  # quit_event がセットされるまでブロック


def _existing_instance_responds(timeout=8.0):
    """合図ファイルが消えれば、先に起動している側が生きていてバーを呼び戻した証拠。
    （見張りは3秒おきに合図を確認する。消えないまま timeout を過ぎたら固まっている）"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not os.path.exists(SHOW_FILE):
            return True
        time.sleep(0.2)
    return False


def main():
    if not SMOKE and not platform_mac.single_instance():
        # すでに起動している → そちらのバーを右上に呼び戻し、この起動はやめる
        try:
            open(SHOW_FILE, "w").close()
        except Exception:
            pass
        if _existing_instance_responds():
            platform_mac.message_box(
                "音声入力はすでに起動しています。\n"
                "画面右上にバーを呼び戻しました。\n\n"
                "終了したいときは、バーの「✕ 終了」を押してください。",
                "音声入力")
            return
        # 呼び戻しに応えない＝先に起動していた側が固まっている。強制終了して代わりに起動する
        print("先に起動していた音声入力が応答しないため、強制終了して起動し直します。")
        platform_mac.kill_stale_instance()
        time.sleep(0.5)
        if not platform_mac.single_instance():
            platform_mac.message_box(
                "先に起動している音声入力が応答せず、終了もできませんでした。\n"
                "Macを再起動してからもう一度お試しください。",
                "音声入力")
            return
    try:
        if os.path.exists(SHOW_FILE):
            os.remove(SHOW_FILE)   # 前回の残りを消しておく
    except Exception:
        pass
    root = tk.Tk(className="decibel")
    root.title("decibel")
    # Tk が専用 NSApplication を作成してから Cocoa を初期化する。
    platform_mac.hide_dock_icon()
    app = FloatingMic(root)
    if SMOKE:
        # 描画確認だけして自動終了（モデル/マイクは使わない）
        root.after(800, root.destroy)
        root.mainloop()
        return
    platform_mac.prepare_keyboard()
    threading.Thread(target=start_engine, args=(app,), daemon=True).start()
    root.mainloop()
    # 通常の終了処理に入ると、音声部品の後始末で固まることがある。ここで確実に終わらせる
    os._exit(0)


if __name__ == "__main__":
    main()
