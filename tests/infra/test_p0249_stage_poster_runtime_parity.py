"""Offline safety rules for Y1 CPU poster configuration parity."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ops" / "p0249-y1-cutover"))
import stage_poster_runtime_parity as m


def workers():
    return {"shared_exact_planning_storage": True, "duplicate_potential_consumers": [],
            "flex_worker_flags": {n: "INDEXED_POTENTIAL_CONSUMER" for n in
                                 ("render_campaign_poster", "dispatch_pending_posters")},
            "y1_worker_flags": {n: "NOT_INDEXED" for n in
                               ("render_campaign_poster", "dispatch_pending_posters")}}


class PosterParity(unittest.TestCase):
    def test_only_absent_enabled_source_flags(self):
        old = dict.fromkeys(m.FLAGS, "true")
        self.assertEqual(m.missing_flags(old, {}, workers()), m.FLAGS)
        self.assertEqual(m.missing_flags(old, {m.FLAGS[0]: "true"}, workers()), m.FLAGS[1:])
        self.assertEqual(m.missing_flags(old, old, workers()), ())
        for bad in ({m.FLAGS[0]: "false"}, {m.OWNER: "123"}):
            with self.assertRaises(RuntimeError):
                m.missing_flags(old, bad, workers())
        with self.assertRaises(RuntimeError):
            m.missing_flags({}, {}, workers())

    def test_duplicate_and_transferred_consumer_block(self):
        old = dict.fromkeys(m.FLAGS, "true")
        for evidence in ({**workers(), "duplicate_potential_consumers": ["render_campaign_poster"]},
                         {**workers(), "flex_worker_flags": {}},
                         {**workers(), "y1_worker_flags": {}}):
            with self.assertRaises(RuntimeError):
                m.missing_flags(old, {}, evidence)

    def test_only_exact_y1_write_and_allowlisted_flags(self):
        cli = Mock(return_value=Mock(returncode=0))
        m.mutate("set", m.FLAGS, "123", cli)
        argv = cli.call_args.args[0]
        self.assertIn(m.Y1, argv)
        self.assertNotIn(m.FLEX, argv)
        self.assertIn(m.OWNER + "=123", argv)
        with self.assertRaises(RuntimeError):
            m.mutate("set", ["RETAIL_FEATURE3_GPU_ENABLED"], "123", cli)
        self.assertEqual(cli.call_count, 1)

    def test_post_handoff_read_only_parity(self):
        old = dict.fromkeys(m.FLAGS, "true")
        evidence = workers()
        for name in evidence["flex_worker_flags"]:
            evidence["flex_worker_flags"][name] = "INDEXED_DISABLED_SETTING"
            evidence["y1_worker_flags"][name] = "INDEXED_POTENTIAL_CONSUMER"
        self.assertEqual(m.missing_flags(old, old, evidence), ())
        with self.assertRaises(RuntimeError):
            m.missing_flags(old, {}, evidence)
        evidence["flex_worker_flags"]["render_campaign_poster"] = "INDEXED_POTENTIAL_CONSUMER"
        evidence["y1_worker_flags"]["render_campaign_poster"] = "INDEXED_DISABLED_SETTING"
        with self.assertRaises(RuntimeError):
            m.missing_flags(old, old, evidence)
