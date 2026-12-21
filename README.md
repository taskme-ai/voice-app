# 音声入力システム

声を文字にして、今カーソルがある入力欄に貼り付けるツール。
音声はすべて**PC内で処理**され、外部には送信されません（無料・オフライン）。

> **免責**：非エンジニアがAIと一緒に作ったツールです。動作保証・サポートはしません（質問・問い合わせも受け付けていません）。
> MITライセンスのとおり「現状のまま・無保証」で提供します。使う場合は自己責任でお願いします。

> ダウンロードしたものは、あなたのPCの中だけで動くコピーです。作者のPCや特定のサーバーにつながる仕組みはありません。
> 通信するのは、セットアップ時にモデルを配布元から取得するときだけです。

2つの使い方があります。

| モード | 起動 | 操作 |
|---|---|---|
| **ハンズフリー（通常）** | デスクトップの「音声入力」アイコンをダブルクリック | 画面右上に小さなバー。「ボイス」で開始、話して「エンター」でEnter、「ストップ」で待機へ |
| ハンズフリー（デバッグ用） | `run_handsfree.bat` | 上と同じ動作。黒い窓に動作ログが出る |
| ホットキー | `run.bat` | キーを押して録音、もう一度押して停止→貼り付け |

文字起こしは **Haas-ja-v1.5**（日本語専用・速い）が標準です。Haas が使えないときは、自動で Whisper に切り替わります。

---

## AIに導入を任せたい人向け

Claude Code や Codex のように、PCの中でコマンドを実行できるAIを使っているなら、下の文をそのまま渡せば、導入から起動まで手伝ってもらえます。
AIが提案した操作は、OKを出す前に一度読んでください。

```
このリポジトリを自分のPCに導入して、起動まで手伝ってください。
https://github.com/taskme-ai/voice-app

進め方：
1. まずREADMEを最後まで読み、「AIエージェント向けのルール」に沿って進める
2. 何かを入れる前に、PCの状態を確認して報告する（OS、Pythonの有無と版、空き容量）
3. インストール・ダウンロード・設定変更の前に、何をどこから取ってどこに入れるかを一覧で見せて、私のOKを待つ
4. 部品はこのフォルダの仮想環境（.venv）だけに入れ、PC全体の設定は変えない
5. モデルはREADMEに書かれた配布元からだけ取得し、SHA-256の照合が書かれていれば必ず照合する
6. セキュリティ機能を無効にする操作はしない。必要そうなら止めて私に聞く
7. Macのマイク・アクセシビリティなどの許可は私が自分で行うので、必要な項目だけ教える
8. 最後に起動して、動いたかどうかと、うまくいかなかった点を報告する
```

### AIエージェント向けのルール

このREADMEを読んで導入を手伝うAIは、次を守ってください。

1. 最初にOSを判定し、Windowsなら「セットアップ（Windows版）」、macOSなら「セットアップ（Mac版）」だけを実行する。両方を混ぜない
2. 実行前に確認して報告する：OSと版、Python（Windowsは `python --version`、Macは `python3.12 --version`）、空き容量（部品とモデルで数GB。Whisperのモデルだけで約1.6GB）
3. インストール・ダウンロード・環境変数の設定・ショートカット作成の前に、内容（何を・どこから・どこへ）を一覧にして、利用者の許可を取る
4. Pythonの部品は仮想環境（Windowsはリポジトリ直下の `.venv`、Macは `mac/.venv`）にだけ入れる。グローバル環境や `pip install --user` には入れない
5. モデルはこのREADMEに書かれた配布元からだけ取得する。Haasの重みは SHA-256 を照合し、一致しなければ使わずに報告する
6. WindowsのPyTorchは `requirements-haas.txt` の版（2.11.0）から上げない（理由は「設定」の注記）
7. Windowsのスマート アプリ コントロール、ウイルス対策、macOSのGatekeeperなど、セキュリティ機能を無効にする操作はしない。ブロックされたら止めて利用者に報告する
8. macOSの許可（マイク・アクセシビリティ・入力監視）は利用者が自分で設定する。AIは必要な項目を伝えるだけにする
9. 最後に起動を確認する。ログ（Windowsはリポジトリ直下の `voice.log`、Macは `mac/voice.log`）にエラーがないことを見て、画面右上のバーが「待機中」になったかを利用者に確認してもらう
10. 完了したら、入れたもの・置いた場所・起動の結果・うまくいかなかった点を報告する

