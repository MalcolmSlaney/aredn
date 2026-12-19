"""Tests for AREDN status checking and warning email delivery."""

import contextlib
from datetime import datetime, timezone
import io
import smtplib
from unittest import mock

from absl.testing import absltest
from absl.testing import flagsaver
from absl.testing import parameterized

import aredn_node


class CheckModeTest(parameterized.TestCase):
    """Verify age calculations, check decisions, and error handling."""

    @parameterized.parameters(
        (False, 6.0, 5.0, False),
        (True, 4.9, 5.0, False),
        (True, 5.0, 5.0, False),
        (True, 5.01, 5.0, True),
        (True, 6.0, 8.0, False),
        (True, 6.0, 2.0, True),
        (True, -1.0, 5.0, False),
    )
    def test_check_threshold(self, check, hours, threshold, should_send):
        csv_contents = (
            "node,last_seen,lan_ip\n"
            "KN6WWD-YaleStreet,2026-12-19 12:00:00,10.0.0.1\n"
        )
        with flagsaver.flagsaver(check=check, max_age_hours=threshold, csv=None):
            with mock.patch.object(
                aredn_node, "download_csv", return_value=csv_contents
            ), mock.patch.object(
                aredn_node, "hours_since_last_seen", return_value=hours
            ), mock.patch.object(aredn_node, "send_warning") as send:
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(aredn_node.main(["aredn_node.py"]), 0)
                self.assertEqual(send.call_count, int(should_send))
                if should_send:
                    send.assert_called_once_with(
                        "KN6WWD-YaleStreet", hours, send.call_args.args[2]
                    )
                    self.assertIn("lan_ip:    10.0.0.1", send.call_args.args[2])
                    self.assertIn("Warning email sent", output.getvalue())

    def test_utc_age(self):
        with mock.patch.object(aredn_node, "datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(
                2026, 12, 19, 20, 30, tzinfo=timezone.utc
            )
            self.assertEqual(
                aredn_node.hours_since_last_seen(
                    {"last_seen": "2026-12-18 18:00:00"}
                ),
                26.5,
            )
            clock.now.assert_called_once_with(timezone.utc)

    @parameterized.parameters("invalid", "")
    def test_invalid_timestamp_fails_check(self, timestamp):
        csv_contents = f"node,last_seen\nKN6WWD-YaleStreet,{timestamp}\n"
        with flagsaver.flagsaver(check=True, csv=None):
            with mock.patch.object(
                aredn_node, "download_csv", return_value=csv_contents
            ), mock.patch.object(aredn_node, "send_warning") as send:
                with contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(io.StringIO()) as errors:
                    self.assertEqual(aredn_node.main(["aredn_node.py"]), 1)
                self.assertIn("invalid or missing last_seen", errors.getvalue())
                send.assert_not_called()

    def test_delivery_failure_returns_error(self):
        with flagsaver.flagsaver(check=True, csv=None):
            with mock.patch.object(
                aredn_node, "download_csv", return_value="node\nKN6WWD-YaleStreet\n"
            ), mock.patch.object(
                aredn_node, "hours_since_last_seen", return_value=6.0
            ), mock.patch.object(
                aredn_node, "send_warning", side_effect=smtplib.SMTPException("failed")
            ):
                with contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(io.StringIO()) as errors:
                    self.assertEqual(aredn_node.main(["aredn_node.py"]), 1)
                self.assertIn("Could not send warning email", errors.getvalue())


class WarningEmailTest(parameterized.TestCase):
    """Verify email contents and secure SMTP delivery without sending mail."""

    @parameterized.parameters(False, True)
    def test_email_delivery(self, refused):
        with flagsaver.flagsaver(max_age_hours=5.0):
            with mock.patch.dict(
                "os.environ",
                {"SMTP_USERNAME": "sender@example.com", "SMTP_PASSWORD": "test-only"},
                clear=True,
            ), mock.patch.object(aredn_node.smtplib, "SMTP") as smtp:
                server = smtp.return_value.__enter__.return_value
                server.send_message.return_value = (
                    {aredn_node.WARNING_RECIPIENT: (550, b"refused")} if refused else {}
                )
                status = "node:      KN6WWD-YaleStreet\nlan_ip:    10.0.0.1"
                if refused:
                    with self.assertRaises(smtplib.SMTPException):
                        aredn_node.send_warning("KN6WWD-YaleStreet", 6.5, status)
                else:
                    aredn_node.send_warning("KN6WWD-YaleStreet", 6.5, status)
                smtp.assert_called_once_with("smtp.gmail.com", 587, timeout=30)
                server.starttls.assert_called_once()
                server.login.assert_called_once_with("sender@example.com", "test-only")
                message = server.send_message.call_args.args[0]
                self.assertEqual(message["To"], "malcolmslaney@gmail.com")
                self.assertEqual(message["From"], "sender@example.com")
                self.assertIn("6.50 hours ago", message["Subject"])
                self.assertIn("5-hour threshold", message.get_content())
                self.assertIn(status, message.get_content())

    def test_missing_credentials(self):
        with mock.patch.dict("os.environ", {}, clear=True), mock.patch.object(
            aredn_node.smtplib, "SMTP"
        ) as smtp:
            with self.assertRaisesRegex(ValueError, "SMTP_USERNAME and SMTP_PASSWORD"):
                aredn_node.send_warning("KN6WWD-YaleStreet", 6.0, "status")
            smtp.assert_not_called()


if __name__ == "__main__":
    absltest.main()