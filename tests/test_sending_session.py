import contextlib
import io
import smtplib
import sys
import threading
import time
import types
import unittest
from unittest import mock

import pandas as pd

# main.py starts the real app on import, and the others are app-only packages.
STUBS = {"main": types.SimpleNamespace(GUI=mock.MagicMock()), "pyautogui": mock.MagicMock(),
         "spintax": mock.MagicMock()}
with mock.patch.dict(sys.modules, STUBS):
    import async_reply
    import smtp
    import var


def account(email):
    return {"EMAIL": email, "EMAIL_PASS": "x", "PROXY:PORT": "", "PROXY_USER": "",
            "PROXY_PASS": "", "FIRSTFROMNAME": "A", "LASTFROMNAME": "B"}


class SendingTest(unittest.TestCase):

    def setUp(self):
        self.gui = mock.MagicMock()
        self.gui.label_status.text.return_value = "AI not working - sending canned messages"
        self.smtp = smtp
        self.group = pd.DataFrame([account("a@gmail.com"), account("b@gmail.com")])
        self.server = mock.MagicMock()
        for target, name, value in (
            (var, "cancel", False), (var, "email_mode", "canned"), (var, "group", self.group),
            (var, "thread_open", 0), (smtp, "GUI", self.gui),
            (var, "compose_email_subject", "s"), (var, "compose_email_body", "b"),
            (self.smtp.SMTP_, "login", lambda _self: self.server),
            (self.smtp.server_client, "warming_client", None),
            (self.smtp.server_client, "target_provider", None),
        ):
            patcher = mock.patch.object(target, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.smtp.session_track = {
            email: {"avoid": [], "send_info": [], "reply_info": []} for email in self.group["EMAIL"]}
        self.smtp.total_email_sent_count = 0

    def reply_thread(self, delay):
        user = account("a@gmail.com")
        return self.smtp.Reply_SMTP(
            threadID=0, name="r", proxy_host="", proxy_port=0, proxy_user="", proxy_pass="",
            user=user["EMAIL"], password="x", FIRSTFROMNAME="A", LASTFROMNAME="B",
            targets=[{"reciever": "b@gmail.com", "subject": "s", "msg_id": "<1>", "body": ""}],
            delay_start=delay, delay_end=delay, total_email_to_be_sent=1)

    def run_phase(self, timeout=6):
        phase = {"delay_start": 0, "delay_end": 0}
        thread = threading.Thread(
            target=self.smtp.sending, args=(phase, self.group, 2, 1, 1), daemon=True)
        thread.start()
        thread.join(timeout)
        return not thread.is_alive()

    def test_reply_from_an_earlier_phase_does_not_hang_the_next_phase(self):
        reply = self.reply_thread(1)
        reply.start()
        time.sleep(0.2)
        var.thread_open = 0  # what main() did at the start of every phase
        reply.join()
        self.assertTrue(self.run_phase(), "phase never finished")

    def test_replies_do_not_change_the_phase_count(self):
        reply = self.reply_thread(0)
        reply.start()
        reply.join()
        self.assertTrue(self.server.sendmail.called)
        self.assertEqual(self.smtp.total_email_sent_count, 0)

    def test_progress_keeps_moving_after_the_ai_warning(self):
        with mock.patch.object(self.smtp, "progress_print") as progress:
            self.assertTrue(self.run_phase())
        self.assertEqual([call.args for call in progress.call_args_list][-1], (1, 100.0, "Sending"))

    def test_crash_in_the_session_still_re_enables_start(self):
        with mock.patch.object(var, "load_db", side_effect=RuntimeError("bad sheet")):
            try:
                self.smtp.main()
            except RuntimeError:
                pass
        self.assertTrue(self.gui.signal.session_ended.emit.called)

    def test_resumed_run_does_not_skip_phases_in_the_next_cycle(self):
        cycles = []

        def fake_sending(*args):
            cycles.append(args[-1])
            if len(cycles) == 3:
                var.cancel = True

        settings = {k: {"number_of_emails": "1-1", "wait_period": 0} for k in ("1", "2")}
        self.gui.model.status = [(False, "Phase")] * 7
        with mock.patch.multiple(self.smtp, sending=fake_sending, wait_=mock.DEFAULT,
                                 cache_dump=mock.DEFAULT), \
                mock.patch.object(self.smtp.time, "sleep"), \
                mock.patch.object(self.smtp, "async_reply"), \
                mock.patch.object(self.smtp.server_client, "initialize_warming_client", return_value=True), \
                mock.patch.multiple(var, create=True, load_db=mock.DEFAULT, settings=settings,
                                    has_cache=True, cache_choice_made=True, resume_cached_run=True,
                                    phase_completed="1", next_phase_in=None, session_track={}):
            self.smtp.main()
        self.assertEqual(cycles, [2, 1, 2])

    def account_thread(self, targets=3):
        user = account("a@gmail.com")
        return self.smtp.SMTP_Centralized(
            threadID=0, name="a", proxy_host="", proxy_port=0, proxy_user="", proxy_pass="",
            user=user["EMAIL"], password="x", FIRSTFROMNAME="A", LASTFROMNAME="B",
            targets=[{"EMAIL": "t%d@gmail.com" % i} for i in range(targets)],
            delay_start=0, delay_end=0, total_email_to_be_sent=targets)

    def test_one_failed_email_does_not_stop_the_accounts_other_emails(self):
        self.server.sendmail.side_effect = [None, smtplib.SMTPServerDisconnected("gone"), None]
        self.account_thread().run()
        self.assertEqual(self.server.sendmail.call_count, 3)
        self.assertEqual(self.smtp.total_email_sent_count, 2)

    def test_error_while_closing_does_not_undo_a_sent_email(self):
        self.server.quit.side_effect = smtplib.SMTPServerDisconnected("gone")
        self.account_thread().run()
        self.assertEqual(self.smtp.total_email_sent_count, 3)
        self.assertFalse(self.gui.signal.s.emit.called)

    def test_rejected_password_stops_the_account(self):
        login = mock.Mock(side_effect=smtplib.SMTPAuthenticationError(535, b"bad"))
        with mock.patch.object(self.smtp.SMTP_, "login", login):
            self.account_thread().run()
        self.assertEqual(login.call_count, 1)

    def test_warming_server_down_at_start_stops_the_session(self):
        with mock.patch.object(self.smtp.server_client, "initialize_warming_client", return_value=False), \
                mock.patch.object(var, "load_db"), \
                mock.patch.object(self.smtp, "async_reply") as replies, \
                mock.patch.object(self.smtp, "sending") as sending:
            self.smtp.main()
        self.assertFalse(sending.called)
        self.assertFalse(replies.start_async_replies.called)
        self.assertIn("warming server", self.gui.signal.status.emit.call_args.args[0])
        self.assertTrue(self.gui.signal.session_ended.emit.called)

    def test_phase_without_any_target_is_not_finished(self):
        with mock.patch.object(self.smtp.server_client, "is_centralized_mode", return_value=True), \
                mock.patch.object(self.smtp.server_client, "get_centralized_targets", return_value=[]):
            with self.assertRaisesRegex(self.smtp.SessionError, "warming server"):
                self.smtp.sending({"delay_start": 0, "delay_end": 0}, self.group, 2, 1, 1)

    def test_failed_registration_leaves_no_half_connected_client(self):
        client = mock.Mock()
        client.register_accounts.return_value = {"error": "down"}
        with mock.patch.object(self.smtp.server_client, "WarmingServerClient", return_value=client):
            self.assertFalse(self.smtp.server_client.initialize_warming_client())
        self.assertFalse(self.smtp.server_client.is_centralized_mode())

    def test_loading_accounts_does_not_print_passwords(self):
        row = dict(account("a@gmail.com"), EMAIL_PASS="mail-secret", PROXY_PASS="proxy-secret")
        output = io.StringIO()
        with mock.patch.object(var.pd, "read_excel", return_value=pd.DataFrame([row])), \
                contextlib.redirect_stdout(output), pd.option_context("display.width", 1000, "display.max_columns", 50):
            var.load_db("dialog")
        self.assertIn("DB loaded", output.getvalue())
        self.assertNotIn("secret", output.getvalue())


class AsyncReplyRestartTest(unittest.TestCase):

    def test_threads_of_a_stopped_run_do_not_resume_in_the_next_run(self):
        manager = async_reply.AsyncReplyManager()
        with mock.patch.object(var, "cancel", False):
            manager.start_monitoring(pd.DataFrame(columns=["EMAIL"]))
            old = [manager.monitor_thread, manager.reply_processor]
            time.sleep(0.1)
            manager.stop_monitoring()
            manager.start_monitoring(pd.DataFrame(columns=["EMAIL"]))
            for thread in old:
                thread.join(1)
            alive = [thread.name for thread in old if thread.is_alive()]
            manager.stop_monitoring()
        self.assertEqual(alive, [])


if __name__ == "__main__":
    unittest.main()
