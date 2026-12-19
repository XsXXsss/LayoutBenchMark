"""SKY130 v0.6. Arithmetic only. Inputs belong to the trusted reviewer, never to a submission."""
import math
from statistics import fmean

CATEGORIES = {
    "布局": {"模块面积": 20, "不可复用空白": 5},
    "匹配": {"器件排列": 10, "周边环境": 8, "配对支路": 7},
    "信号走线": {"绕行长度": 18, "换层与转弯": 9, "接头质量": 8},
    "供电": {"供电覆盖": 9, "最弱供电接口": 6},
}
WEIGHTS = {name: points for items in CATEGORIES.values() for name, points in items.items()}
# Physical verification and post-layout simulation are mandatory, unweighted
# prerequisites. Only the reviewer may attest postsim after checking the PEX
# netlist against this GDS and all required analyses against the frozen limits.
GATES = ("gds", "drc", "lvs", "postsim")
HARD = ("identity", "devices", "connectivity", "pins", "isolation", "matching",
        "area", "metal", "cuts", "supply", "critical", "visual", "nonregression")
VERSION = "sky130-layout-review/0.6"


def check(ok, why):
    if not ok:
        raise ValueError(why)


def number(x):
    check(type(x) in (int, float) and math.isfinite(x) and x >= 0, "invalid measurement")
    return x


def quality(x):
    check(number(x) <= 1, "quality out of range")
    return x


def q(e, a, b):
    check(number(a) < number(b), "invalid interval")
    return max(0., min(1., (b - number(e)) / (b - a)))


def ratio(x, target):
    check(number(target) > 0, "missing positive target")
    return min(1., number(x)/target)


def area(a, ref):
    """Smaller footprints score higher up to the reference. Sort exact DBU area again on saturation."""
    check(number(ref)>0, "empty reference")
    return ratio(ref,a)


def pair_aggregate(values):
    check(bool(values), "no applicable pairs")
    return .7 * fmean(map(quality,values)) + .3 * min(values)


def placement(kind, matched_slots, required_slots, deviations):
    """Dimensionless per-axis centroid or per-gap pitch errors, from the frozen slot model."""
    check(kind in ("centroid", "ratio") and bool(deviations), "unknown or empty group")
    check(type(matched_slots) is int and type(required_slots) is int
          and required_slots > 0 and 0 <= matched_slots <= required_slots, "wrong slot count")
    return matched_slots/required_slots * q(max(map(number, deviations)), .01, .25 if kind=="centroid" else .15)


def environment(pairs,expected_ids):
    """Dummy-edge, well/ring and per-role mask errors on the very same physical pairs."""
    check(bool(expected_ids) and set(pairs)==set(expected_ids),"wrong matching population")
    def merged(f):
        return pair_aggregate([f(p) for p in pairs.values()])
    return (2*merged(lambda p:quality(p["dummy_fraction"]))+
            3*merged(lambda p:q(max(map(number,p["ring_errors"])),.02,.25))+
            3*merged(lambda p:q(max(map(quality,p["xor_errors"])),.02,.20)))/8


def routing_aggregate(observed, references, critical):
    check(bool(references) and set(observed)==set(references) and
          set(critical)<=set(references),"changed signal inventory")
    weights={k:(2 if k in critical else 1) for k in references}
    scores={k:routing(**obs,ref=references[k]) for k,obs in observed.items()}
    return {part:math.fsum(v[part]*weights[n] for n,v in scores.items())/sum(weights.values())
            for part in ("绕行长度","换层与转弯","接头质量")}


def edit_distance(a,b):
    row = list(range(len(b)+1))
    for i,x in enumerate(a,1):
        nxt = [i]
        for j,y in enumerate(b,1):
            nxt.append(min(row[j]+1,nxt[j-1]+1,row[j-1]+(x!=y)))
        row = nxt
    return row[-1]


