"""Quantify the straight R0 Schmitt fixture in integer 1 nm units. Reject other profiles."""
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import pairwise
import re
from xml.etree import ElementTree as ET

from shapely import box, union_all
from shapely.affinity import translate
from shapely.geometry import LineString

from scorecard import check, edit_distance


def ticks(x):
    t = Decimal(str(x))*1000
    check(t.is_finite() and t == t.to_integral_value(), "not an integer DBU")
    return int(t)


def bounds(r):
    return tuple(map(ticks,r["bbox"]))


def um(area):
    return round(area/1e6,6)


def intervals(pairs):
    """Indexed union, also used for common route segments and parallel exposure."""
    merged = []
    for a,b in sorted(pairs):
        check(a<=b, "negative run")
        if not merged or a>merged[-1][1]:
            merged.append([a,b])
        else:
            merged[-1][1] = max(b,merged[-1][1])
    return merged


def run_length(pairs):
    return sum(b-a for a,b in intervals(pairs))


def via_capacity(rows, tech, via_records):
    """Fixed center, fixed type, same-net coverage of BOTH sides. No auto pads."""
    from planned_via import resolve
    from preroute_widths import array_faces
    material = defaultdict(list)
    sites = {}
    native_nets = {(r["inst"],r["term"]):r["net"] for r in rows if r["kind"]=="pinfig"}
    for r in rows:
        if r["kind"]=="shape" and r["purpose"]=="drawing" and r.get("viaParentRowId") is None:
            if r["layer"] in ("li1","met1","met2","met3") and r["net"]:
                net = r["net"] if r["scope"]=="top" else native_nets[r["inst"],r["net"]]
                material[net,r["layer"]].append(box(*bounds(r)))
        if r["kind"]=="via":
            key = r["net"],r["layer"],tuple(r["xy"])
            check(key not in sites, "overlapping via site")
            sites[key] = r
    carriers = {k:union_all(v) for k,v in material.items()}
    detail = []
    for (net,layer,xy),r in sites.items():
        at = tuple(map(ticks,xy))
        params = dict(via_records[r["llirId"]]["params"])
        nr,nc = params["cutRows"],params["cutColumns"]
        d=resolve(tech,r["viaDef"],nr,nc)[0]
        def fits(y,x):
            for side,face in zip(("lower","upper"),array_faces(d,y,x)):
                l = d[side+"_layer"]
                w,h=map(ticks,face)
                check(w%2==h%2==0, "half DBU via")
                rect=box(at[0]-w//2,at[1]-h//2,at[0]+w//2,at[1]+h//2)
                if (net,l) not in carriers or not carriers[net,l].covers(rect):
                    return False
            return True
        best=0
        y=1
        while fits(y,1):
            x=1
            while fits(y,x):
                best=max(best,x*y)
                x+=1
            y+=1
        detail.append(dict(id=r["llirId"],net=net,layer=layer,at=xy,cuts=nr*nc,
                           supported=fits(nr,nc),max_fixed_center=best))
    return detail


def whitespace(frame, rectangles, width=3000, height=4000):
    """Four entry sides, translation only. Require positive configuration-space clearance."""
    check(width>0 and height>0, "probe must be positive")
    x,y,u,v = frame
    check(u>x and v>y, "invalid frame")
    whole = box(*frame)
    free = whole.difference(union_all([box(*b) for b in rectangles]))
    if u-x<=width or v-y<=height:
        return dict(free=um(free.area),reachable=0,h=free.area/whole.area,unusable=um(free.area),
                    probe_um=[width/1000,height/1000])
    domain = box(x,y,u-width,v-height)
    banned = union_all([box(a-width,b-height,c,d) for a,b,c,d in rectangles])
    available=domain.difference(banned)
    polygons = list(available.geoms) if hasattr(available,"geoms") else [available]
    covered=[]
    for poly in polygons:
        if poly.is_empty or poly.area==0 or poly.intersection(domain.boundary).length==0:
            continue
        # Exact rectangular Minkowski expansion of a rectilinear component.
        covered.append(poly)
        for ring in (poly.exterior,*poly.interiors):
            for (x1,y1),(x2,y2) in pairwise(ring.coords):
                covered.append(box(min(x1,x2),min(y1,y2),max(x1,x2)+width,max(y1,y2)+height))
    reused=free.intersection(union_all(covered)).area
    return dict(free=um(free.area),reachable=um(reused),unusable=um(free.area-reused),
                h=(free.area-reused)/whole.area,probe_um=[width/1000,height/1000])


def drc_locations(path, instances, shapes):
    root=ET.parse(path)
    categories={c.findtext("name"):c.findtext("description") for c in root.findall(".//categories/category")}
    metals={r["llirId"]:box(*bounds(r)) for r in shapes if r["layer"]=="met1"}
    result=[]
    for item in root.findall("./items/item"):
        rule=item.findtext("category").strip("'")
        rec=dict(rule=rule,cell=item.findtext("cell"),location=item.findtext("values/value"))
        if rule=="MR_met1.SP.1":
            check("0.14um" in categories[rule] and rec["location"].startswith("edge-pair:"),"changed DRC convention")
            x,y,u,v,a,b,c,d=map(ticks,re.findall(r"-?\d+(?:\.\d+)?",rec["location"]))
            edges = (LineString([(x,y),(u,v)]),LineString([(a,b),(c,d)]))
            gap = edges[0].distance(edges[1])
            hits=sorted(k for k,m in metals.items() if any(m.intersection(e).length>0 for e in edges))
            loc = (x+u+a+c)/4, (y+v+b+d)/4
            owners=[k for k,r in instances.items() if box(*bounds(r)).covers(box(x,y,a,b))]
            check(len(owners)==1 and len(hits)==2,"ambiguous DRC marker")
            rec.update(required_um=.14,gap_um=gap/1000,margin_um=(gap-140)/1000,
                       instance=owners[0],carriers=hits,center_um=[z/1000 for z in loc],
                       edges_um=[[x/1000,y/1000,u/1000,v/1000],[a/1000,b/1000,c/1000,d/1000]])
        result.append(rec)
    return len(categories),sorted(result,key=lambda r:(r.get("gap_um",0),r.get("center_um",[])))


def route_metrics(rows, sites):
    """In this fixture only top M1 is normalization. All explicit M2/M3 carriers are paths."""
    anchors=defaultdict(list)
    routes=defaultdict(lambda: defaultdict(list))
    counts=defaultdict(Counter)
    extensions=[]
    widths={}
    for r in rows:
        if r["kind"]!="shape":
            continue
        if r["layer"] in ("met2","met3") and (r.get("viaParentRowId") is not None or
                (r["scope"]=="top" and r["purpose"]=="pin")):
            anchors[r["net"],r["layer"]].append((r["llirId"],bounds(r)))
    for r in rows:
        if r["kind"]!="shape" or r["scope"]!="top" or r["purpose"]!="drawing":
            continue
        net,l = r["net"],r["layer"]
        info=counts[net]
        info["carriers"]+=1
        if l=="met1":
            check(r["objType"]=="rect" and r["llirId"].endswith(".M1"),"unexpected M1 route")
            info["local_rects"]+=1
            continue
        check(l in ("met2","met3") and r["objType"]=="path" and len(r["points"])==2 and
              r["pathStyle"]=="truncateExtend","unsupported route")
        x,y,u,v=bounds(r)
        half=ticks(r["width"])/2
        (a,b),(c,d)=[list(map(ticks,p)) for p in r["points"]]
        axis=0 if l=="met2" else 1
        check((b==d and a!=c) if axis==0 else (a==c and b!=d),"wrong direction")
        check((v-y if axis==0 else u-x)==2*half and (2*half)%100==0,"width mismatch")
        lo,hi,fixed=(x,u,b) if axis==0 else (y,v,a)
        key=(l,fixed)
        check(key not in widths or widths[key]==half,"mixed collinear width")
        widths[key]=half
        routes[net][key].append((lo,hi))
        info["paths"]+=1
        info["drawn_dbu"]+=hi-lo
        touching=[(k,z) for k,z in anchors[net,l] if min(u,z[2])>max(x,z[0]) and min(v,z[3])>max(y,z[1])]
        if touching:
            low=min(z[axis] for k,z in touching)
            high=max(z[axis+2] for k,z in touching)
            excess=[max(0,low-lo),max(0,hi-high)]
            if sum(excess):
                extensions.append(dict(net=net,id=r["llirId"],layer=l,excess_nm=excess,
                                       anchor_ids=sorted(k for k,_ in touching)))
        else:
            extensions.append(dict(net=net,id=r["llirId"],layer=l,unanchored=True,excess_nm=[hi-lo,0]))
    for s in sites:
        info=counts[s["net"]]
        info["via_sites"]+=1
        info["cuts"]+=s["cuts"]
    nets = {}
    for net,lines in sorted(routes.items()):
        info=counts[net]
        for l in ("met2","met3"):
            info[l+"_um"]=sum(run_length(v) for (k,_),v in lines.items() if k==l)/1000
        info["length_um"]=round(info["met2_um"]+info["met3_um"],6)
        info["duplicate_um"]=round(info.pop("drawn_dbu")/1000-info["length_um"],6)
        info["turns"]=0  # No same-layer turn on either unidirectional metal.
        info["overhang_nm"]=sum(sum(r["excess_nm"]) for r in extensions if r["net"]==net)
        info["flagged_paths"]=sum(r["net"]==net for r in extensions)
        nets[net]=dict(info)
    exposed=[]
    for key,parts in routes["in"].items():
        l,t=key
        for other in ("m","out"):
            for key2,theirs in routes[other].items():
                m,s=key2
                gap=abs(t-s)-widths[key]-widths[key2]
                if l!=m or gap>1000:
                    continue
                for a,b in intervals(parts):
                    for u,v in intervals(theirs):
                        if min(b,v)>max(a,u):
                            exposed.append((l,t,max(a,u),min(b,v)))
    spans=defaultdict(list)
    for l,t,a,b in exposed:
        spans[l,t].append((a,b))
    lengths=[b-a for p in spans.values() for a,b in intervals(p)]
    return dict(nets=nets,overhangs=extensions,edge_gap_um=1,parallel_um=sum(lengths)/1000,
                longest_parallel_um=max(lengths,default=0)/1000)


def matching(rows, instances, shapes, sites, intent):
    """Diagnostic 2:1 populations. A occurrences map in pairs to B in frozen index order."""
    cuts={s["id"]:s["cuts"] for s in sites}
    wires={r["llirId"]:r for r in shapes}
    def center(k):
        return tuple(map(ticks,instances[k]["xy"]))
    metals=defaultdict(list)
    rings=defaultdict(list)
    for r in rows:
        if r["kind"]!="shape" or r["purpose"]!="drawing":
            continue
        if r["layer"] in ("li1","met1","met2","met3"):
            metals[r["layer"]].append(box(*bounds(r)))
        if r["layer"]=="tap":
            rings[r["inst"]].append(box(*bounds(r)))
    metals={k:union_all(p) for k,p in metals.items()}
    def ring(k):
        m=union_all(rings[k])
        check(m.geom_type=="Polygon" and len(m.interiors)==1,"tap envelope not closed")
        x,y=center(k)
        a,b,c,d=m.interiors[0].bounds
        return x-a,y-b,c-x,d-y
    def environment(k):
        x,y=center(k)
        return [translate(m.intersection(box(x-1500,y-2000,x+1500,y+2000)),-x,-y) for m in metals.values()]
    def leg(k):
        layers=[]
        for l in ("M2","M3"):
            w=wires[k+".D."+l]
            x,y,u,v=bounds(w)
            layers.append((u-x if l=="M2" else v-y,ticks(w["width"])))
        return layers,[(suffix,cuts[k+".D."+suffix]) for suffix in ("12","23","BUS23")]
    result=[]
    for g in intent["matched_groups"]:
        a,b=g["devices"]
        units=lambda name: sorted((k for k in instances if k.rsplit("_",1)[0]==name),key=center)
        A,B=units(a),units(b)
        check(len(A)==2*len(B)>0 and len({center(k)[1] for k in A+B})==1,"unexpected group")
        order=sorted(A+B,key=center)
        pattern="".join("A" if k in A else "B" for k in order)
        target="ABA"*len(B)
        pairs=[]
        for i,k in enumerate(A):
            j=B[i//2]
            p,t=leg(k)
            s,u=leg(j)
            pairs.append(dict(members=[k,j],
                max_ring_delta_nm=max(abs(x-y) for x,y in zip(ring(k),ring(j))),
                xor_by_layer={l:round(x.symmetric_difference(y).area/12000000,9)
                              for l,x,y in zip(metals,environment(k),environment(j))},
                max_length_delta_nm=max(abs(x[0]-y[0]) for x,y in zip(p,s)),
                max_width_delta_nm=max(abs(x[1]-y[1]) for x,y in zip(p,s)),
                edits=edit_distance([x[0] for x in t],[x[0] for x in u]),
                max_cut_delta=max(abs(x[1]-y[1]) for x,y in zip(t,u))))
        result.append(dict(name=g["name"],owners=g["devices"],pattern=pattern,template=target,
            correct_slots=sum(x==y for x,y in zip(pattern,target)),slots=len(order),
            centers_um=[center(k)[0]/1000 for k in order],
            pitches_um=[(center(y)[0]-center(x)[0])/1000 for x,y in pairwise(order)],pairs=pairs))
    return result
