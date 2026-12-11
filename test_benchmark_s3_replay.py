import unittest
from decimal import Decimal

from benchmark_s3_replay import COST, COUNTS, SEEDS, aggregate, annotate_run
from replay_s3 import METHODS
from replay_workloads import BENCHMARK_SCENARIOS, generated_workload


class ReplayBenchmarkTests(unittest.TestCase):
    def test_paired_aggregation_retains_losses_and_counts_ties(self):
        def run(seed, costs):
            rows = [
                {"method": method, COST: cost, **dict.fromkeys(COUNTS, 1)}
                for method, cost in zip(METHODS, costs, strict=True)
            ]
            return annotate_run("mixed", seed, rows)

        rows = run(42, ["100", "90", "90", "110"]) + run(43, ["200", "190", "185", "180"])
        cost_aware = [row for row in rows if row["method"] == "cost_aware"]
        self.assertEqual([row["cost_minus_fixed_inactivity_usd"] for row in cost_aware], [20, -5])
        self.assertEqual([row["cost_minus_cheapest_usd"] for row in cost_aware], [20, 0])
        by_method = {row["method"]: row for row in aggregate(rows) if row["scenario"] == "mixed"}
        result = by_method["cost_aware"]
        self.assertEqual(result["median_savings_vs_always_standard_usd"], Decimal(5))
        self.assertEqual(result["min_savings_vs_always_standard_usd"], -10)
        self.assertEqual(result["max_savings_vs_always_standard_usd"], 20)
        self.assertEqual(result["median_cost_minus_fixed_inactivity_usd"], Decimal("7.5"))
        self.assertEqual(result["cheapest_runs"], 1)
        self.assertEqual(by_method["fixed_inactivity"]["cheapest_runs"], 1)
        self.assertEqual(by_method["fixed_age"]["sole_cheapest_runs"], 0)
        self.assertEqual(result["sum_total_restore_wait_minutes"], 2)

    def test_fixed_scenarios_and_seeds(self):
        self.assertEqual(SEEDS, (42, 43, 44, 45, 46))
        workloads = {name: generated_workload(42, scenario=name) for name in BENCHMARK_SCENARIOS}
        self.assertEqual(workloads["mixed"], generated_workload(42))
        self.assertEqual(len({len(workload["events"]) for workload in workloads.values()}), 3)
        self.assertTrue(all(len(workload["objects"]) == 60 for workload in workloads.values()))
