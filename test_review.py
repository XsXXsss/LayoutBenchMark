"""Offline regressions. Numeric fixtures never enter the physical leaderboard."""
from collections import Counter
import shutil
from pathlib import Path
import tempfile
import unittest

import review_sky130 as rev
import scorecard as sc
from schmitt_measure import run_length, whitespace, route_metrics


def synthetic():
    gates = dict.fromkeys(sc.GATES, "PASS")
    project = dict.fromkeys(sc.HARD, "PASS")
    normalizer = dict(length=100, width=20, cuts=4, steps=3)
    env = dict(dummy_fraction=1,ring_errors=[0]*4,xor_errors=[0]*2)
    group = dict(matched=4, deviations=dict(x=0,y=0),environment={"ab":env},
                 branches={"ab":dict(dx=0,dw=0,edits=0,cut_delta=0)})
    obs = dict(area=90,h=.01,groups={"g":group},
               signals={"in":dict(length=100,sites=2,turns=4,defects=0)},
               power=dict(coverage={"vdd":{"row":6}},cuts={"v23":10,"v34":8}),
               critical_geometry={"in":dict(parallel=0,longest=0,spacing_margin=10,width_margin=20)})
    ref = dict(area=100,groups={"g":dict(kind="centroid",slots=4,locations=["x","y"],pairs={"ab":normalizer})},
               trees={"in":dict(length=100,absolute=100,sites=2,turns=4,joints=8)},critical=["in"],
               power=dict(coverage={"vdd":{"row":6}},cuts={"v23":10,"v34":8}))
    # Freeze BEFORE perturbation. Real limits come from a separate accepted design.
    values,directions=sc.protection_vector(obs)
    ref["limits"]={k:(v,0,directions[k]) for k,v in values.items()}
    return gates,project,obs,ref


