#!/bin/zsh
# デスクトップから起動するための「音声入力.app」を作る（初回のみ）。
# このスクリプトがあるフォルダ（mac/）を覚えさせるので、作った後にフォルダを移動したら作り直す。
set -eu
base="$(cd "$(dirname "$0")" && pwd)"
dest="$HOME/Applications/音声入力.app"
link="$HOME/Desktop/音声入力.app"
cd "$base"
for f in launcher.swift assets/AppIcon.icns voice_app.py .venv/bin/python; do
  if [[ ! -f "$f" ]]; then
    echo "見つかりません　$base/$f"
    exit 1
  fi
done
for f in "$dest" "$link"; do
  if [[ -e "$f" || -L "$f" ]]; then
    echo "同名の項目があります。上書きせず終了します　$f"
    exit 1
  fi
done
mkdir -p "$HOME/Applications"
stage=$(mktemp -d "$HOME/Applications/.voice-build.XXXXXXXX")
bundle="$stage/音声入力.app"
contents="$bundle/Contents"
mkdir -p "$contents/MacOS" "$contents/Resources"
xcrun swiftc -swift-version 5 -O launcher.swift -o "$contents/MacOS/VoiceLauncher"
cat assets/AppIcon.icns > "$contents/Resources/AppIcon.icns"
.venv/bin/python - "$contents/Info.plist" "$base" <<'PY'
import plistlib, sys
with open(sys.argv[1], "xb") as f:
    plistlib.dump({
        "CFBundleDisplayName": "音声入力",
        "CFBundleExecutable": "VoiceLauncher",
        "CFBundleIconFile": "AppIcon",
        "CFBundleIdentifier": "local.voiceapp.swiftlauncher",
        "CFBundleName": "音声入力",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "1.0",
        "CFBundleVersion": "1",
        "LSUIElement": True,
        "NSMicrophoneUsageDescription": "合言葉と口述をMac内で音声認識し、入力欄に文字を貼り付けます。",
        "VoiceAppDir": sys.argv[2],
    }, f)
PY
plutil -lint "$contents/Info.plist"
codesign --force --sign - "$bundle"
codesign --verify --strict --verbose "$bundle"
mv -n "$bundle" "$dest"
rmdir "$stage"
ln -s "$dest" "$link"
echo "完成　$link（覚えたフォルダ　$base）"
