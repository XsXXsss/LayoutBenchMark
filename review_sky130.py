"""Replay the reviewer-controlled Schmitt run or inspect fresh Bridge Lite physical reports."""
from collections import Counter
from hashlib import sha256
import argparse
import json
from pathlib import Path
import sys

from bench import HERE, DATA, ROOT, WORKSPACE, REV, Upstream, need
from collect_netlists import BASE, verify as verify_catalog
from bridge_review import CIRCUIT, PORTS, SHA, TASK, TOP, UP, arguments, effective, sha
from scorecard import HARD, decide, q, pair_aggregate, branch, placement

CASE = DATA/"schmitt"
ARCHIVE = ROOT/"output/sky130_native_20261206"
OA = ARCHIVE/"oa_via_recipe"
DISK = OA/"disk_geometry"
VIEWS = ARCHIVE/"via_recipe"
MAP = ROOT/"outputs/sky130_pdk_fa87f8/cadence/VirtuosoOA/layer.map"
UP_TASK = UP/"tasks"/TASK
ANN = UP_TASK/"tests/tools/eda/quality/annotations"/(TASK+".json")
GEOM = DISK/"actual_layout_geometry.json"
ACK = DISK/"geometry_receipt.json"
OVERVIEW = DISK/"actual_layout_geometry_overview.json"
POLICY = ROOT/"layout/data/layout_utilization_policy.json"
EVIDENCE = CASE/"evidence"
LOCK = CASE/"reviewer_lock.json"
sys.path[:0]=[str(ROOT/"layout/llir/flow"),str(DATA.parent/"sky130"),str(ROOT),str(UP_TASK/"tests/tools")]


def read(path):
    return json.loads(path.read_bytes())


def trusted_inputs():
    return [CIRCUIT, BASE/"catalog.json", BASE/"configs/paper-v1/sources.json", MAP, POLICY, ANN,
            UP_TASK/"tests/task/constraints.json",UP_TASK/"tests/tools/eda/verify.py",
            VIEWS/"layout.llir",VIEWS/"layout.llirs",VIEWS/"layout.llirp",
            VIEWS/"routing_plan.json",VIEWS/"technology.json", GEOM,ACK,OVERVIEW,
            OA/"disk_records/oa_records.json",OA/"disk_records/hierarchy.llir",
            EVIDENCE/"native.gds",EVIDENCE/"strmout.log",EVIDENCE/"receipt.json",
            EVIDENCE/"actual_layout_geometry_overview.png"]


def verify_physical(path,receipt_sha):
    """Always reparse the native reports. A successful process exit alone proves nothing."""
    upstream=Upstream(UP)
    for name in ("__init__.py","verify.py","area_extracted.py","area_v2.py","lvs_policy.py","pex.py"):
        upstream.read((UP_TASK/"tests/tools/eda"/name).relative_to(UP).as_posix())
    from eda import verify
    need(Path(verify.__file__).resolve()==(UP_TASK/'tests/tools/eda/verify.py').resolve(), 'wrong verifier import')
    need(sha(path/"receipt.json")==receipt_sha,"reviewer receipt mismatch")
    record=read(path/"receipt.json")
    gds=path/"input.gds"
    need(record["revision"]==REV and record["version"]=="KLayout 0.30.12" and record["top"]==TOP and
         record["schema"]=="sky130-bridge-review/1" and
         sha(gds)==record["gds_sha256"]==record["sha256"]["input.gds"] and
         sha(CIRCUIT)==record["dut_sha256"]==record["sha256"]["reference.spice"]==
         "c6c35ed0e5505a707545dba3b00e4b3dbdcb788c32d3430b594324de9ffc9f80","wrong input binding")
    data=verify.geometry(gds,TOP)
    need(data["top_cells"]==[TOP] and data["dbu_um"]==.001,"wrong top or DBU")
    report=dict(gds=data,source_sha256=record["dut_sha256"],gds_sha256=sha(gds),receipt_sha256=receipt_sha)
    gates={"gds":"PASS"}
    for mode in ("drc","lvs"):
        try:
            receipt=record["checks"][mode]
            rc=receipt["returncode"]
            need(receipt["argv"]==arguments(mode) and receipt["deck"]==SHA[mode] and
                 receipt["effective_sha256"]==record["sha256"]["run."+mode]==sha256(effective(mode)).hexdigest(),
                 "unbound deck/options")
            files=["drc.log","report.lyrdb"] if mode=="drc" else ["lvs.log","extracted.spice","report.lvsdb"]
            if mode=="lvs" and rc==0:
                files.append("ports.json")
            for name in files:
                need(sha(path/name)==record["sha256"][name],"changed report "+name)
            if mode=="drc":
                need(rc==0,"DRC process failed")
                result=verify.drc_report(path/"report.lyrdb",TOP)
            else:
                need(rc in (0,1,2),"LVS process failed")
                result=verify.lvs_report(path/"report.lvsdb",TOP,list(PORTS))
                if rc==0:
                    need(read(path/"ports.json")=={"completed":True,"top_ports_valid":True},"port check incomplete")
            gates[mode]="PASS" if result["matches"] and rc==0 else "FAIL"
            report[mode]=dict(result,process_exit=rc,deck_sha256=receipt["deck"],
                              effective_sha256=receipt["effective_sha256"],argv=receipt["argv"])
        except (OSError,ValueError,KeyError,RuntimeError) as exc:
            gates[mode]="UNVERIFIED"
            report[mode]=dict(error=str(exc))
    report["gates"]=gates
    return report


