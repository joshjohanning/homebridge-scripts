"""Offline tests for the feeder schedule cache and local confirmation."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import feeder


def example(mode):
    # Synthetic schedule records; no real device configuration.
    enabled = feeder.REGULAR if mode == "regular" else feeder.VACATION
    return "".join(key + ("1" if key in enabled else "0") + "000000"
                   for key in sorted(feeder.MANAGED)) + "010600031000000"


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = feeder.ScheduleCache(Path(self.temp.name), "test-device")
        self.config = {"id": "test-device"}
        self.now = 10000
        self.read = Mock(return_value=example("regular"))
        self.write = Mock()
        self.regular = example("regular")
        self.vacation = example("vacation")

    def action(self, action, seed=None):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            feeder.schedule_action(action, self.config, self.cache, self.read,
                                   self.write, lambda: self.now,
                                   io.StringIO(seed) if seed is not None else None)
        return out.getvalue().strip()

    def test_initial_sync_and_periodic_refresh(self):
        self.assertEqual(json.loads(self.action("sync")), {"On": False})
        self.read.assert_called_once()
        self.now += 899
        self.action("sync")
        self.read.assert_called_once()
        self.now += 1
        self.read.return_value = self.vacation
        self.assertEqual(json.loads(self.action("sync")), {"On": True})
        self.assertEqual(self.read.call_count, 2)

    def test_local_only_seed_and_round_trip_without_cloud(self):
        self.config["schedule_local_only"] = True
        self.action("seed-schedule", self.regular)
        self.action("vacation")
        self.write.assert_called_once_with(self.config, self.vacation)
        self.assertEqual(json.loads(self.action("sync")), {"On": True})
        self.action("regular")
        self.assertEqual(self.cache.load()["schedule"], self.regular)
        self.assertEqual(json.loads(self.action("sync")), {"On": False})
        self.read.assert_not_called()

    def test_local_only_without_seed_refuses_write(self):
        self.config["schedule_local_only"] = True
        with self.assertRaisesRegex(RuntimeError, "No valid schedule cache"):
            self.action("vacation")
        self.read.assert_not_called()
        self.write.assert_not_called()

    def test_cloud_failure_uses_valid_cache_and_throttles_retries(self):
        self.action("sync")
        self.now += 900
        self.read.side_effect = feeder.CloudUnavailable("unavailable")
        self.action("vacation")
        self.assertEqual(self.cache.load()["schedule"], self.vacation)
        self.action("sync")
        self.assertEqual(self.read.call_count, 2)
        self.write.assert_called_once_with(self.config, self.vacation)

    def test_invalid_cloud_schedule_invalidates_cache(self):
        self.action("sync")
        self.now += 900
        self.read.return_value = "bad"
        with self.assertRaises(RuntimeError):
            self.action("vacation")
        self.assertIsNone(self.cache.load())
        self.write.assert_not_called()

    def test_uncertain_write_invalidates_and_blocks_local_only(self):
        self.config["schedule_local_only"] = True
        self.action("seed-schedule", self.regular)
        self.write.side_effect = RuntimeError("No report")
        with self.assertRaisesRegex(RuntimeError, "No report"):
            self.action("vacation")
        self.assertIsNone(self.cache.load())
        with self.assertRaisesRegex(RuntimeError, "No valid schedule cache"):
            self.action("regular")
        self.assertEqual(self.write.call_count, 1)

    def test_same_mode_still_writes(self):
        self.config["schedule_local_only"] = True
        self.action("seed-schedule", self.regular)
        self.action("regular")
        self.write.assert_called_once_with(self.config, self.regular)

    def test_wrong_device_and_corrupt_cache(self):
        self.action("sync")
        other = feeder.ScheduleCache(self.cache.directory, "other-device")
        self.assertIsNone(other.load())
        self.cache.path.write_text("{")
        self.assertIsNone(self.cache.load())

    def test_explicit_cloud_refresh_in_local_only(self):
        self.config["schedule_local_only"] = True
        self.action("refresh-schedule")
        self.read.assert_called_once()
        self.assertEqual(self.cache.load()["source"], "cloud")

    def test_seed_mixed_mode_rejected(self):
        self.config["schedule_local_only"] = True
        mixed = self.regular.replace(sorted(feeder.REGULAR)[0] + "1",
                                     sorted(feeder.REGULAR)[0] + "0")
        with self.assertRaisesRegex(RuntimeError, "known regular or vacation"):
            self.action("seed-schedule", mixed)
        self.assertIsNone(self.cache.load())

    def test_preview_no_device_write(self):
        self.action("preview-vacation")
        self.write.assert_not_called()

    def enable_mode_reconciliation(self):
        self.config.update(schedule_local_only=True,
                           schedule_mode_reconcile_seconds=3600)
        self.action("seed-schedule", self.regular)

    def test_hourly_mode_only_reconciliation(self):
        self.enable_mode_reconciliation()
        self.assertEqual(json.loads(self.action("sync")), {"On": False})
        self.read.assert_called_once()
        # Cloud-only changes include a different unmanaged portion and record.
        other = self.vacation.replace("010600031000000", "010600051000000")
        other += "010900021000000"
        self.read.return_value = other
        self.now += 3599
        self.assertEqual(json.loads(self.action("sync")), {"On": False})
        self.read.assert_called_once()
        self.now += 1
        self.assertEqual(json.loads(self.action("sync")), {"On": True})
        self.assertEqual(self.read.call_count, 2)
        self.assertEqual(self.cache.load()["schedule"], self.vacation)
        self.assertEqual(self.cache.load()["source"], "cloud-mode")
        self.write.assert_not_called()
        # Subsequent writes still use the original full local definition.
        self.action("regular")
        self.write.assert_called_once_with(self.config, self.regular)

    def test_mode_reconcile_cloud_failure_retains_cache_and_throttles(self):
        self.enable_mode_reconciliation()
        self.read.side_effect = feeder.CloudUnavailable("unavailable")
        self.assertEqual(json.loads(self.action("sync")), {"On": False})
        self.assertEqual(self.cache.load()["schedule"], self.regular)
        self.now += 3599
        self.action("sync")
        self.read.assert_called_once()
        self.now += 1
        self.read.side_effect = None
        self.read.return_value = self.vacation
        self.assertEqual(json.loads(self.action("sync")), {"On": True})
        self.assertEqual(self.read.call_count, 2)
        self.write.assert_not_called()

    def test_mode_reconcile_rejects_unrecognized_or_malformed_cloud(self):
        self.enable_mode_reconciliation()
        key = sorted(feeder.VACATION)[0]
        mixed = self.vacation.replace(key + "1", key + "0")
        changed_portion = self.vacation.replace(key, key[:-1] + "3")
        for raw in ("bad", mixed, changed_portion, None):
            with self.subTest(raw=raw):
                self.read.return_value = raw
                self.assertEqual(json.loads(self.action("sync")), {"On": False})
                self.assertEqual(self.cache.load()["schedule"], self.regular)
                self.assertEqual(self.cache.load()["source"], "manual")
                self.now += 3600
        self.assertEqual(self.read.call_count, 4)
        self.write.assert_not_called()

    def test_mode_reconcile_only_runs_on_sync_and_waits_after_write(self):
        self.enable_mode_reconciliation()
        self.action("preview-vacation")
        self.action("vacation")
        self.read.assert_not_called()
        self.now += 3599
        self.assertEqual(json.loads(self.action("sync")), {"On": True})
        self.read.assert_not_called()
        self.now += 1
        self.assertEqual(json.loads(self.action("sync")), {"On": False})
        self.read.assert_called_once()
        self.write.assert_called_once_with(self.config, self.vacation)

    def test_mode_reconcile_does_not_bootstrap_missing_or_uncertain_cache(self):
        self.enable_mode_reconciliation()
        self.write.side_effect = RuntimeError("No report")
        with self.assertRaisesRegex(RuntimeError, "No report"):
            self.action("vacation")
        with self.assertRaisesRegex(RuntimeError, "No valid schedule cache"):
            self.action("sync")
        self.read.assert_not_called()
        self.assertIsNone(self.cache.load())

    def test_mode_reconcile_disabled_or_invalid_interval(self):
        self.enable_mode_reconciliation()
        for interval in (0, -1, "3600", True, None):
            with self.subTest(interval=interval):
                self.config["schedule_mode_reconcile_seconds"] = interval
                self.assertEqual(json.loads(self.action("sync")), {"On": False})
        self.read.assert_not_called()

    def test_old_cache_reconciles_without_new_metadata(self):
        self.enable_mode_reconciliation()
        state = self.cache.load()
        state.pop("mode_cloud_attempt_at")
        self.cache.save(state)
        self.read.return_value = self.vacation
        self.assertEqual(json.loads(self.action("sync")), {"On": True})
        self.assertEqual(self.cache.load()["mode_cloud_attempt_at"], self.now)

    def test_mode_reconcile_does_not_change_default_hybrid(self):
        self.config["schedule_mode_reconcile_seconds"] = 3600
        self.action("sync")
        self.now += 900
        self.read.return_value = self.vacation + "010900021000000"
        self.assertEqual(json.loads(self.action("sync")), {"On": True})
        self.assertEqual(self.cache.load()["schedule"], self.read.return_value)
        self.assertEqual(self.read.call_count, 2)

    def test_cloud_failure_without_cache(self):
        self.read.side_effect = feeder.CloudUnavailable("unavailable")
        with self.assertRaises(feeder.CloudUnavailable):
            self.action("vacation")
        self.write.assert_not_called()


class LocalReportTests(unittest.TestCase):
    def test_receive_matching_report(self):
        d = Mock()
        d.set_value.return_value = None
        d.receive.side_effect = [{"dps": {"115": "event"}},
                                 {"dps": {"207": "AbC"}}]
        with patch.object(feeder, "make_device", return_value=d):
            feeder.write_schedule({}, "abc")
        d.set_value.assert_called_once_with(207, "abc", nowait=True)
        d.close.assert_called_once()

    def test_mismatch_fails_no_retry(self):
        d = Mock()
        d.set_value.return_value = None
        d.receive.return_value = {"dps": {"207": "other"}}
        with patch.object(feeder, "make_device", return_value=d):
            with self.assertRaisesRegex(RuntimeError, "did not match"):
                feeder.write_schedule({}, "abc")
        d.set_value.assert_called_once()
        d.close.assert_called_once()

    def test_timeout_fails_no_retry(self):
        d = Mock()
        d.set_value.return_value = None
        with patch.object(feeder, "make_device", return_value=d), patch.object(
            feeder.time, "monotonic", side_effect=[0, 21]
        ):
            with self.assertRaisesRegex(RuntimeError, "No matching"):
                feeder.write_schedule({}, "abc")
        d.set_value.assert_called_once()
        d.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
