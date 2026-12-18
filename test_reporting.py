"""Keep the mathematical proof source visible in command-line results."""
import unittest

from route import parse_case, summarize


class ProofReportingTests(unittest.TestCase):
    def setUp(self):
        self.case = parse_case({"nodes":3, "edges":[[0,1],[1,2]], "demands":[[0,2]]})
        self.route = dict(event="incumbent", paths=[[0,1,2]], upper=1, receipt_s=0.01)
    def report(self, events, verify=True, outcome="finished"):
        run = dict(method="Vertex-price routing", budget_s=2, outcome=outcome, elapsed_s=.02, history=events)
        return summarize(self.case, run, verify)

    def test_integer_price(self):
        events = [dict(event="price_witness", prices=[0,1,0], lower=1, receipt_s=.004),
                  dict(event="bound", origin="integer prices", lower=1, receipt_s=.005), self.route]
        r = self.report(events)
        self.assertEqual(r["certification_kind"], "integer")
        self.assertTrue(r["independently_verified_integer_optimum"])
        self.assertTrue(r["independently_verified_route"])

    def test_solver_only(self):
        r = self.report([dict(event="bound", origin="integer solver", lower=1, receipt_s=.005), self.route])
        self.assertEqual(r["certification_kind"], "numerical_solver")
        self.assertTrue(r["certified"])
        self.assertTrue(r["independently_verified_route"])
        self.assertFalse(r["independently_verified_integer_optimum"])

    def test_timeout_without_route(self):
        r = self.report([], outcome="cutoff")
        self.assertEqual(r["certification_kind"], "open")
        self.assertFalse(r["independently_verified_route"])
        self.assertEqual(r["verified_lower"], 0)
        self.assertIsNone(r["solver_lower"])

    def test_weaker_verified_bound_survives_solver_closure(self):
        self.case = parse_case({"nodes": 3, "edges": [[0, 1], [1, 2]], "demands": [[0, 2]] * 2})
        events = [dict(event="bound", lower=1, origin="average", receipt_s=.001),
                  dict(event="incumbent", paths=[[0, 1, 2]] * 2, upper=2, receipt_s=.002),
                  dict(event="solver", status=0, objective=1.8, dual=0, receipt_s=.003)]
        result = self.report(events)
        self.assertEqual((result["verified_lower"], result["solver_lower"]), (1, 2))
        self.assertEqual(result["solver_origin"], "optimal LP objective")
        self.assertEqual(result["certification_kind"], "numerical_solver")

    def test_witness_delivered_at_deadline(self):
        events = [self.route, dict(event="matching_witness", vertices=[1], lower=1, receipt_s=.011)]
        result = self.report(events, outcome="cutoff")
        self.assertTrue(result["independently_verified_integer_optimum"])
        self.assertEqual(result["verified_witness"], events[1])
        self.assertIsNone(result["solver_lower"])

    def test_rejects_bad_integer_witness_without_full_route_replay(self):
        with self.assertRaises(AssertionError):
            self.report([dict(event="price_witness", prices=[1, 0, 0], lower=1, receipt_s=.001)],
                        verify=False)


if __name__ == "__main__":
    unittest.main()
