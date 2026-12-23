"""Exercise the monitoring state machine without network or device access."""
import copy
import unittest
from unittest.mock import Mock

from monitor import run_check


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.now = 10000
        self.state = {
            "lan_failures": 0,
            "last_cloud_check": self.now,
            "cloud_candidate": "online",
            "cloud_count": 2,
            "cloud_status": "online",
            "alerted": False,
        }
        self.cloud = Mock(return_value="online")
        self.send = Mock()
        self.saved = []

    def tick(self, online=True, seconds=60):
        self.now += seconds
        run_check(self.state, online, self.now, self.cloud, self.send,
                  lambda state: self.saved.append(copy.deepcopy(state)))

    def lan_outage(self):
        for _ in range(5):
            self.tick(False)

    def test_threshold_and_no_duplicate_warnings(self):
        for _ in range(4):
            self.tick(False)
        self.send.assert_not_called()
        self.tick(False)
        self.send.assert_called_once_with("Pet Feeder - Warning",
                                          "Feeder unreachable on the local network.", "high")
        self.tick(False)
        self.assertEqual(self.send.call_count, 1)

    def test_recovery_requires_two_successes_and_refreshes_cloud(self):
        self.lan_outage()
        self.tick()
        self.assertTrue(self.state["lan_alerted"])
        self.tick(False)
        self.tick()
        self.assertTrue(self.state["lan_alerted"])
        self.cloud.return_value = "offline"
        self.tick()
        self.cloud.assert_called_once()
        self.assertFalse(self.state["lan_alerted"])
        self.assertEqual(self.state["cloud_status"], "online")
        self.assertEqual(self.state["cloud_candidate"], "offline")
        message = self.send.call_args.args[1]
        self.assertIn("Local network connectivity restored", message)
        self.assertNotIn("Cloud connectivity restored", message)
        self.assertIn("8m", message)
        self.tick()
        self.assertEqual(self.send.call_count, 2)

    def test_independent_cloud_and_lan_outage_and_recovery(self):
        self.lan_outage()
        self.cloud.return_value = "offline"
        self.tick(False, seconds=900)
        self.assertFalse(self.state["cloud_alerted"])
        self.tick(False, seconds=900)
        self.assertTrue(self.state["cloud_alerted"])
        self.tick()
        self.tick()
        self.assertFalse(self.state["lan_alerted"])
        self.assertTrue(self.state["cloud_alerted"])
        self.cloud.return_value = "online"
        self.tick(seconds=900)
        self.assertFalse(self.state["cloud_alerted"])
        self.assertIn("Tuya Cloud connectivity restored", self.send.call_args.args[1])
        self.assertEqual(self.send.call_count, 4)

    def test_cloud_recovers_while_lan_still_down(self):
        self.lan_outage()
        self.cloud.return_value = "unknown"
        self.tick(False, seconds=900)
        self.tick(False, seconds=900)
        self.assertTrue(self.state["cloud_alerted"])
        self.cloud.return_value = "online"
        self.tick(False, seconds=900)
        self.assertFalse(self.state["cloud_alerted"])
        self.assertTrue(self.state["lan_alerted"])

    def test_normal_cloud_polling(self):
        for _ in range(14):
            self.tick()
        self.cloud.assert_not_called()
        self.tick()
        self.cloud.assert_called_once()

    def test_retry_notification_without_losing_other_alert(self):
        self.lan_outage()
        self.cloud.return_value = "offline"
        self.tick(False, seconds=900)
        self.send.side_effect = RuntimeError("private URL")
        with self.assertRaisesRegex(RuntimeError, "^Notification delivery failed: cloud$"):
            self.tick(False, seconds=900)
        self.assertFalse(self.saved[-1]["cloud_alerted"])
        self.assertTrue(self.saved[-1]["lan_alerted"])
        self.send.side_effect = None
        self.tick(False)
        self.assertTrue(self.state["cloud_alerted"])

    def test_recovery_delivery_retry(self):
        self.lan_outage()
        self.tick()
        self.send.side_effect = RuntimeError("network")
        with self.assertRaisesRegex(RuntimeError, "lan"):
            self.tick()
        self.assertTrue(self.saved[-1]["lan_alerted"])
        self.send.side_effect = None
        self.tick()
        self.assertFalse(self.state["lan_alerted"])

    def test_migrate_legacy_lan_alert(self):
        self.state.update(alerted=True, lan_failures=145)
        self.tick()
        self.send.assert_not_called()
        self.tick()
        self.assertFalse(self.state["lan_alerted"])
        self.assertIn("duration unavailable", self.send.call_args.args[1])

    def test_migrate_legacy_cloud_alert(self):
        self.state.update(alerted=True, cloud_status="offline", cloud_candidate="offline")
        self.tick()
        self.assertTrue(self.state["cloud_alerted"])
        self.send.assert_not_called()
        self.tick(seconds=900)
        self.assertFalse(self.state["cloud_alerted"])

    def test_short_lan_glitch_does_not_warn(self):
        self.tick(False)
        self.tick()
        self.send.assert_not_called()
        self.assertNotIn("lan_problem_since", self.state)


if __name__ == "__main__":
    unittest.main()
