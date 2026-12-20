# -*- coding: utf-8 -*-
"""macOS のキー操作、二重起動防止、画面情報。"""
import ctypes
import errno
import os
import signal
import socket
import subprocess
import threading

UI_FONT = "Hiragino Sans"
_LOCK_SOCK = []
_kb = None


def accessibility_granted():
    """キー送信前に macOS のアクセシビリティ許可を確認する。"""
    framework = ctypes.CDLL(
        "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
    )
    framework.AXIsProcessTrusted.restype = ctypes.c_bool
    framework.AXIsProcessTrusted.argtypes = []
    return bool(framework.AXIsProcessTrusted())


def _keyboard():
    global _kb
    if not accessibility_granted():
        raise PermissionError(
            "アクセシビリティが未許可です。システム設定 → プライバシーとセキュリティ → "
            "アクセシビリティで音声入力アプリ（端末から起動した場合は Terminal）を許可し、"
            "アプリを再起動してください。"
        )
    # macOS の入力ソース照会はメインスレッド限定。ワーカーでは初期化しない。
    if _kb is None and threading.current_thread() is not threading.main_thread():
        raise RuntimeError("キー操作が未初期化です。音声入力アプリを再起動してください。")
    from pynput.keyboard import Controller, Key
    if _kb is None:
        _kb = Controller()
    return _kb, Key


def prepare_keyboard():
    """録音ワーカー開始前にメインスレッドで入力ソースを読み込む。"""
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("prepare_keyboard はメインスレッドから呼んでください")
    if not accessibility_granted():
        print("アクセシビリティが未許可です。許可後にアプリを再起動してください。")
        return False
    _keyboard()
    print("貼り付け用キーボードを初期化しました。")
    return True


def paste():
    kb, key = _keyboard()
    with kb.pressed(key.cmd):
        kb.press("v")
        kb.release("v")


def press_enter():
    kb, key = _keyboard()
    kb.press(key.enter)
    kb.release(key.enter)


def single_instance(port=53197):
    """ローカルポートを保持して二重起動を防ぐ。終了時に OS が解放する。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
        sock.listen(1)
    except OSError as exc:
        sock.close()
        if exc.errno == errno.EADDRINUSE:
            return False
        raise
    _LOCK_SOCK.append(sock)
    return True


def kill_stale_instance(port=53197):
    """二重起動防止のポートを握ったまま応答しない先住者（固まった残骸）を強制終了する。
    音声入力のエンジン以外は消さない。1つでも終了させたら True。"""
    try:
        pids = subprocess.run(
            ["/usr/sbin/lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
            capture_output=True, text=True, timeout=5).stdout.split()
        killed = False
        for pid in pids:
            command = subprocess.run(["/bin/ps", "-p", pid, "-o", "command="],
                                     capture_output=True, text=True, timeout=5).stdout
            if "voice_app.py" in command and int(pid) != os.getpid():
                os.kill(int(pid), signal.SIGKILL)
                killed = True
        return killed
    except Exception:
        return False


def _as(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def message_box(text, title="音声入力"):
    script = (f'display dialog {_as(text)} with title {_as(title)} '
              'buttons {"OK"} default button 1')
    try:
        subprocess.run(["/usr/bin/osascript", "-e", script], check=False, timeout=30)
    except subprocess.TimeoutExpired:
        pass


def virtual_screen(root):
    """Cocoa の下原点を Tk の上原点へ変換し、全ディスプレイを囲む領域を返す。"""
    try:
        from AppKit import NSScreen
        screens = list(NSScreen.screens())
        main_top = screens[0].frame().size.height
        frames = [screen.frame() for screen in screens]
        left = min(f.origin.x for f in frames)
        right = max(f.origin.x + f.size.width for f in frames)
        top = min(main_top - f.origin.y - f.size.height for f in frames)
        bottom = max(main_top - f.origin.y for f in frames)
        return int(left), int(top), int(right - left), int(bottom - top)
    except Exception:
        return (root.winfo_vrootx(), root.winfo_vrooty(),
                root.winfo_vrootwidth(), root.winfo_vrootheight())


def hide_dock_icon():
    try:
        from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
        NSApplication.sharedApplication().setActivationPolicy_(
            NSApplicationActivationPolicyAccessory)
    except ImportError:
        pass
