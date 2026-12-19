"""Build a self-contained, offline review. No client-supplied claims affect the result."""
import base64
import json
from bench import DATA, HERE
from collect_netlists import BASE
from scorecard import CATEGORIES, WEIGHTS


def encoded(p):
    return base64.b64encode(p.read_bytes()).decode("ascii")


def checkpoints(r):
    """Keep quantitative evidence and the unproved part of each veto together."""
    c, a, d, v = r["continuity"], r["area"], r["devices"], r["via"]
    iso, cv = r["isolation"], r["coverage"]
    rows=[]
    def item(k, label, measured, rule):
        rows.append(dict(id=k,label=label,value=measured,criterion=rule,status=r["hard"][k]))
    item("identity","输入一致性",f'{len(r["mask_compare"]["by_stream"])} 组层号与数据类型一致',
         "同一份 GDS、OA、LLIR 和网表，逐层异或为零")
    item("devices","器件",f'{d["channel_checks"]} / 18 个沟道，{len(d["owners"])} / 8 个原理图实例',
         "倍率、尺寸、型号、方向与端子全对")
    item("connectivity","物理连接",f'{c["qualified_native_terminals"]} / 72 端子，{len(c["net_components"])} / 5 网',
         "各网恰好一个独立分量，端子与孔完整")
    item("pins","外部端口",f'{len(a["edge_pins"])} / 4 个端口接到边缘',
         "真实导体覆盖，低层与最终边界一致")
    item("isolation","隔离",f'{iso["loops_around_diff"]} 个单管环，{iso["nwell_components"]} 个独立 NWell',
         f'经核准的组级环证据 {iso["approved_group_rings"]} / {iso["groups"]} 组')
    item("matching","匹配约束",f'{sum(g["correct_slots"] for g in r["groups"])} / {sum(g["slots"] for g in r["groups"])} 试算位置',
         "上游规定交指，具体许可排列和容差尚未冻结")
    item("area","利用率",f'{a["percent"]:.3f}%　裕量 {a["margin_pp"]:.3f} 个百分点',
         f'分离域最低 {100*a["floor"]:.0f}%')
    item("metal","金属",f'{r["physical"]["drc"]["markers"]} 处第一层金属违规',
         f'第二、三层的 {r["spacing"]["different_net_pairs"]} 对异网检查未涵盖第一层')
    item("cuts","过孔",f'{v["matching_cuts"]} 个孔，固定中心时 {v["supported_max_sites"]}/{v["sites"]} 处打满',
         "缺全窗口、等效孔型与可移动位置的最优性证明")
    item("supply","供电",f'{sum(n["rails"] for n in r["power"].values())} / {len(r["power"])} 条第四层供电带',
         "电源与地各一条，并有完整的跨层过孔")
    item("critical","关键网",f'{r["routing"]["parallel_um"]:.3f} µm 暴露，最长 {r["routing"]["longest_parallel_um"]:.3f} µm',
         f'已冻结限值 {cv["critical_limits"]} / {cv["required_critical"]} 网')
    item("visual","视觉检查",f'{cv["visual_approved"]} / {cv["visual_items"]} 项确认',
         "须由本次 OA 来源清单给出 PASS")
    item("nonregression","质量回退",f'{cv["protected_limits"]} 项独立基准限值',
         "缺少已验收对照版，无法证明关键指标无退化")
    return rows


