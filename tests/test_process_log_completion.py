import unittest
from unittest.mock import MagicMock, patch

from pages.process_log import ProcessLogWindow, _ProcessSignals


class ProcessLogCompletionTests(unittest.TestCase):
    def test_waiter_emits_integer_after_readers_finish(self):
        owner = MagicMock()
        owner.process.wait.return_value = 0xFFFFFFFF
        owner._normalize_exit_code = ProcessLogWindow._normalize_exit_code
        owner._signals = _ProcessSignals()
        owner._killed_by_user = True
        received = []

        def finished(code, killed_by_user):
            owner._stdout_reader.join.assert_called_once_with()
            owner._stderr_reader.join.assert_called_once_with()
            received.append((code, killed_by_user))

        owner._signals.finished.connect(finished)
        ProcessLogWindow._wait_for_process(owner)
        self.assertEqual(received, [(-1, True)])

    def test_user_kill_suppresses_crash_dialog(self):
        owner = MagicMock()
        with patch("pages.process_log.messagebox.error_with_plain_text") as dialog:
            ProcessLogWindow._process_finished(owner, -1, True)
        dialog.assert_not_called()
        owner.finished_callback.assert_called_once_with(owner.profile_id, -1)

    def test_kill_sets_flag(self):
        owner = MagicMock()
        owner.process.poll.return_value = None
        ProcessLogWindow.kill_process(owner)
        self.assertIs(owner._killed_by_user, True)
        owner.process.kill.assert_called_once_with()

    def test_failed_kill_clears_flag(self):
        owner = MagicMock()
        owner.process.poll.return_value = None
        owner.process.kill.side_effect = OSError("kill failed")
        ProcessLogWindow.kill_process(owner)
        self.assertIs(owner._killed_by_user, False)

    def test_completion_callback_keeps_profile_and_exit_code(self):
        owner = MagicMock()
        owner.profile_id = "profile-id"
        ProcessLogWindow._process_finished(owner, 0)
        owner.finished_callback.assert_called_once_with("profile-id", 0)

    def test_other_paths_do_not_report_completion(self):
        owner = MagicMock()
        owner.process.poll.return_value = 0
        ProcessLogWindow.kill_process(owner)
        ProcessLogWindow._read_failed(owner, "read error")
        owner._process_finished.assert_not_called()
