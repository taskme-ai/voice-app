import os
import unittest
from unittest.mock import patch, Mock
import numpy as np
import voice_handsfree as app


class Engines(unittest.TestCase):
    def setUp(self):
        self.h = app.HandsFree.__new__(app.HandsFree)
        self.audio = np.array([-32768, 0, 16384], dtype=np.int16)
        for name in ("WhisperModel", "platform_mac.message_box"):
            mock = patch("voice_handsfree." + name)
            self.addCleanup(mock.stop)
            setattr(self, name.split(".")[-1], mock.start())
        self.WhisperModel.return_value.transcribe.return_value = ([Mock(text=" 会議 ")], None)

    @patch.dict(os.environ, {}, clear=True)
    @patch.object(app, "HaasEngine")
    def test_default(self, engine):
        self.h._load_engine()
        engine.assert_called_once()
        self.assertIs(self.h.haas, engine.return_value)
        self.WhisperModel.assert_not_called()

    @patch.dict(os.environ, VOICE_ENGINE="whisper")
    @patch.object(app, "HaasEngine")
    def test_explicit_whisper(self, engine):
        self.h._load_engine()
        engine.assert_not_called()
        self.assertEqual(self.h._transcribe(self.audio), "会議")

    @patch.dict(os.environ, VOICE_ENGINE="haas", HAAS_DIR="/missing-haas")
    def test_missing_weights(self):
        self.h._load_engine()
        self.message_box.assert_called_once()
        self.assertTrue(self.WhisperModel.call_args.kwargs["local_files_only"])
        self.assertEqual(self.h._transcribe(self.audio), "会議")

    @patch.dict(os.environ, VOICE_ENGINE="haas")
    @patch.object(app, "HaasEngine")
    def test_retry(self, engine):
        self.h._load_engine()
        self.WhisperModel.assert_not_called()
        engine.return_value.transcribe.side_effect = ["会議資料", RuntimeError()]
        self.assertEqual(self.h._transcribe(self.audio), "会議資料")
        self.assertEqual(self.h._transcribe(self.audio), "会議")
        np.testing.assert_array_equal(self.h.whisper.transcribe.call_args.args[0], [-1, 0, .5])
        self.message_box.assert_called_once()
        self.assertIsNone(self.h.haas)


class Output(unittest.TestCase):
    def setUp(self):
        with patch.object(app.HandsFree, "_load_engine"), patch.object(app, "Model"), patch.object(app, "KaldiRecognizer"):
            self.h = app.HandsFree()
        self.h.haas = None
        self.h._beep = Mock()
        self.h._handle(app.WAKE_WORD)

    @patch.object(app.platform_mac, "press_enter")
    @patch.object(app, "insert_text")
    def test_output_once(self, insert, enter):
        self.h.parts = [(self.h.gen, "会議資料")]
        self.h.output_dictation()
        self.h.output_dictation()
        self.h._worker_step()
        insert.assert_called_once_with("会議資料")
        enter.assert_not_called()
        self.assertTrue(self.h.q.empty())
        self.assertEqual(self.h.state, app.STANDBY)

    @patch.object(app, "insert_text")
    def test_cancel(self, insert):
        self.h.parts = [(self.h.gen, "会議資料")]
        self.h.cancel_dictation()
        self.h._worker_step()
        insert.assert_not_called()
        self.assertEqual(self.h.state, app.STANDBY)

    @patch.object(app.platform_mac, "press_enter")
    @patch.object(app, "insert_text")
    def test_send(self, insert, enter):
        for suffix in ["エンター。", "「エンター」", "えんたー！", "エン ター", "ｴﾝﾀｰ", "Ｅｎｔｅｒ", "エンター、エンター", "エンターキー", "ペンター。"]:
            with self.subTest(suffix=suffix):
                self.h._handle(app.WAKE_WORD)
                self.h.parts = [(self.h.gen, "エンターを押して" + suffix)]
                self.h._handle(app.CMD_SEND)
                insert.assert_called_once_with("エンターを押して")
                enter.assert_called_once()
                insert.reset_mock()
                enter.reset_mock()