---

## セットアップ（Windows版）

確認した環境：Windows 11、Python 3.14.4。`.venv/` と `models/` は容量が大きいため git に含めていません。以下で用意します。

1. **入手**：https://github.com/taskme-ai/voice-app で「Code」→「Download ZIP」を押し、好きな場所に展開する（git が使えるなら `git clone https://github.com/taskme-ai/voice-app.git` でも可）
2. **Python**：python.org から Python 3.14 を入れる。インストーラーで「Add python.exe to PATH」にチェックを入れる。`python --version` で確認
3. **部品**：展開したフォルダで次を実行する。部品はこのフォルダの `.venv` の中だけに入り、PC全体には入らない
   ```
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   .venv\Scripts\python.exe -m pip install -r requirements-haas.txt
   ```
   2行目は Haas 用の部品（PyTorch 2.11.0 固定。上げないこと。理由は「設定」の注記）
4. **モデル**

   | モデル | 必須？ | 入れ方 |
   |---|---|---|
   | Vosk 日本語モデル（small-ja-0.22） | 必須（合図の聞き取り） | 手動。https://alphacephei.com/vosk/models/vosk-model-small-ja-0.22.zip を、`models\vosk-model-small-ja-0.22\` になるよう解凍する |
   | Haas-ja-v1.5（4bit版） | 必須（文字起こしの標準） | 手動。下の「Haas の入れ方（Windows）」 |
   | Whisper large-v3-turbo（faster-whisper用の変換版） | 予備（Haas が使えないとき） | 自動。Haas が使えなかったときだけダウンロードされる（約1.6GB） |
   | Whisper small | ホットキー（`run.bat`）を使うときだけ | 自動。初回起動時にダウンロードされる |

5. **起動**：次でデスクトップに「音声入力」アイコンを作り、ダブルクリックする。画面右上のバーが「待機中」になれば完了。文字起こしは Haas で、使用中のエンジンはバーの「▼」で確認できる（Haas が読み込めなければ自動で Whisper に切り替わる）
   ```
   powershell -ExecutionPolicy Bypass -File create_shortcut.ps1
   ```
   ログを見ながら確かめたいときは `run_handsfree.bat` で起動する（黒い窓と `voice.log` にログが出る）。

### Haas の入れ方（Windows）

1. 配布元から Haas のファイルを取得する。既定の置き場所は `C:\AI\models\haas-ja\v15`
   ```
   .venv\Scripts\python.exe -c "from huggingface_hub import hf_hub_download as d; [d('StudioYebisu-ship-it/Haas-ja-v1.5-Ternary-4bit', f, local_dir=r'C:\AI\models\haas-ja\v15') for f in ['haas.py','packing.py','fetch_data.py','LICENSE','NOTICE','output/haas-ja-q4.safetensors']]"
   ```
2. 重みファイルの SHA-256 を照合する。表示された値が `559901173f1b651fea2d6c776d3eef2b1b69a857b7a31cb7043a38c05c62443f` と一致しなければ使わない
   ```
   certutil -hashfile C:\AI\models\haas-ja\v15\output\haas-ja-q4.safetensors SHA256
   ```
3. 別の場所に置いた場合は、`voice_handsfree.py` 上部の `HAAS_DIR` の `C:\AI\models\haas-ja\v15` を、置いたフォルダに書き換える

---

## フェーズ1: ホットキー