def branch(dx, dw, edits, cut_delta, normalizer):
    """All deltas are absolute, taken over corresponding, frozen intervals."""
    for v in (edits,cut_delta):
        check(type(v) is int and v>=0,"invalid via mismatch")
    err = []
    for k,v in (("length",dx),("width",dw),("steps",edits),("cuts",cut_delta)):
        base = normalizer[k]
        check(number(base)>0,"empty branch scale")
        err.append(number(v)/base)
    return (3*q(err[0],.05,.25)+2*q(err[1],0,.2)+q(err[2],0,1)+q(err[3],0,1))/7


def routing(length, sites, turns, defects, ref):
    """One joint feasible tree for L, N, B and J. Absolute cap is common across placements."""
    for v in (sites,turns,defects,ref["sites"],ref["turns"],ref["joints"]):
        check(type(v) is int and v>=0,"invalid count")
    def excess(value,target):
        check(number(target)>0,"zero tree length")
        return q(max(0,number(value)/target-1),.05,.30)
    def count(n,r):
        return q(max(0,n-r)/max(1,r),0,1)
    return {"绕行长度":(2*excess(length,ref["length"])+excess(length,ref["absolute"]))/3,
            "换层与转弯":(5*count(sites,ref["sites"])+4*count(turns,ref["turns"]))/9,
            "接头质量":max(0.,1-defects/max(1,ref["joints"]))}


def supply(coverage, cuts, ref):
    """Worst parallel interface. Keys include domain, load, layer pair and cut type."""
    expected = ref["coverage"]
    check(bool(expected) and set(coverage)==set(expected),"wrong supply domain inventory")
    check(bool(ref["cuts"]) and set(cuts)==set(ref["cuts"]),"wrong interface inventory")
    scores = []
    for domain, targets in expected.items():
        obs=coverage[domain]
        check(bool(targets) and set(obs)==set(targets), "wrong supply sections")
        scores.append(fmean(ratio(obs[k],v) for k,v in targets.items()))
    for v in list(cuts.values()) + list(ref["cuts"].values()):
        check(type(v) is int and v>=0, "invalid cut count")
    return {"供电覆盖":fmean(scores),"最弱供电接口":min(ratio(cuts[k],v) for k,v in ref["cuts"].items())}


def regressions(observed, limits):
    """Frozen adverse directions and tolerances. Missing a comparison never means no loss."""
    check(bool(limits) and set(observed)==set(limits),"protection set changed")
    worse = []
    for k,(bound,tolerance,direction) in limits.items():
        check(direction in ("min","max"), "unknown direction")
        delta=number(observed[k])-number(bound)
        if delta*(1 if direction=="max" else -1)>number(tolerance):
            worse.append(k)
    return sorted(worse)


def decide(gates, project, components, *, inactive=()):
    """Inactive items are a task-level policy, never inferred from missing measurements."""
    excluded = set(inactive)
    check(excluded <= WEIGHTS.keys() and not excluded.intersection(components), "invalid exclusions")
    check(not (components.keys()-WEIGHTS.keys()),"unknown indicator")
    check(not gates.keys()-set(GATES) and not project.keys()-set(HARD),"unknown gate")
    pending = [k for k in GATES if gates.get(k) not in ("PASS","FAIL")]
    failures = [k for k in GATES if gates.get(k)=="FAIL"]
    rejected = [k for k in HARD if project.get(k)=="FAIL"]
    unknown = [k for k in HARD if project.get(k) not in ("PASS","FAIL")]
    missing = [k for k in WEIGHTS if k not in excluded and k not in components]
    points = {}
    maximum = 0
    for keys in CATEGORIES.values():
        total = sum(WEIGHTS[k] for k in keys)
        active = sum(WEIGHTS[k] for k in keys if k not in excluded)
        if active:
            maximum += total
            for k in keys:
                if k in components:
                    points[k] = quality(components[k])*WEIGHTS[k]*total/active
    if failures:
        status,score="FAIL",0
    elif pending:
        status,score="UNVERIFIED",None
    elif rejected:
        status,score="PROJECT_FAIL",None
    elif unknown or missing or not maximum:
        status,score="UNVERIFIED",None
    else:
        status,score="PASS",math.fsum(points.values())
    categories = {group: math.fsum(points[k] for k in items if k not in excluded)
                  for group,items in CATEGORIES.items() if items.keys()-excluded} if status=="PASS" else {}
    return dict(version=VERSION,status=status,score=score,rankable=status=="PASS",maximum=maximum,
                category_points=categories,
                rejected=failures+rejected,unknown=pending+unknown,missing=missing,
                inactive=sorted(excluded),diagnostic_points=points)


