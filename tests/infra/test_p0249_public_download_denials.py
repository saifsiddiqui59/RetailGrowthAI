import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ops" / "p0249-y1-cutover"))
import public_download_denials as m


class DownloadDenialTests(unittest.TestCase):
    def test_only_fixed_download_gets(self):
        read = Mock(return_value=(401, True, 0.1))
        reports = []
        self.assertTrue(m.observe(read, reports.append))
        self.assertEqual([c.args for c in read.call_args_list],
                         [("/api/" + route + "/" + m.UUID + "/download", 18) for route in m.ROUTES])
        self.assertEqual(reports[-1], "P0249_PUBLIC_DOWNLOAD_DENIALS=3/3")

    def test_unmarked_redirect_success_and_timeout_are_failures(self):
        for bad in ((401, False, .1), (302, True, .1), (200, True, .1), (401, True, 18), (0, False, 18)):
            read = Mock(side_effect=[bad, (401, True, .1), (401, True, .1)])
            self.assertFalse(m.observe(read, lambda _: None))
            self.assertEqual(read.call_count, 3)