1. `run.bat` をダブルクリック。
2. 文字を入れたいアプリの入力欄をクリックしてカーソルを置く。
3. **Ctrl+Alt+Space** →「ピッ」で録音開始。話す。
4. もう一度 **Ctrl+Alt+Space** →「ポッ」で停止 → 数秒後にカーソル位置へ文字が入る。
5. 終了は **Ctrl+Alt+Q**。

> ノートPCの F1〜F12 はメーカー独自機能（設定を開く等）に化けることがあるため、
> 既定キーは Fキーを避けて Ctrl+Alt+Space にしています。

## ハンズフリー（通常）

1. デスクトップの **「音声入力」アイコン**をダブルクリック。画面右上に小さなバーが出る。
   - **オレンジ「読み込み中」** → 起動準備（数秒）
   - **グレー「待機中」** → 準備完了
   - **赤「口述中」** → 録音中
2. 文字を入れたいアプリ（Claude等）の入力欄をクリックしておく。
3. **「ボイス」** と言う →「ピッ」で口述開始（バーが赤に）。
   声の代わりにバーの **「▶開始」** を押しても同じ（待機中だけ緑で押せる）。
4. 入れたい内容を話す。
5. **「エンター」** と言う → 文字が入って **Enter**（Claudeに送信）。または
   **「ストップ」** と言う → 文字を入れて待機に戻る（Enterなし）。または
   口述中は「▶開始」が青の **「✓出力」** に変わるので、それを押す → 「ストップ」と同じ（Enterなし）。
   エンター／ストップの声そのものは、文字にする前に音声から切り落とすので本文に混ざらない。
6. 誤って口述中になったときは、バーの **「■停止」** を押す →
   その口述は**出力せず捨てて**待機に戻る（声の「ストップ」は内容を出力する点が違う）。
7. 終了はバーの **「✕ 終了」**（バーを右クリック、または **Ctrl+Alt+Q** でも可）。
   押すとアプリは**完全に終了**します（裏に残りません）。バーは**ドラッグで移動**できる。

> **二重起動はしません。** すでに起動中にアイコンをダブルクリックすると、
> 「すでに起動しています」と出て、**動いている方のバーを画面右上に呼び戻します**。
> バーが見当たらないときは、アイコンをもう一度ダブルクリックしてください。

> マイクは起動時に**PC内蔵マイク（インテル スマート・サウンド）を自動選択**します。
> 見つからないときはWindows既定のマイクを使います（▼のパネルから切り替え可）。

> コマンド（ボイス/エンター/ストップ）は、**少し区切って単独で**言うと確実です。
> 直前で一呼吸おくことで、コマンド語が本文に混ざらず、誤反応も防げます。

> デスクトップアイコンを作り直すには `create_shortcut.ps1` を実行。
> 動作がおかしいときは、黒い窓にログが出る `run_handsfree.bat` で原因を確認できます
> （ログは `voice.log` にも記録されます）。

> **ログには話した内容（文字にした結果）も記録されます。** PCの中に残るだけで、外には送られません。
> 気になるときは `voice.log` と `voice.log.old` を削除してください（1MBを超えると自動で `voice.log.old` に移して作り直します）。

---

## 設定

**フェーズ1**（`voice_input.py` 上部）

| 設定 | 既定 | 説明 |
|---|---|---|
| `MODEL_SIZE` | `"small"` | 精度を上げたいなら `"medium"`（約1.5GB・少し遅い） |
| `HOTKEY` | `"ctrl+alt+space"` | 録音の開始/停止キー |
| `INPUT_DEVICE` | `None` | 使うマイクを固定したいとき番号を指定 |
| `FILLERS` | （リスト） | 消したい言いよどみ語。気になる語を追加できる |

**フェーズ2**（`voice_handsfree.py` 上部）