class Scores(unittest.TestCase):
    def test_full_synthetic(self):
        r = sc.evaluate(*synthetic())
        self.assertEqual((r["status"],r["score"],r["diagnostic_points"]),("PASS",100,sc.WEIGHTS))
        self.assertEqual(r["category_points"], {"布局":25,"匹配":25,"信号走线":35,"供电":15})

    def test_gate_order(self):
        self.assertEqual(sc.decide({"drc":"FAIL"},{},{})["score"],0)
        self.assertEqual(sc.decide({"lvs":"FAIL","drc":"UNVERIFIED"},{},{})["score"],0)
        g,h,o,r=synthetic()
        h["pins"]="FAIL"
        self.assertEqual(sc.evaluate(g,h,o,r)["status"],"PROJECT_FAIL")
        g["lvs"]="UNVERIFIED"
        self.assertIsNone(sc.evaluate(g,h,o,r)["score"])
        self.assertEqual(sc.evaluate(g,h,o,r)["status"],"UNVERIFIED")

    def test_pending(self):
        g,h,o,r=synthetic()
        h["visual"]="PENDING"
        self.assertFalse(sc.evaluate(g,h,o,r)["rankable"])
        self.assertEqual(sc.decide(g,dict.fromkeys(sc.HARD,"PASS"),{})["status"],"UNVERIFIED")

    def test_only_predeclared_inactive(self):
        g,h,o,r=synthetic()
        active={k:1 for k in sc.WEIGHTS if k not in sc.CATEGORIES["匹配"]}
        self.assertEqual(sc.decide(g,h,active,inactive=("器件排列","周边环境","配对支路"))["maximum"],75)
        self.assertFalse(sc.decide(g,h,active)["rankable"])
        with self.assertRaises(ValueError):
            sc.decide(g,h,active,inactive=["模块面积"])

    def test_regression_overrides_saturation(self):
        g,h,o,r=synthetic()
        o["signals"]["in"]["length"]=101
        x=sc.evaluate(g,h,o,r)
        self.assertEqual(sum(x["diagnostic_points"].values()),100)
        self.assertEqual((x["status"],x["regressions"]),("PROJECT_FAIL",["signal/in/length","total_length"]))
        self.assertIsNone(x["score"])
        o["power"]["cuts"]["v34"]=7
        self.assertEqual(len(sc.evaluate(g,h,o,r)["regressions"]),3)

    def test_missing_environment_and_wrong_direction(self):
        g,h,o,r=synthetic()
        o["groups"]["g"]["environment"]["ab"]["xor_errors"].pop()
        self.assertFalse(sc.evaluate(g,h,o,r)["rankable"])
        g,h,o,r=synthetic()
        r["limits"]["area"]=(50,0,"min")
        self.assertFalse(sc.evaluate(g,h,o,r)["rankable"])

    def test_missing_inventory(self):
        for field in ("critical_geometry","groups","signals"):
            g,h,o,r=synthetic()
            o[field].clear()
            self.assertEqual(sc.evaluate(g,h,o,r)["status"],"UNVERIFIED")
        g,h,o,r=synthetic()
        del o["groups"]["g"]["deviations"]["x"]
        self.assertFalse(sc.evaluate(g,h,o,r)["rankable"])
        del r["area"]
        g["drc"]="FAIL"
        self.assertEqual(sc.evaluate(g,h,o,r)["score"],0)

    def test_bad_measurement(self):
        for value in (0,float("nan"),float("inf"),-1,True):
            g,h,o,r=synthetic()
            r["area"]=value
            self.assertFalse(sc.evaluate(g,h,o,r)["rankable"])
        with self.assertRaises(ValueError):
            sc.q(0,.05,.05)

    def test_draft_example(self):
        self.assertAlmostEqual(sc.q(.15,.05,.30),.6)
        ref=dict(length=100,absolute=100,sites=2,turns=4,joints=8)
        points=sc.routing(115,2,5,1,ref)
        self.assertAlmostEqual(sum(sc.WEIGHTS[k]*x for k,x in points.items()),25.8)
        self.assertEqual(sc.routing(115,22,14,1,ref)["接头质量"],points["接头质量"])

    def test_equal_meanders(self):
        def length_part(a,b):
            return sc.branch(abs(a-b),0,0,0,dict(length=100,width=1,steps=1,cuts=1))*7-4
        self.assertAlmostEqual(length_part(80,100),.75)
        self.assertEqual(length_part(80,100),length_part(180,200))
        self.assertEqual(sc.edit_distance(["12","23"],["23","12"]),2)

    def test_minimum_supply(self):
        g,h,o,r=synthetic()
        o["power"]["cuts"]={"v23":1000,"v34":2}
        self.assertEqual(sc.supply(**o["power"],ref=r["power"])["最弱供电接口"],.25)
        del o["power"]["cuts"]["v34"]
        self.assertFalse(sc.evaluate(g,h,o,r)["rankable"])

    def test_geom_invariance(self):
        self.assertEqual(run_length([(0,12)]),run_length([(0,3),(3,10),(10,12),(4,9),(3,10)]))
        self.assertAlmostEqual(sc.pair_aggregate([0,1]),.35)
        self.assertEqual(sc.placement("ratio",4,4,[0,.16]),0)
        self.assertEqual(sc.placement("centroid",4,4,[0,.005]),1)

    def test_whitespace_entry(self):
        frame=(-1000,-1000,21000,21000)
        self.assertEqual(whitespace(frame,[])["h"],0)
        walls=[(4000,4000,5000,16000),(15000,4000,16000,16000),
               (5000,4000,15000,5000),(5000,15000,9500,16000),(10500,15000,15000,16000)]
        closed=whitespace(frame,walls)
        self.assertEqual(closed["unusable"],101)
        self.assertEqual(whitespace(frame,walls[:3])["unusable"],0)
        # Exact fit leaves no translation slack in one axis. Test separately from the slit.
        self.assertEqual(whitespace((0,0,20000,20000),walls[:3])["unusable"],56)
        self.assertEqual(whitespace((0,0,3000,4000),[])["unusable"],12)