def verify_masks(path, data):
    from native_stream import compare_masks
    import gdstk
    from shapely.geometry import Point, box
    native=compare_masks(data, MAP.read_bytes(),path/"native.gds")
    labelled=compare_masks(data, MAP.read_bytes(),path/"input.gds")
    need(native==labelled and labelled["status"]=="MATCHED","GDS and OA masks differ")
    lib=gdstk.read_gds(path/"input.gds")
    top,=lib.top_level()
    labels=top.labels
    need(sum(len(c.labels) for c in lib.cells)==len(labels)==4 and
         {l.text for l in labels}==set(PORTS),"untrusted port labels")
    pins={r["net"]:r for r in data["geometry"] if r["scope"]=="top" and r["purpose"]=="pin"}
    need(set(pins)==set(PORTS), "unexpected pin names")
    for l in labels:
        need((l.layer,l.texttype)==(69,5) and box(*pins[l.text]["bbox"]).contains(Point(l.origin)),
             "label not on its pin")
    return labelled


def device_audit(doc, rows, plan, instances):
    from route import parse_dut, MASTERS
    from schmitt_measure import bounds
    from shapely import box, union_all
    placed={r.fields["id"]:r.fields for r in doc.cell_blocks()[0].by_kind("instance")}
    expected=parse_dut(CIRCUIT)
    source_ids={item[1] for item in expected}
    need(source_ids==set(placed)==set(instances) and len(placed)==len(expected),"changed physical inventory")
    ports={(r["inst"],r["term"]):r["net"] for r in rows if r["kind"]=="pinfig"}
    owners=Counter()
    areas=[]
    for owner,k,typ,pins in expected:
        r=placed[k]
        need(r["master"][1]==MASTERS[typ] and dict(r["connect"])==pins and r["orient"]=="R0"
             and r["at"]==instances[k]["xy"], "misbound instance "+k)
        for term,net in pins.items():
            need(ports[k,term]==net, "wrong saved net "+k+"."+term)
        def mask(l):
            return union_all([box(*bounds(s)) for s in rows if s["inst"]==k and s["kind"]=="shape"
                              and s["layer"]==l and s["purpose"]=="drawing"])
        od,poly = mask("diff"),mask("poly")
        gate=od.intersection(poly)
        x,y,u,v=gate.bounds
        need((u-x,v-y,gate.area)==(500,1000,500000),"wrong channel for "+k)
        areas.append(od.union(poly))
        owners[owner]+=1
    need(len(ports)==72 and plan["source_sha256"]==sha(CIRCUIT),"wrong terminal inventory")
    return dict(owners=dict(sorted(owners.items())),physical_units=len(expected),terminals=len(ports),
                channel_checks=len(areas),functional_um2=union_all(areas).area/1e6,
                sum_um2=sum(a.area for a in areas)/1e6)