| 設定 | 既定 | 説明 |
|---|---|---|
| `WHISPER_MODEL` | turbo（large-v3-turbo） | 本文の精度。速度優先なら `"small"`（約3.4倍速・誤変換は増える） |
| `WAKE_WORD` / `CMD_SEND` / `CMD_STOP` | ボイス / エンター / ストップ | 合言葉・コマンド語 |
| `MAX_DICTATION_SEC` | `600` | 言い忘れ対策の最大録音秒数（10分） |
| `BEAM_SIZE` | `1` | 答えを何通り試すか。`5` にすると1割遅くなるだけで出力は同じだった |
| `SEG_MIN_SEC` / `SEG_MAX_SEC` | `25` / `29` | 先行文字起こしの区切り位置（下の「速度について」参照） |
| `INPUT_DEVICE` | `None` | 使うマイクを固定したいとき番号を指定 |
| `PREFERRED_MIC_WORDS` | スマート・サウンド 等 | 起動時に優先するマイクの名前（部分一致） |
| `ENGINE`（環境変数 `VOICE_ENGINE`） | `haas` | 文字起こしエンジン。Haas-ja-v1.5（StudioYebisu さんの4bit版）を使う（失敗時は自動で Whisper に戻る）。`whisper` にすると最初から Whisper を使う |
| `HAAS_DIR` / `HAAS_DEVICE` / `HAAS_THREADS` | `C:\AI\models\haas-ja\v15` / `cpu` / `4` | Haas の置き場所・計算装置・CPU数（環境変数でも指定可） |

> **Haas の入れ方**: 配布元 `huggingface.co/StudioYebisu-ship-it/Haas-ja-v1.5-Ternary-4bit` から
> `haas.py` `packing.py` `fetch_data.py` `LICENSE` `NOTICE` と `output/haas-ja-q4.safetensors`（4bit版）を、
> `HAAS_DIR` で指定したフォルダに同じ並びで置く（`packing.py` が `fetch_data.py` を読むので3つとも必要）。
> 重みファイルは、配布元のページに載っている SHA-256 と照合してから使う。
> Haas のモデルとスクリプトはこのリポジトリに含めていません。各自で配布元から取得してください。

> **Haas を使う前提**: `.venv\Scripts\python.exe -m pip install -r requirements-haas.txt`。
> **PyTorch は必ず 2.11.0 に固定する。** スマート アプリ コントロールが有効なWindowsでは、
> 2.12 以降の `torch_python.dll` がブロックされる（2.11.0 は通る。作者の環境で確認）。ブロックされる版が入ると
> Whisper 側（ctranslate2）まで起動できなくなるので、`pip install -U` 等で上げないこと。
> scipy も同じ理由でブロックされるが、アプリは16kHzで録音するので不要。
> 誤変換の追加辞書は `haas_corrections.json`（任意）。

## 速度について（2026-09-11 実測）

> この章は **Whisper を使う場合**（Haas が使えず切り替わったとき、または `VOICE_ENGINE=whisper` のとき）の話です。
> 標準の Haas は30秒のコマに縛られません。

**待ち時間は「話した長さ」ではなく「30秒のコマ何個分か」で決まります。**
Whisperは音声を30秒単位でしか処理できず、5秒の音声も残りを空白で埋めて
30秒として扱うためです。

| 話した長さ | 話し終えてからの待ち |
|---|---|
| ひと言（数秒） | 約8秒 |
| 30秒 | 約8秒 |
| 3分 | 約9秒 |
| 10分 | 約9秒 |

30秒を超える口述は、**話している最中に裏で先に文字起こしを進めます**
（25〜29秒たまったところの無音で区切る）。そのため何分話しても最後の待ちは
約8〜9秒で頭打ちです。3.2分の口述で待ち50秒→8.8秒になりました。

一方、**30秒以内の口述を8秒より速くする方法はありません**（30秒のコマ1個分が
下限）。どうしても速くしたいときは `WHISPER_MODEL` を `"small"` にすると
約2.3秒になりますが、誤変換は増えます。

**ときどき異様に遅い日があるとき**は、たいていメモリ不足です。空きRAMが
3GBを切ると同じ処理が8秒→28秒まで落ちる実測がありました。ブラウザのタブを
減らすと戻ります。