def table(r):
    a=r["area"]
    w=a["space"]
    groups=r["groups"]
    pairs=[p for g in groups for p in g["pairs"]]
    routing=r["routing"]["nets"]
    signals=[routing[n] for n in ("in","m","out")]
    power=r["power"]
    diagnostics=r["summary"]["diagnostic_points"]
    category={name:group for group,items in CATEGORIES.items() for name in items}

    def item(name,measured,rule,reason):
        return dict(id=name,label=name,category=category[name],weight=WEIGHTS[name],
                    value=measured,rule=rule,diagnostic=diagnostics.get(name),note=reason)

    return [
        item("模块面积",f'{a["bbox_um2"]:,.3f} µm²，功能覆盖率 {100*a["u_device"]:.3f}%',
             "20 × 参考面积 ÷ 实测面积，最高 20 分。","缺独立合格的参考版图。"),
        item("不可复用空白",f'{w["unusable"]:.3f} µm²，占 {100*w["h"]:.2f}%',
             "不超过 1% 得满分，达到 10% 得 0 分。",
             f'试用 3 × 4 µm 矩形。自由区 {w["free"]:.3f} µm²，可达 {w["reachable"]:.3f} µm²。'),
        item("器件排列","，".join(f'{g["correct_slots"]}/{g["slots"]} 个位置符合，节距最大偏差 {g["pitch_error"]:.0%}' for g in groups),
             "逐组计算 10 × 位置符合率 × 节距误差得分率。",
             "试用 5.2 µm 节距与交指排列，按两组平均。"),
        item("周边环境",f'{len(pairs)} 对，接触环最大距离差 {max(p["max_ring_delta_nm"] for p in pairs):g} nm，金属差异最大占比 {max(max(p["xor_by_layer"].values()) for p in pairs):.2%}',
             "边界假管 2 分，保护环与井 3 分，邻近金属 3 分。","已测局部窗口。缺组级保护环、井和假管核准记录。"),
        item("配对支路",f'{len(pairs)} 对，最大长度差 {max(p["max_length_delta_nm"] for p in pairs)} nm，最大宽度差 {max(p["max_width_delta_nm"] for p in pairs)} nm',
             "长度 3 分，宽度 2 分，换层顺序和孔数各 1 分。","仅测漏极到公共线 m 的区段和各级过孔。"),
        item("绕行长度",f'3 条关键信号共 {sum(s["length_um"] for s in signals):.3f} µm',
             "当前摆放下的合法走法占 12 分，同题基准占 6 分。","3 条信号均缺合法参考走线。"),
        item("换层与转弯",f'{sum(s["via_sites"] for s in signals)} 处换层，{sum(s["turns"] for s in signals)} 个同层转弯',
             "换层 5 分，转弯 4 分，按各自多余率扣分。","缺参考走线上的换层数与转弯数。"),
        item("接头质量",f'{sum(s["flagged_paths"] for s in signals)} 条信号线待核，末端合计超出 {sum(s["overhang_nm"] for s in signals)/1000:.3f} µm',
             "按缺陷位置数占参考接头数的比例扣分。","待确认末端用途与参考接头数。超出量不直接计为缺陷。"),
        item("供电覆盖",f'第四层供电带 {sum(s["rails"] for s in power.values())}/{len(power)} 条，实测净宽 {sum(s["m4_width_um"] for s in power.values()):g} µm',
             "直连方案按负载截面的净宽达标率计分。","本例每条至少 6.0 µm，两条均缺失。"),
        item("最弱供电接口",f'{sum(s["connected_stacks"] for s in power.values())}/{len(power)} 条供电网接至第四层',
             "6 × 所有接口中最低的有效孔数达标率。","第三层至第四层没有过孔，缺合格接口参考。")
    ]


def render(r, out):
    cases=json.loads((BASE/"catalog.json").read_bytes())["tasks"]
    for task in cases:
        for f in task["files"].values():
            f["bytes"]=encoded(BASE/f["path"])
    data=dict(report=r,cases=cases,weights=WEIGHTS,
              handbook=(HERE/"评分细则.html").read_text(encoding="utf-8"),
              preview=encoded(DATA/"schmitt/evidence/actual_layout_geometry_overview.png"))
    stock=(HERE/"review_template.html").read_text(encoding="utf8")
    raw=json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False).replace("<",r"\u003c")
    (out/"index.html").write_text(stock.replace("__DATA__",raw),encoding="utf8")
