"""Guard direct construction of rate snapshots; CPU only."""
from dataclasses import replace
from decimal import Decimal
from unittest import TestCase
from feature5_motion.azure_pricing import VerifiedAzureRates, estimate_execution_usd
from feature5_motion.contracts import MotionError

class NativePriceSafety(TestCase):
    def test_direct_negative_or_nonfinite_prices_denied(self):
        rates=VerifiedAzureRates("eastus","A100",Decimal(".001"),Decimal(".0001"),Decimal(".00001"),"2026-10-26")
        for value in (Decimal("-1"),Decimal("NaN"),Decimal("Infinity"),True,0):
            with self.subTest(value=value),self.assertRaises(MotionError):
                estimate_execution_usd(replace(rates,gpu_per_second_usd=value),billable_seconds=60,vcpus=4,gib_memory=16)
    def test_estimate_rounds_up_not_down(self):
        rates=VerifiedAzureRates("eastus","A100",Decimal(".0000001"),Decimal(".0000001"),Decimal(".0000001"),"2026-10-26")
        self.assertEqual(estimate_execution_usd(rates,billable_seconds=1,vcpus=1,gib_memory=1),Decimal(".000001"))