def replay():
    need(WORKSPACE, "Archive replay requires LAYOUTBENCH_WORKSPACE. For new GDS use --checks and --receipt-sha.")
    lock=read(LOCK)
    hashes={p.relative_to(ROOT).as_posix():sha(p) for p in trusted_inputs()}
    need(hashes==lock["inputs"],"changed reviewer inputs, freeze a new run separately")
    upstream=Upstream(UP)
    for f in [ANN,UP_TASK/"tests/task/constraints.json",UP_TASK/"tests/tools/eda/verify.py"]:
        upstream.read(f.relative_to(UP).as_posix())
    catalog=verify_catalog(BASE)
    from pipeline import llir
    from measure_routed_area import measure
    from continuity import verify as continuity
    from compare_planned_vias import compare
    from disk_spacing import measure as spacing
    from schmitt_measure import bounds, via_capacity, whitespace, drc_locations, matching, route_metrics, ticks
    from shapely import box, union_all
    reports=verify_physical(EVIDENCE,hashes[(EVIDENCE/"receipt.json").relative_to(ROOT).as_posix()])
    if "UNVERIFIED" in reports["gates"].values():
        return dict(task=TASK,physical=reports,summary=decide(reports["gates"],{},{}),
                    scope="physical checks incomplete")
    from eda.verify import task_contract
    intent=read(ANN)
    contract=task_contract(UP_TASK/"tests/task",TOP)
    need(contract["ports"]==list(PORTS) and intent["task"]==TASK and intent["top"]==TOP,"foreign task")
    g=read(GEOM)
    rows=g["geometry"]
    oa=read(OA/"disk_records/oa_records.json")
    need(oa["difference_count"]==0 and oa["expected_sha256"]==sha(VIEWS/"layout.llir") and
         oa["readback_sha256"]==sha(OA/"disk_records/hierarchy.llir"),"unbound LLIR-C")
    overview=read(OVERVIEW)
    need(sha(GEOM)==overview["source_sha256"]==read(ACK)["geometry_sha256"] and
         sha(DISK/"actual_layout_geometry_overview.png")==sha(EVIDENCE/"actual_layout_geometry_overview.png"),
         "stale preview")
    doc=llir.load(VIEWS/"layout.llir")
    plan=read(VIEWS/"routing_plan.json")
    instances={r["inst"]:r for r in rows if r["kind"]=="instance"}
    shapes=[r for r in rows if r["scope"]=="top" and r["kind"]=="shape" and r["purpose"]=="drawing"]
    devices=device_audit(doc,rows,plan,instances)
    conn=continuity(g,plan)
    masks=verify_masks(EVIDENCE,g)
    via=compare(VIEWS/"layout.llirp",GEOM,ACK)
    gap=spacing(VIEWS/"layout.llirp",GEOM)
    area=measure(VIEWS/"layout.llir",VIEWS/"technology.json",[],[],GEOM,ACK,sky130_layer_map=MAP)
    area.pop("inputs")
    frame=tuple(map(ticks,area["bbox"]))
    need(frame==tuple(map(ticks,reports["gds"]["bbox_um"])),"physical bbox mismatch")
    low=union_all([box(*bounds(r)) for r in rows if r["kind"]=="shape" and r["purpose"]=="drawing"
                   and r["layer"] not in ("via2","met3","via3","met4","via4","met5")])
    inside=tuple(low.bounds)==frame
    edge=[]
    for r in rows:
        if r["kind"]=="shape" and r["scope"]=="top" and r["purpose"]=="pin":
            pin=box(*bounds(r))
            c=union_all([box(*bounds(w)) for w in shapes if w["net"]==r["net"] and w["layer"]==r["layer"]])
            if c.covers(pin) and pin.intersection(box(*frame).boundary).length>0:
                edge.append(r["net"])
    area["class"]=lock["topology_class"]
    area["floor"]=read(POLICY)["topology_classes"][area["class"]]["minimum_utilization"]
    area["margin_pp"]=area["percent"]-area["floor"]*100
    area["u_device"]=devices["functional_um2"]/area["bbox_um2"]
    area["lower_boundary_match"]=inside
    area["edge_pins"]=sorted(edge)
    area["space"]=whitespace(frame,[bounds(r) for r in shapes+list(instances.values())])
    cats,markers=drc_locations(EVIDENCE/"report.lyrdb",instances,shapes)
    need(len(markers)==reports["drc"]["markers"],"missing markers")
    sites=via_capacity(rows,read(VIEWS/"technology.json"),{r.fields["id"]:r.fields for r in doc.cell_blocks()[0].by_kind("via")})
    via["supported_max_sites"]=sum(s["supported"] and s["cuts"]==s["max_fixed_center"] for s in sites)
    via["details"]=sites
    routing=route_metrics(rows,sites)
    groups=matching(rows,instances,shapes,sites,intent)
    power={}
    for n in intent["nets"]["power"]+intent["nets"]["ground"]:
        bands=[r for r in shapes if r["net"]==n and r["layer"]=="met4"]
        power[n]=dict(m2_rows=sum(r["net"]==n and r["llirId"]=="bus."+n for r in shapes),
                      topology="direct_m2_m4_supply",rails=len(bands),
                      m4_width_um=sum(r["width"] for r in bands),required_width_um=6.,
                      via3_cuts=sum(s["cuts"] for s in sites if s["net"]==n and s["layer"]=="via3"),
                      connected_stacks=0)
        need(not bands,"new supply structure requires a new window audit")
    diagnostics={"不可复用空白":q(area["space"]["h"],.01,.10)}
    for group in groups:
        pitch=lock["trial_pitch_um"]
        group["pitch_error"]=max(abs(p/pitch-1) for p in group["pitches_um"])
        group["slot_ratio"]=group["correct_slots"]/group["slots"]
        group["placement_quality"]=placement("ratio",group["correct_slots"],group["slots"],[group["pitch_error"]])
        def metric(p):
            n=lock["branch_scales"]
            return branch(p["max_length_delta_nm"],p["max_width_delta_nm"],p["edits"],p["max_cut_delta"],n)
        group["branch_quality"]=pair_aggregate([metric(p) for p in group["pairs"]])
    diagnostics.update(器件排列=sum(g["placement_quality"] for g in groups)/len(groups),
                       配对支路=sum(g["branch_quality"] for g in groups)/len(groups))
    def passed(ok):
        return "PASS" if ok else "FAIL"
    def geometry(layer, k):
        return union_all([box(*bounds(r)) for r in rows if r["inst"]==k and r["kind"]=="shape"
                          and r["purpose"]=="drawing" and r["layer"]==layer])
    tap_loops=0
    wells=[]
    for k in instances:
        tap=geometry("tap",k)
        well=geometry("nwell",k)
        active=geometry("diff",k)
        if tap.geom_type=="Polygon" and len(tap.interiors)==1:
            from shapely import Polygon
            tap_loops+=int(Polygon(tap.interiors[0]).contains(active))
        if not well.is_empty:
            wells.append(well)
    domains=union_all(wells)
    isolation=dict(loops_around_diff=tap_loops,units=len(instances),
                   nwell_components=len(domains.geoms) if hasattr(domains,"geoms") else int(not domains.is_empty),
                   approved_group_rings=0,groups=len(groups))
    hard=dict(identity="PASS",devices="PASS",connectivity=conn["status"],
              pins=passed(inside and set(edge)==set(PORTS)),area=passed(area["margin_pp"]>=0),
              metal=passed(gap["status"]=="PASS" and reports["drc"]["matches"]),
              cuts="FAIL" if via["status"]!="PASS" or via["supported_max_sites"]!=via["sites"] else "UNVERIFIED",
              visual=overview["visual_review"]["status"],supply=passed(all(r["rails"]==1 for r in power.values())))
    for name in HARD:
        hard.setdefault(name,"UNVERIFIED")
    coverage=dict(project_checks=dict(Counter(hard.values())),visual_items=len(overview["visual_review"]["checklist"]),
                  visual_approved=0,protected_limits=0,critical_limits=0,
                  required_critical=len(intent["nets"]["critical"]),formula_trials=len(diagnostics))
    check=decide(reports["gates"],hard,diagnostics)
    return dict(task=TASK,top=TOP,revision=REV,rule_lock=sha(LOCK),netlist_count=len(catalog["tasks"]),
                summary=check,physical=reports,hard=hard,devices=devices,mask_compare=masks,
                records=oa["expected_records"],continuity=conn,via=via,spacing=gap,area=area,
                coverage=coverage,isolation=isolation,
                drc_categories=cats,markers=markers,groups=groups,routing=routing,power=power,
                issue_geometry=[dict(id=r["llirId"],box=r["bbox"],net=r["net"]) for r in shapes if r["layer"]=="met1"],
                centers={k:r["xy"] for k,r in instances.items()},annotation_sha256=sha(ANN),
                sample_limits=lock["notes"], reference_coverage=dict(legal_area=0,signal_trees=0,
                signal_required=len(intent["nets"]["critical"]),supplies=0,supplies_required=len(power)),
                script_sha256={n:sha(HERE/n) for n in ("review_sky130.py","schmitt_measure.py","scorecard.py",
                    "bridge_review.py","review_view.py","review_template.html","collect_netlists.py","bench.py","评分细则.html","ANALOG_LAYOUT_SCORECARD_SKY130.md")})


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True,help="New output directory")
    p.add_argument("--checks",type=Path,help="New reviewer-controlled Bridge output, physical gates only")
    p.add_argument("--receipt-sha",help="Reviewer-owned digest, not a candidate assertion")
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    try:
        if args.checks:
            need(bool(args.receipt_sha),"supply a trusted receipt hash")
            result=verify_physical(args.checks,args.receipt_sha)
            result={"physical":result,"summary":decide(result["gates"],{},{}),"scope":"GDS, DRC, LVS only"}
        else:
            result=replay()
        if "scope" not in result:
            from review_view import table, checkpoints
            result["metrics"]=table(result)
            result["checkpoints"]=checkpoints(result)
        (args.out/"report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)+"\n",encoding="utf8")
        print(result["summary"])
        if "scope" not in result:
            from review_view import render
            render(result,args.out)
    except Exception as exc:
        (args.out/"error.json").write_text(json.dumps({"status":"UNVERIFIED","score":None,"rankable":False,"reason":str(exc)},ensure_ascii=False),encoding="utf8")
        raise
    return 0 if result["summary"]["rankable"] else 1


if __name__=="__main__":
    sys.exit(main())