## うまくいかないとき

- **右上のバーが見当たらない**: デスクトップの「音声入力」アイコンをダブルクリック → 右上に呼び戻ります。
  それでも出ないときは `stop.bat` をダブルクリックして完全終了し、アイコンから起動し直してください。
- **「ボイス」の音が二重に鳴る**: 昔のバージョンで二重起動していた名残です。`stop.bat` で全部止めてから起動し直せば1つになります。
- **文字が入らない**: 対象アプリが管理者権限で動いていると届きません。`.bat` を右クリック →「管理者として実行」。
- **ホットキーが別動作を起こす**: そのキーがOEM機能/IMEと衝突。`HOTKEY` を別の組み合わせ（例 `"ctrl+alt+v"`）に変更。
- **精度がいまひとつ**: `MODEL_SIZE` / `WHISPER_MODEL` を `"medium"` に。
- **合言葉・コマンドが反応しにくい**: 少し区切ってはっきり言う。または別のマイクを `INPUT_DEVICE` で指定。
- **別のマイクを使いたい**: `.venv\Scripts\python.exe -c "import sounddevice as sd; print(sd.query_devices())"` で番号を確認し設定。

## 仕組み（すべて無料 / ローカル）

- 本文の文字起こし: Haas-ja-v1.5（標準・日本語専用／オフライン）。予備に faster-whisper（OpenAI Whisper のCPU高速版／オフライン）
- 合言葉・コマンド検知（フェーズ2）: Vosk（軽量・常時待機向け／オフライン）
- 録音: sounddevice / 貼り付け: pyperclip + keyboard（Ctrl+V, Enter）
- フィラー除去: 自作の単語リスト（「、区切りでフィラーだけの節」を丸ごと削除する方式）

## セットアップ（Mac版／`mac/` フォルダ）

Mac版のコードは `mac/` フォルダにあります。操作はWindows版と同じで、合言葉だけ **「デシベル」** です。
文字起こしは Haas-ja-v1.5（4bit版）が既定で、Haas が使えないときは自動で Whisper に切り替わります。

確認した環境: Mac mini（Apple Silicon）、macOS 27.2.1、Python 3.12（画面表示に Tk を使います）

1. **入手**：Windows版と同じく https://github.com/taskme-ai/voice-app から「Download ZIP」で取得して展開する。Mac版は中の `mac/` フォルダを使う
2. **Python**：Python 3.12 を入れる（python.org の macOS 用インストーラーなら Tk も一緒に入る）
3. **部品**：ターミナルで展開したフォルダに移動し、次を実行する（部品は `mac/.venv` の中だけに入る）