@unittest.skipUnless(rev.WORKSPACE, 'requires a separate reviewer-owned LAYOUTBENCH_WORKSPACE')
class Physical(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report=rev.replay()

    def test_true_result(self):
        r=self.report
        self.assertEqual(r["physical"]["gates"],dict(gds="PASS",drc="FAIL",lvs="PASS"))
        self.assertEqual(r["physical"]["drc"]["process_exit"],0)
        self.assertEqual(Counter(d["gap_um"] for d in r["markers"]),{.1:10,.12:26})
        self.assertEqual(len({d["instance"] for d in r["markers"]}),18)
        self.assertEqual(len(r["physical"]["lvs"]["pin_pairs"]),4)
        self.assertEqual(r["summary"]["score"],0)
        self.assertFalse(r["summary"]["rankable"])
        self.assertEqual(len(r["summary"]["missing"]),7)
        self.assertEqual(len(r["mask_compare"]["by_stream"]),19)
        self.assertTrue(all(m["xor_area_um2"]==0 for m in r["mask_compare"]["by_stream"]))
        self.assertAlmostEqual(r["area"]["bbox_um2"],1424.096)
        self.assertAlmostEqual(r["devices"]["functional_um2"],27.945)
        self.assertEqual(len(r["devices"]["owners"]),8)
        self.assertEqual(r["continuity"]["actual_array_cuts"],720)
        self.assertEqual(r["isolation"]["nwell_components"],13)

    def test_public_rubric_matches_score_engine(self):
        from review_view import table
        rows=table(self.report)
        text=(rev.HERE/"ANALOG_LAYOUT_SCORECARD_SKY130.md").read_text(encoding="utf8")
        html=(rev.HERE/"评分细则.html").read_text(encoding="utf8")
        self.assertEqual([t["label"] for t in rows],list(sc.WEIGHTS))
        for t in rows:
            key=t["label"]
            self.assertEqual(t["id"],key)
            self.assertIn(f'| {t["category"]} | {key} | {t["weight"]} |',text)
            self.assertIn(key,html)
        self.assertEqual(set(self.report["summary"]["missing"]),
                         {t["label"] for t in rows if t["diagnostic"] is None})
        self.assertEqual(self.report["summary"]["category_points"],{})
        body=html.split("<main>",1)[1].split("</main>",1)[0]
        self.assertNotRegex(text+body,r"(?<![A-Za-z0-9])[APMR][0-9](?![A-Za-z0-9])")

    def test_handbook_actual_measurements(self):
        a=self.report["area"]
        nets=self.report["routing"]["nets"]
        signals=[nets[n] for n in ("in","m","out")]
        self.assertEqual(sum(s["flagged_paths"] for s in signals),71)
        self.assertEqual(sum(s["overhang_nm"] for s in signals),6390)
        self.assertEqual(sum(s["via_sites"] for s in signals),102)
        self.assertAlmostEqual(sum(s["length_um"] for s in signals),461.810)
        self.assertEqual(round(a["space"]["h"]*100,2),21.80)
        self.assertEqual(self.report["summary"]["diagnostic_points"],
                         {"不可复用空白":0,"器件排列":0,"配对支路":7})

    def test_removed_cut_and_native_pin(self):
        from continuity import verify
        for case in ("cut","pin"):
            g=rev.read(rev.GEOM)
            def target(r):
                if case=="cut":
                    return r["kind"]=="shape" and r.get("viaParentRowId") is not None and r["layer"]=="via2"
                return r["kind"]=="pinfig" and r["term"]=="G"
            g["geometry"].remove(next(r for r in g["geometry"] if target(r)))
            result=verify(g,rev.read(rev.VIEWS/"routing_plan.json"))
            self.assertEqual(result["status"],"FAIL")
            self.assertEqual(result["actual_array_cuts"] if case=="cut" else result["qualified_native_terminals"],
                             719 if case=="cut" else 71)

    def test_extra_dummy(self):
        from pipeline import llir
        doc=llir.load(rev.VIEWS/"layout.llir")
        rows=rev.read(rev.GEOM)["geometry"]
        inst={r["inst"]:r for r in rows if r["kind"]=="instance"}
        inst["extra_filler"]=inst["XMdum0_1"]
        with self.assertRaisesRegex(ValueError,"inventory"):
            rev.device_audit(doc,rows,rev.read(rev.VIEWS/"routing_plan.json"),inst)

    def test_duplicate_path(self):
        rows=rev.read(rev.GEOM)["geometry"]
        path=next(r for r in rows if r["kind"]=="shape" and r["scope"]=="top" and
                  r["net"]=="in" and r["objType"]=="path" and r["layer"]=="met2")
        after=route_metrics(rows+[dict(path,llirId="duplicate")],self.report["via"]["details"])["nets"]["in"]
        self.assertEqual(after["length_um"],self.report["routing"]["nets"]["in"]["length_um"])
        self.assertGreater(after["duplicate_um"],0)

    def test_changed_raw_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"copy"
            shutil.copytree(rev.EVIDENCE,p)
            lock=rev.sha(rev.EVIDENCE/"receipt.json")
            (p/"report.lvsdb").write_bytes(b"")
            result=rev.verify_physical(p,lock)
            self.assertEqual(result["gates"]["lvs"],"UNVERIFIED")
            self.assertEqual(sc.decide(result["gates"],{},{})["score"],0)
            (p/"report.lyrdb").write_bytes(b"<report><items/></report>")
            self.assertEqual(rev.verify_physical(p,lock)["gates"]["drc"],"UNVERIFIED")
            (p/"input.gds").write_bytes(b"")
            with self.assertRaisesRegex(ValueError,"binding"):
                rev.verify_physical(p,lock)
            with self.assertRaisesRegex(ValueError,"receipt"):
                rev.verify_physical(p,"0"*64)


if __name__=="__main__":
    unittest.main()
