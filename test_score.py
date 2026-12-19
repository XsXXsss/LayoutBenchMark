"""In-memory and temporary synthetic tests of the public JSON interface."""
import json
from pathlib import Path
import tempfile
import unittest

import score
from test_review import synthetic


class Inputs(unittest.TestCase):
    def test_json_roundtrip(self):
        g, h, m, r = synthetic()
        evidence = dict(gates=g, project=h, measurements=m)
        result = score.calculate(json.loads(json.dumps(evidence)), json.loads(json.dumps(r)))
        self.assertEqual(result["score"], 100)
        g["drc"] = "FAIL"
        self.assertEqual(score.calculate(evidence, {})["score"], 0)
        g["drc"] = "PASS"
        self.assertIsNone(score.calculate(evidence, {})["score"])

    def test_required_verifications_never_award_points(self):
        for gate in ("gds", "drc", "lvs", "postsim"):
            for value in (None, "PENDING", "SKIP", "FAIL", "PASS"):
                with self.subTest(gate=gate, value=value):
                    g,h,m,r=synthetic()
                    if value is None:
                        del g[gate]
                    else:
                        g[gate]=value
                    result=score.calculate(dict(gates=g,project=h,measurements=m),r)
                    self.assertEqual(sum(result["diagnostic_points"].values()),100)
                    self.assertEqual(result["maximum"],100)
                    self.assertEqual(result["rankable"],value=="PASS")
                    if value=="FAIL":
                        self.assertEqual((result["status"],result["score"]),("FAIL",0))
                        self.assertIn(gate,result["rejected"])
                    elif value=="PASS":
                        self.assertEqual(result["score"],100)
                        self.assertEqual(sum(result["category_points"].values()),100)
                    else:
                        self.assertEqual(result["status"],"UNVERIFIED")
                        self.assertIsNone(result["score"])
                        self.assertIn(gate,result["unknown"])

    def test_confirmed_rejection_precedes_pending_verification(self):
        for failed,pending in [("postsim","lvs"), ("drc","postsim")]:
            g,h,m,r=synthetic()
            g[failed]="FAIL"
            del g[pending]
            result=score.calculate(dict(gates=g,project=h,measurements=m),r)
            self.assertEqual((result["status"],result["score"],result["rankable"]),("FAIL",0,False))
            self.assertIn(failed,result["rejected"])
            self.assertIn(pending,result["unknown"])

    def test_duplicate_and_nonfinite_numbers(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"data.json"
            for data in ['{"n":42,"n":39}', '{"n":NaN}', '{"n":1e500}', '[]']:
                with self.subTest(data=data):
                    path.write_text(data, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        score.read_object(path)

    def test_explicit_inputs(self):
        g,h,m,r=synthetic()
        with self.assertRaises(ValueError):
            score.calculate(dict(gates=g, project=h, measurements=m, score=100),r)
        h["nonregression"]="PASS"
        m["signals"]["in"]["length"]=101
        result=score.calculate(dict(gates=g,project=h,measurements=m),r)
        self.assertEqual(result["status"],"PROJECT_FAIL")
        self.assertFalse(result["rankable"])


if __name__=="__main__":
    unittest.main()