```
cd mac
python3.12 -m tkinter
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

`python3.12 -m tkinter` は Tk が使えるかの確認です。小さな窓が出たら閉じてかまいません。

4. **モデル**：下の表の3つを用意する（Vosk・Haas は手動、Whisper は起動前に一度取得）。以下のコマンドは `mac/` の中で実行する

```
# Vosk：https://alphacephei.com/vosk/models/vosk-model-small-ja-0.22.zip を mac/models/ に解凍する
# Haas：配布元から取得
.venv/bin/python -c "import os; from huggingface_hub import hf_hub_download as d; [d('StudioYebisu-ship-it/Haas-ja-v1.5-Ternary-4bit', f, local_dir=os.path.expanduser('~/AI/models/haas-ja-v1.5-q4')) for f in ['haas.py','packing.py','fetch_data.py','LICENSE','NOTICE','output/haas-ja-q4.safetensors']]"
shasum -a 256 ~/AI/models/haas-ja-v1.5-q4/output/haas-ja-q4.safetensors
# → 559901173f1b651fea2d6c776d3eef2b1b69a857b7a31cb7043a38c05c62443f と一致すること
# Whisper：予備として一度取得しておく
.venv/bin/python -c "from faster_whisper import WhisperModel; WhisperModel('deepdml/faster-whisper-large-v3-turbo-ct2')"
```

**モデルの置き場所**

| モデル | 置き場所 | メモ |
|---|---|---|
| Vosk 日本語モデル（small-ja-0.22） | `mac/models/vosk-model-small-ja-0.22/` | Windows版と同じモデル |
| Haas-ja-v1.5（4bit版） | `~/AI/models/haas-ja-v1.5-q4/`（環境変数 `HAAS_DIR` で変更可） | 配布元 `huggingface.co/StudioYebisu-ship-it/Haas-ja-v1.5-Ternary-4bit` から `haas.py` `packing.py` `fetch_data.py` `LICENSE` `NOTICE` と `output/haas-ja-q4.safetensors` を同じ並びで置く。読み込み前に SHA-256 を照合し、一致しなければ Whisper に切り替わる |
| Whisper large-v3-turbo（faster-whisper用の変換版） | Hugging Face の通常のキャッシュ | Haas が失敗したときの予備。下の起動コマンドはオフライン指定なので、事前に一度取得しておく |

**起動**（5. `mac/` の中で実行。バーが「待機中」になれば完了）

```
HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 .venv/bin/python voice_app.py
```

**主な環境変数**

| 変数 | 既定 | 説明 |
|---|---|---|
| `VOICE_ENGINE` | `haas` | `whisper` にすると最初から Whisper を使う |
| `HAAS_DIR` | `~/AI/models/haas-ja-v1.5-q4` | Haas の置き場所 |
| `HAAS_THREADS` | 高性能コアの数 | Haas が使う CPU スレッド数 |
| `DEVICE` | `cpu` | `mps` で Apple Silicon の GPU を試す（失敗時や出力が食い違うときは CPU に戻る） |
| `HAAS_CORRECTIONS` | なし | 誤変換を直す追加辞書（JSON）のパス |

**許可の設定**（「システム設定」→「プライバシーとセキュリティ」）

| 症状 | 確認する項目 |
|---|---|
| 音が入らない | マイク |
| 文字が入らない | アクセシビリティ |
| 終了のショートカットが効かない | 入力監視 |

動作ログは `mac/voice.log` に出ます（git の管理外）。Windows版と同じく、話した内容も記録されます（PCの中だけ）。

## クレジットとライセンス

このリポジトリのコードは MIT ライセンスです（`LICENSE` を参照）。
使っている部品は、それぞれの配布元のライセンスに従います。モデル類はこのリポジトリに含めていません。

| 部品 | 役割 | 配布元 | ライセンス |
|---|---|---|---|
| Haas-ja-v1.5 Ternary & 4bit（StudioYebisu さんの4bit版を使用） | 文字起こし（日本語専用） | [StudioYebisu-ship-it/Haas-ja-v1.5-Ternary-4bit](https://huggingface.co/StudioYebisu-ship-it/Haas-ja-v1.5-Ternary-4bit) | Apache-2.0 |
| Haas-ja-v1.5（元モデル） | 同上 | [third-intelligence/Haas-ja-v1.5](https://huggingface.co/third-intelligence/Haas-ja-v1.5) | Apache-2.0 |
| Vosk と日本語モデル（small-ja-0.22） | 合言葉・コマンドの聞き取り | [alphacephei.com/vosk](https://alphacephei.com/vosk/models) | Apache-2.0 |
| faster-whisper | 文字起こし（Whisper を動かす部品） | [SYSTRAN/faster-whisper](https://github.com/SYSTRAN/faster-whisper) | MIT |
| Whisper large-v3-turbo（faster-whisper用の変換版） | 文字起こし | [deepdml/faster-whisper-large-v3-turbo-ct2](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2) | MIT |

Haas を軽くして公開してくださった StudioYebisu さん、元のモデルを公開してくださった Third Intelligence さんに感謝します。
このアプリは非公式のもので、上記の配布元とは関係ありません。

非エンジニアがAIと一緒に作ったツールです。動作保証・サポートはしません（MITライセンスの「無保証」と同じ扱いです）。