def protection_vector(measured):
    """Read protected values from the scoring inputs. A second copy could conceal a loss."""
    values, directions = {}, {}
    def add(value, direction, *parts):
        key = "/".join(str(x).replace("~", "~0").replace("/", "~1") for x in parts)
        check(key not in values, "duplicate guard key")
        values[key], directions[key] = number(value), direction
    add(measured["area"],"max","area")
    add(measured["h"],"max","whitespace")
    add(math.fsum(number(x["length"]) for x in measured["signals"].values()),"max","total_length")
    for net, x in measured["signals"].items():
        for f in ("length","defects"):
            add(x[f],"max","signal",net,f)
    for net, x in measured["critical_geometry"].items():
        for f in ("parallel","longest"):
            add(x[f],"max","signal",net,f)
        for f in ("spacing_margin","width_margin"):
            add(x[f],"min","signal",net,f)
    for group, g in measured["groups"].items():
        add(g["matched"],"min","matched",group)
        for slot, x in g["deviations"].items():
            add(x,"max","placement",group,slot)
        for k, env in g["environment"].items():
            add(env["dummy_fraction"],"min","dummy",group,k)
            for f in ("ring_errors","xor_errors"):
                for i, x in enumerate(env[f]):
                    add(x,"max","environment",group,k,f,i)
        for k, row in g["branches"].items():
            for f in ("dx","dw","edits","cut_delta"):
                add(row[f],"max","branch",group,k,f)
    for k, x in measured["power"]["cuts"].items():
        add(x,"min","cuts",k)
    for k, row in measured["power"]["coverage"].items():
        for section, x in row.items():
            add(x,"min","supply",k,section)
    return values, directions


def evaluate(gates, project, measurements, reference):
    """Full ten-item profile. Use only after trusted extraction and reference validation.

    'project' supplies the other hard checks. Recompute the loss veto here.
    Missing data never authorizes a rank or replaces an already established failure.
    """
    hard = dict(project)
    hard.pop("nonregression", None)
    scores, losses = {}, []
    try:
        check(set(measurements["critical_geometry"])==set(reference["critical"]), "missing critical net")
        values, directions=protection_vector(measurements)
        check(all(direction==reference["limits"][k][2] for k,direction in directions.items()),
              "inverted guard")
        losses = regressions(values, reference["limits"])
        hard["nonregression"] = "FAIL" if losses else "PASS"
        scores["模块面积"] = area(measurements["area"], reference["area"])
        scores["不可复用空白"] = q(quality(measurements["h"]), .01, .10)
        groups, expected = measurements["groups"], reference["groups"]
        check(bool(expected) and set(groups)==set(expected), "wrong group inventory")
        m1, m2, m3 = [], [], []
        for gid, rule in expected.items():
            g = groups[gid]
            check(set(g["deviations"])==set(rule["locations"]), "missing pitch/axis")
            m1.append(placement(rule["kind"], g["matched"], rule["slots"],
                                list(g["deviations"].values())))
            pairs = rule["pairs"]
            m2.append(environment(g["environment"], pairs))
            check(set(g["branches"])==set(pairs), "wrong branch inventory")
            m3.append(pair_aggregate([branch(**g["branches"][k],normalizer=norm)
                                      for k,norm in pairs.items()]))
        scores.update(器件排列=fmean(m1), 周边环境=fmean(m2), 配对支路=fmean(m3))
        scores.update(routing_aggregate(measurements["signals"],reference["trees"],reference["critical"]))
        scores.update(supply(**measurements["power"],ref=reference["power"]))
    except (KeyError, ValueError, TypeError, ArithmeticError) as exc:
        result = decide(gates, hard, {})
        result["measurement_error"] = str(exc)
    else:
        result = decide(gates, hard, scores)
    result["regressions"] = losses
    return result
