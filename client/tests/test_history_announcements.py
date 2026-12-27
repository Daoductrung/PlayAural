"""Exercise history announcements without importing wx or loading screen readers."""

import ast
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, call

CLIENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLIENT))
try:
    from buffer_system import BufferSystem
finally:
    sys.path.pop(0)


def history_methods():
    # As in test_buffer_system, use the source file so no desktop dependencies are needed.
    path = CLIENT / "ui" / "main_window.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    window = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "MainWindow")
    names = {
        "on_server_speak", "on_receive_chat", "add_history", "_is_message_muted_for_history",
        "_announce_history", "_announce_current_message", "_announce_buffer_info",
        "on_newest_message", "on_older_message", "on_next_buffer", "on_buffer_mute_toggle",
        "_get_localized_buffer_name",
    }
    methods = [n for n in window.body if isinstance(n, ast.FunctionDef) and n.name in names]
    strings = SimpleNamespace(get=lambda key, **args: key + args.get("message", ""))
    env = {"Localization": strings}
    exec(compile(ast.Module(methods, []), str(path), "exec"), env)
    return type("HistoryWindow", (), {n.name: env[n.name] for n in methods})


HistoryWindow = history_methods()


class HistoryAnnouncements(TestCase):
    def setUp(self):
        w = self.window = HistoryWindow()
        w.buffer_system = BufferSystem()
        w.buffer_system.create_default_buffers()
        w.history_text = Mock()
        w.history_text.GetValue.return_value = ""
        w.sound_manager = Mock()
        w._scroll_history_to_latest = Mock()
        w._refresh_history_text_from_current_buffer = Mock()
        w._save_muted_buffers = Mock()
        w._play_buffer_category_navigation_sound = Mock()
        w._play_buffer_item_navigation_sound = Mock()
        self.output = Mock(spec=["speak", "braille"])
        self.choose = Mock(return_value=self.output)
        w.speaker = SimpleNamespace(get_first_available_output=self.choose)

    def assert_pair(self, text, interrupt=False):
        self.assertEqual(self.output.method_calls, [
            call.speak(text, interrupt=interrupt), call.braille(text),
        ])
        self.output.reset_mock()

    def test_live_message_and_explicit_review(self):
        for text in ("First", "Second"):
            self.window.on_server_speak({"text": text})
            self.assert_pair(text)
        self.window.on_older_message(None)
        self.assert_pair("First", interrupt=True)
        self.window.on_server_speak({"text": "Third"})
        self.assert_pair("Third")
        self.assertEqual(self.window.buffer_system.get_current_item()["text"], "First")

    def test_transient_announcement_is_not_stored(self):
        self.window.on_server_speak({"text": "Choose", "history": False})
        self.assert_pair("Choose")
        self.assertIsNone(self.window.buffer_system.get_current_item())
        self.window.history_text.AppendText.assert_not_called()

    def test_silent_packets_and_mutes_do_not_select_a_reader(self):
        w = self.window
        w.on_server_speak({"text": "A", "muted": True})
        w.on_receive_chat({"convo": "private", "message": "B", "silent": True})
        w.buffer_system.toggle_mute("private")
        w.on_receive_chat({"convo": "private", "message": "C"})
        w.buffer_system.toggle_mute("all")
        w.on_server_speak({"text": "D", "buffer": "game"})
        self.choose.assert_not_called()
        self.assertEqual(len(w.buffer_system.buffers["private"]), 2)
        self.assertEqual(len(w.buffer_system.buffers["all"]), 3)

    def test_buffer_status_and_muted_review(self):
        w = self.window
        w.on_next_buffer(None)
        self.assert_pair("main-buffer-info", True)
        w.on_older_message(None)
        self.assert_pair("main-buffer-empty", True)
        w.on_buffer_mute_toggle(None)
        self.assert_pair("main-buffer-status", True)
        w.buffer_system.add_item("chat", "Hidden")
        w.on_newest_message(None)
        self.assert_pair("history-buffer-muted-empty", True)
        w.buffer_system.toggle_mute("all")
        w.on_buffer_mute_toggle(None)
        self.assert_pair("history-buffer-muted-by-all", True)

    def test_reader_can_change_between_announcements(self):
        other = Mock(spec=["speak", "braille"])
        self.choose.side_effect = [self.output, other]
        self.window.on_receive_chat({"message": "Hello", "convo": "private"})
        self.choose.assert_called_once_with()
        self.assert_pair("chat-privateHello")
        self.window.on_newest_message(None)
        self.assertEqual(other.method_calls, [
            call.speak("chat-privateHello", interrupt=True), call.braille("chat-privateHello"),
        ])
        self.assertEqual(self.choose.call_count, 2)

    def test_lookup_exception_recovers_before_dispatch(self):
        self.choose.side_effect = [OSError(), self.output]
        self.window.on_server_speak({"text": "Once"})
        self.assertEqual(self.choose.call_count, 2)
        self.assert_pair("Once")

    def test_repeated_lookup_failure_keeps_history_until_review(self):
        self.choose.side_effect = [OSError(), OSError(), self.output]
        self.window.on_server_speak({"text": "Saved"})
        self.assertEqual(self.choose.call_count, 2)
        self.assertEqual(self.output.method_calls, [])
        self.window.on_newest_message(None)
        self.assert_pair("Saved", True)

    def test_no_active_reader_is_a_normal_result(self):
        self.choose.side_effect = [None, self.output]
        self.window.on_server_speak({"text": "Saved"})
        self.choose.assert_called_once_with()
        self.assertEqual(self.output.method_calls, [])
        self.window.on_newest_message(None)
        self.assert_pair("Saved", True)

    def test_speech_failure_does_not_redirect_braille(self):
        self.output.speak.side_effect = OSError()
        self.window.on_server_speak({"text": "Once"})
        self.choose.assert_called_once_with()
        self.assert_pair("Once")

    def test_braille_failure_does_not_repeat_speech(self):
        self.output.braille.side_effect = OSError()
        self.window.buffer_system.add_item("game", "Saved")
        self.window.on_newest_message(None)
        self.choose.assert_called_once_with()
        self.assert_pair("Saved", True)

    def test_mute_during_speech_keeps_status_on_braille(self):
        def during_speech(text, interrupt):
            if not interrupt:
                self.window.on_buffer_mute_toggle(None)

        self.output.speak.side_effect = during_speech
        self.window.on_receive_chat({"convo": "private", "message": "First"})
        self.assertTrue(self.window.buffer_system.is_muted("all"))
        self.assertEqual(self.output.method_calls, [
            call.speak("chat-privateFirst", interrupt=False),
            call.speak("main-buffer-status", interrupt=True),
            call.braille("main-buffer-status"),
        ])

    def test_mute_during_lookup_cancels_undispatched_text_and_retry(self):
        for fail in (False, True):
            with self.subTest(fail=fail):
                def choose(fail=fail):
                    self.choose.side_effect = None
                    self.window.on_buffer_mute_toggle(None)
                    if fail:
                        raise OSError()
                    return self.output

                self.window.buffer_system.set_muted_buffers([])
                self.choose.reset_mock()
                self.choose.side_effect = choose
                self.window.on_server_speak({"text": "First"})
                self.assert_pair("main-buffer-status", interrupt=True)
                self.assertEqual(self.choose.call_count, 2)

    def test_nested_messages_keep_arrival_order(self):
        def incoming(*args, **kwargs):
            self.choose.side_effect = None
            self.output.speak.side_effect = None
            self.window.on_server_speak({"text": "Second"})
            return self.output

        for trigger in (self.choose, self.output.speak):
            with self.subTest(trigger=trigger):
                trigger.side_effect = incoming
                self.window.on_server_speak({"text": "First"})
                self.assertEqual(self.output.method_calls, [
                    call.speak("First", interrupt=False), call.braille("First"),
                    call.speak("Second", interrupt=False), call.braille("Second"),
                ])
                self.output.reset_mock()

    def test_interrupt_discards_queued_text(self):
        def during_speech(text, interrupt):
            if not interrupt:
                self.window.on_server_speak({"text": "Pending"})
                self.window.on_buffer_mute_toggle(None)

        self.output.speak.side_effect = during_speech
        self.window.on_server_speak({"text": "First"})
        self.assertEqual(self.output.method_calls, [
            call.speak("First", interrupt=False),
            call.speak("main-buffer-status", interrupt=True),
            call.braille("main-buffer-status"),
        ])
        self.assertFalse(hasattr(self.window, "_history_pending"))

    def test_callback_loop_is_bounded_and_does_not_replay_later(self):
        def callback(text, interrupt):
            if self.output.speak.call_count < 40:
                self.window.on_server_speak({"text": "Loop", "history": False})

        self.output.speak.side_effect = callback
        self.window.on_server_speak({"text": "First"})
        self.assertEqual(self.output.speak.call_count, 32)
        self.assertFalse(hasattr(self.window, "_history_pending"))
        self.output.reset_mock()
        self.output.speak.side_effect = None
        self.window.on_server_speak({"text": "Next"})
        self.assert_pair("Next")

    def test_aborted_dispatch_clears_pending_text(self):
        def callback(text, interrupt):
            self.window.on_server_speak({"text": "Pending", "history": False})
            raise KeyboardInterrupt()

        self.output.speak.side_effect = callback
        with self.assertRaises(KeyboardInterrupt):
            self.window.on_server_speak({"text": "First"})
        self.assertFalse(hasattr(self.window, "_history_pending"))
        self.output.reset_mock()
        self.output.speak.side_effect = None
        self.window.on_server_speak({"text": "Next"})
        self.assert_pair("Next")

    def test_mute_during_last_message_still_announces_status(self):
        def callback(text, interrupt):
            if self.output.speak.call_count < 32:
                self.window.on_server_speak({"text": "Loop", "history": False})
            elif not interrupt:
                self.window.on_buffer_mute_toggle(None)

        self.output.speak.side_effect = callback
        self.window.on_server_speak({"text": "First"})
        self.assertTrue(self.window.buffer_system.is_muted("all"))
        self.assertEqual(self.output.method_calls[-2:], [
            call.speak("main-buffer-status", interrupt=True),
            call.braille("main-buffer-status"),
        ])

    def test_reentrant_interrupt_does_not_extend_its_own_allowance(self):
        def callback(text, interrupt):
            if self.output.speak.call_count < 40:
                self.window.on_buffer_mute_toggle(None)

        self.output.speak.side_effect = callback
        self.window.on_server_speak({"text": "First"})
        self.assertEqual(self.output.speak.call_count, 33)
        self.assertFalse(hasattr(self.window, "_history_pending"))
