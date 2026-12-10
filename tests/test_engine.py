"""Regression tests for sandbox evidence and bounded provider ranking."""

import unittest
from unittest.mock import patch

from infrapilot import engine


START = 1_769_300_000_000


def ticks(state, begin, end):
    return [event for i in range(begin, end) for event in engine.sample(state, START + 1000 * i)]


class InvestigationTest(unittest.TestCase):
    def test_fault_paths_rank_evidence_and_verify_restoration(self):
        expected = {
            "database-exhaustion": "postgres",
            "deployment-regression": "checkout",
            "dependency-timeout": "payments",
            "resource-saturation": "worker",
            "queue-backlog": "queue",
            "cascading-failure": "postgres",
        }
        healthy = engine.initial_state()
        baseline = ticks(healthy, 0, 12)
        self.assertIsNone(engine.investigate(baseline))
        for scenario, service in expected.items():
            with self.subTest(scenario=scenario):
                faulty = engine.inject(healthy, scenario, START + 12_000)
                affected = ticks(faulty, 12, 21)
                report = engine.investigate(baseline + affected)
                self.assertEqual(report["causes"][0]["service"], service)
                self.assertFalse(engine.verify(affected)["passed"])
                self.assertTrue(set(report["causes"][0]["evidence"]) <= {e["id"] for e in affected})
                restored = engine.recover(faulty, report["recommendation"])
                self.assertTrue(engine.verify(ticks(restored, 21, 24))["passed"])
                self.assertFalse(engine.verify(ticks(faulty, 21, 24))["passed"])
        self.assertTrue(engine.verify(ticks(healthy, 12, 15))["passed"])

    def test_cascading_failure_touches_services_across_multiple_edges(self):
        faulty = engine.inject(engine.initial_state(), "cascading-failure", START)
        sample = engine.sample(faulty, START + 2000)
        failed = {event["service"] for event in sample if event["kind"] == "log"}
        self.assertTrue({"postgres", "payments", "checkout", "gateway", "worker"} <= failed)
        traces = {event["trace_id"] for event in sample if event["kind"] == "trace"}
        self.assertEqual(len(traces), 1)

    def test_action_catalog_rejects_unsupported_action_and_target(self):
        state = engine.initial_state()
        for action in ({"action": "arbitrary", "service": "postgres"},
                       {"action": "reset-pool", "service": "checkout"}):
            with self.subTest(action=action), self.assertRaises(ValueError):
                engine.recover(state, action)
        self.assertFalse(engine.verify(engine.sample(state, START) * 3)["passed"])

    def test_external_signals_can_open_incident_without_sandbox_action(self):
        source = [{"id": str(i), "ts": START + i * 1000, "service": "my-api", "kind": "metric",
                   "name": "http.error_rate", "value": .18} for i in range(8)]
        report = engine.investigate(source, [])
        self.assertEqual(report["causes"][0]["service"], "my-api")
        self.assertEqual(report["recommendation"]["action"], "")

    def test_deployment_evidence_requires_correlation_with_onset(self):
        state = engine.initial_state()
        faulty = engine.inject(state, "deployment-regression", START + 12_000)
        events = ticks(state, 0, 12) + ticks(faulty, 12, 21)
        report = engine.investigate(events)
        self.assertIn("deploy", {event["kind"] for event in report["evidence"]})
        stale = [{**event, "ts": START - 30_000} if event["kind"] == "deploy" else event for event in events]
        self.assertNotIn("deploy", {event["kind"] for event in engine.investigate(stale)["evidence"]})

    def test_provider_invalid_ranking_falls_back_and_cannot_supply_action(self):
        healthy = engine.initial_state()
        faulty = engine.inject(healthy, "database-exhaustion", START + 12_000)
        stream = ticks(healthy, 0, 12) + ticks(faulty, 12, 21)
        with patch("infrapilot.provider._complete", return_value=([0, 0], 0)):
            outcome = engine.investigate(stream, mode="hybrid", provider=object())
        self.assertEqual(outcome["method"], "deterministic-fallback")
        self.assertEqual(outcome["recommendation"]["action"], "reset-pool")


if __name__ == "__main__":
    unittest.main()
