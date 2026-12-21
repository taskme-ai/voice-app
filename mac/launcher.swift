import AppKit
import AVFoundation
import ApplicationServices

let app = NSApplication.shared
app.setActivationPolicy(.accessory)

func fail(_ title: String, _ detail: String) -> Never {
    let alert = NSAlert()
    alert.messageText = title
    alert.informativeText = detail
    alert.runModal()
    exit(1)
}

// build_mac_app.sh が作成時に書き込んだ mac/ フォルダの場所
guard let dir = Bundle.main.object(forInfoDictionaryKey: "VoiceAppDir") as? String else {
    fail("音声入力を起動できません", "アプリの設定にフォルダの場所がありません。build_mac_app.sh で作り直してください。")
}
let base = URL(fileURLWithPath: dir, isDirectory: true)
let python = base.appendingPathComponent(".venv/bin/python")

func launchEngine() {
    guard FileManager.default.fileExists(atPath: python.path) else {
        fail("音声入力を起動できません", "\(base.path) に .venv が見つかりません。フォルダを移動した場合は、古い「音声入力」をゴミ箱に入れてから build_mac_app.sh で作り直してください。")
    }
    let child = Process()
    child.executableURL = python
    child.arguments = [base.appendingPathComponent("voice_app.py").path]
    child.currentDirectoryURL = base
    var env = ProcessInfo.processInfo.environment
    env["HF_HUB_OFFLINE"] = "1"
    env["HF_HUB_DISABLE_TELEMETRY"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    child.environment = env
    child.terminationHandler = { _ in DispatchQueue.main.async { app.terminate(nil) } }
    do { try child.run() } catch {
        fail("音声入力を起動できません", error.localizedDescription)
    }
}
func permissionsAndLaunch() {
    let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
    _ = AXIsProcessTrustedWithOptions(options)
    launchEngine()
}
switch AVCaptureDevice.authorizationStatus(for: .audio) {
case .notDetermined:
    AVCaptureDevice.requestAccess(for: .audio) { allowed in
        DispatchQueue.main.async {
            if allowed { permissionsAndLaunch() } else { app.terminate(nil) }
        }
    }
case .authorized:
    DispatchQueue.main.async { permissionsAndLaunch() }
default:
    fail("マイクの許可が必要です", "システム設定 → プライバシーとセキュリティ → マイクで「音声入力」を許可し、もう一度起動してください。")
}
app.run()
