"""Generate the self-contained rulebook from the Markdown used in reviews.

Run with Python and the Markdown package. Use Chrome's print command at 100% for A4.
"""
from pathlib import Path
import re

from markdown import markdown

from scorecard import CATEGORIES, WEIGHTS, VERSION

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "ANALOG_LAYOUT_SCORECARD_SKY130.md"
TARGET = HERE / "评分细则.html"
LAYOUT = [
    ("总表", "100", [[12,22,10,56], [62,26,12]]),
    ("验收", "", [[18,44,38], [21,79]]),
    ("布局", "25", [[25,25,25,25],[37,42,21]]),
    ("匹配", "25", [[18,53,15,14],[18,9,54,19],[18,9,54,19]]),
    ("信号走线", "35", [[33,10,57],[19,21,18,31,11]]),
    ("供电", "15", [[19,46,35],[34,23,23,20]]),
    ("防止刷分", "", [[24,76],[36,64]]),
    ("工艺口径", "", [[22,78],[23,77]]),
    ("评审接口", "", [[25,39,36],[28,72]]),
]
STYLE = """
:root{--ink:#132f40;--txt:#284351;--muted:#566f7c;--line:#d6e3e6;--accent:#007168;--faint:#e9f5f2}
*{box-sizing:border-box}
html{scroll-padding-top:76px}
body{margin:0;color:var(--txt);font:14px/1.63 "Segoe UI","Microsoft YaHei","Noto Sans SC",sans-serif;
  background:#e9eff2;font-variant-numeric:tabular-nums;-webkit-print-color-adjust:exact;print-color-adjust:exact}
nav{display:flex;align-items:center;justify-content:center;gap:1.15em;background:var(--ink);position:sticky;top:0;z-index:3;
  padding:11px 15px;box-shadow:0 2px 7px #0b253516}
nav a{color:#daebef;padding:6px 1px 4px;font-size:14px;text-decoration:none;white-space:nowrap;border-bottom:2px solid transparent}
nav a:hover,nav a.on{color:#78f1d1;border-color:#78f1d1}
nav button{font:inherit;font-size:13px;white-space:nowrap;padding:6px 12px;border:0;border-radius:4px;color:#0a4945;background:#bcf2e3;cursor:pointer}
main{padding:1px 0 30px}
article{width:210mm;min-height:296.6mm;padding:10mm 15mm 9.8mm;margin:6mm auto;background:#fff;
 display:flex;flex-direction:column;box-shadow:0 3px 22px #1b394617}
.mast,footer,.hero,.banner{display:flex;align-items:center;justify-content:space-between}
.mast,footer{font-size:12px;letter-spacing:.4px;color:var(--muted)}
.mast{border-bottom:1px solid #b1c7cb;padding-bottom:11px;line-height:20px}
.brand{display:flex;align-items:center;gap:10px;color:var(--ink);font-weight:700}
.sigil{width:15px;height:15px;display:inline-block;background:#fff;border:2px solid var(--accent);margin:0 4px 4px 0;box-shadow:4px 4px 0 -1px #fff,4px 4px 0 1px var(--accent)}
footer{margin-top:auto;border-top:1px solid #c9d9de;padding-top:9px}
footer strong{font-size:13px;color:var(--ink);font-variant-numeric:tabular-nums}
.hero{margin:20px 0 9px;min-height:42px}
h1,h2,h3,p,blockquote{margin:0}
h1,h2{font-size:29px;line-height:1.35;letter-spacing:.45px;font-weight:700;color:var(--ink)}
h3{font-size:17px;line-height:1.5;color:var(--ink);margin:20px 0 8px;display:flex;align-items:center;gap:10px;break-after:avoid}
h3:before{content:"";display:block;width:4px;height:17px;background:var(--accent)}
strong{color:var(--ink);font-weight:700}
header b{font-size:15px;letter-spacing:0;font-weight:600;margin-left:5px}
.points{font-size:33px;line-height:1.2;font-weight:700;color:var(--accent);white-space:nowrap}
.points.bad{color:#ad3d31}
.value{font-size:14px;font-weight:600;color:var(--accent);margin-left:auto}
article a{color:#026a65;text-decoration:none;border-bottom:1px solid #b7d7d2}
article a:hover{background:#def4ed}
.lead{color:#4b6776;font-size:14px;line-height:1.7;margin:0 0 12px}
.content{padding:0 0 16px}
.content>p{margin:9px 0}
.content>p:first-child{margin-top:0}
.content>h3:first-child{margin-top:16px}
table{width:100%;table-layout:fixed;border-spacing:0;border-collapse:collapse;margin:8px 0 11px}
tr,blockquote{break-inside:avoid}
th,td{padding:8px 10px;line-height:1.54;text-align:left;font-size:13.4px;vertical-align:middle;border-bottom:1px solid #d9e4e7}
th{background:#eaf0f3;color:#2d5263;font-weight:600;line-height:1.4}
td:first-child{font-weight:600;color:#163b4a}
tr:nth-child(even) td{background:#f8fafb}
th.num,td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
td.num:last-child{font-weight:600;color:var(--accent)}
blockquote{background:var(--faint);border-left:3px solid #199485;padding:12px 15px;font-size:13.6px;line-height:1.68;margin-top:16px;color:#244d4d}
blockquote strong{color:#006f66}
.bands{display:flex;gap:3px;margin:16px 0 20px}
.bands a{background:#1a4659;color:#fff;text-decoration:none;flex:var(--w);padding:10px 0;border-bottom:0;text-align:center;white-space:nowrap;line-height:1.4;font-size:13px;font-weight:600}
.bands a:nth-child(2){background:#24657a}.bands a:nth-child(3){background:#087368}.bands a:nth-child(4){background:#34635c}
.bands a:hover{filter:brightness(1.12)}
.bands b{margin-left:8px;font-size:16px}
#page-1 .t1 td{padding-top:7px;padding-bottom:7px}
#page-1 .t1 td[data-col="评分项"]{font-weight:600;color:#163b4a}
#page-1 .t2 td:first-child,#page-7 .t2 td:first-child{font-weight:400;color:var(--txt)}
#page-1 .t2 td,#page-4 td,#page-7 td,#page-8 td,#page-9 td{padding:7px 9px}
#page-4 h3,#page-5 h3,#page-7 h3,#page-9 h3{margin-top:16px}
#page-4 .t2 td,#page-4 .t3 td,#page-9 .t2 td{padding:6.5px 8px}
#page-9 .t2 td.num{font-weight:500;color:var(--muted)}
#page-1 .t1 td:nth-last-child(2){color:var(--accent);font-weight:700}
#page-1 .t1 td.group{color:#17475b;background:#ecf4f5;border-right:2px solid white;text-align:center}
#page-1 .t2 tbody tr:first-child strong{color:#ad3d31}
#page-1 .t2 tbody tr:last-child strong{color:#007168}
#page-4 .t2 td:nth-child(2),#page-4 .t3 td:nth-child(2),#page-5 .t1 td:nth-child(2){color:var(--accent);font-weight:600}
#page-9 .t2 td:nth-child(3){font-weight:600;color:#425f6b}
#page-9 .content>p:last-child{font-size:12px;color:var(--muted)}
@media screen and (max-width:880px){
nav{justify-content:flex-start;overflow-x:auto;gap:16px}
article{width:calc(100% - 16px);margin:8px auto;padding:25px;min-height:auto}
h1,h2{font-size:25px}.mast,footer{letter-spacing:0}
}
@media screen and (max-width:620px){
article{padding:18px 14px}.mast,footer{font-size:10.5px}.brand{gap:5px}.sigil{transform:scale(.8)}
.hero{margin-top:11px;gap:8px}h1,h2{font-size:21px}h3{font-size:16px}.points{font-size:25px}header b{font-size:13px}
.bands{display:grid;grid-template-columns:1fr 1fr;gap:2px}.bands a{padding:7px 0}
.bands b{font-size:14px}blockquote{padding:10px}
table,tbody,tr,td{display:block;width:100%}colgroup,thead{display:none}
tr{padding:7px 0;border-top:1px solid var(--line)}
td,th.num,td.num{border:0!important;text-align:left;white-space:normal}
td,#page-1 .t1 td{margin:0;padding:3px 6px;display:grid;grid-template-columns:29% 1fr;gap:9px;font-size:13.5px}
td:before{content:attr(data-col);color:var(--muted);font-size:12px;font-weight:400}
td:first-child{color:var(--accent)}#page-1 .t1 td.group{display:none}
#page-1 .t1 tr:first-child td.group,#page-1 .t1 td.group{display:block;text-align:left;padding:6px 8px;margin:0 0 3px}
#page-1 .t1 td.group:before{content:""}#page-1 .t1 td:last-child{font-size:13px}
}
@page{size:A4;margin:0}
@media print{
html,body{background:white;margin:0;padding:0}
main{padding:0}
article{width:210mm;min-height:296.6mm;margin:0;box-shadow:none;break-after:page}
article:last-child{break-after:auto}nav{display:none}
#page-1 .t1 td,#page-1 .t2 td,#page-2 td{padding-top:6px;padding-bottom:6px}
}
"""

def put_table(html, widths, front=False):
    head = re.search(r"<thead>(.*?)</thead>",html,re.S)[1]
    cols = re.findall(r"<th[^>]*>([^<]+)</th>",head)
    if len(cols)!=len(widths) or sum(widths)!=100:
        raise ValueError((cols,widths))
    w = "".join(f'<col style="width:{x}%">' for x in widths)
    html = html.replace("<table>",f"<table><colgroup>{w}</colgroup>")
    html = html.replace(' style="text-align: right;"',' class="num"')
    k=0
    def mark(m):
        nonlocal k
        i=k%len(cols)
        k+=1
        return f'<td data-col="{cols[i]}"{m[1]}>'
    html=re.sub(r"<td([^>]*)>",mark,html)
    if front:
        for label,items in CATEGORIES.items():
            pattern=f'<td data-col="类别">{label}</td>'
            if html.count(pattern)!=len(items):
                raise ValueError(label)
            html=html.replace(pattern,f'<td data-col="类别" class="group" rowspan="{len(items)}">{label}</td>',1)
            html=html.replace(pattern,"")
    return html


def build():
    text=SOURCE.read_text(encoding="utf-8-sig")
    version=VERSION.split("/")[-1]
    assert "版本 "+version in text
    assert not re.search(r"(?<![A-Za-z0-9])[APMR][0-9](?![A-Za-z0-9])",text)
    intro,*parts=re.split(r"^## ",text,flags=re.M)
    assert len(parts)==len(LAYOUT)
    assert sum(WEIGHTS.values())==100
    for group,items in CATEGORIES.items():
        for label,score in items.items():
            assert f"| {group} | {label} | {score} |" in parts[0]
            assert text.count(f"### {label} · {score} 分")==1
    pages=[]
    links=[]
    for index, (chunk, (short,weight,widths)) in enumerate(zip(parts,LAYOUT),1):
        heading,body=chunk.strip().split("\n\n",1)
        links.append(f'<a href="#page-{index}">{short}</a>')
        lead,rest=body.split("\n\n",1)
        if index==1:
            heading="模拟版图质量评分细则"
            lead=intro.strip().split("　",1)[1]
        content=markdown(rest,extensions=["tables"])
        tables=re.findall(r"<table>.*?</table>",content,flags=re.S)
        assert len(tables)==len(widths),(index,len(tables))
        for i,(table,w) in enumerate(zip(tables,widths),1):
            tab=put_table(table,w,index==1 and i==1)
            content=content.replace(table,tab.replace("<table>",f'<table class="t{i}">'))
        content=re.sub(r" · (\d+) 分</h3>",r'<span class="value">\1 分</span></h3>',content)
        if index==1:
            bands="".join(f'<a href="#page-{i}" style="--w:{sum(x.values())}">{k}<b>{sum(x.values())}</b> 分</a>'
                          for i,(k,x) in enumerate(CATEGORIES.items(),3))
            content=f'<div class="bands">{bands}</div>'+content
        number=""
        if weight:
            color=""
            number=f'<div class="points{color}">{weight}<b>分</b></div>'
        pages.append(f"""<article id="page-{index}">
<div class="mast"><div class="brand"><span class="sigil"></span>SKY130　模拟版图试评</div><span>版本 {version}　/　{short}</span></div>
<div class="body"><header class="hero"><h2>{heading}</h2>{number}</header><p class="lead">{lead}</p>
<div class="content">{content}</div></div>
<footer><span>SKY130A　/　实体版图几何质量</span><strong>{index:02d}　/　{len(parts):02d}</strong></footer>
</article>""")
    html='''<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SKY130 模拟版图质量评分细则</title><style>'''+STYLE+'''</style></head>
<body><nav aria-label="章节">'''+''.join(links)+'''<button onclick="window.print()">打印 / 存为 PDF</button></nav>
<main>'''+"\n".join(pages)+'''</main><script>
const pages=[...document.querySelectorAll("article")],links=[...document.querySelectorAll("nav a")];
if (location.protocol==="blob:") {
  document.querySelectorAll('a[href^="#page-"]').forEach(link=>link.addEventListener("click",event=>{
    event.preventDefault();
    document.getElementById(link.getAttribute("href").slice(1)).scrollIntoView({block:"start"});
  }));
}
function mark(){const i=pages.findLastIndex(el=>el.getBoundingClientRect().top<=innerHeight*.42);
links.forEach((el,j)=>el.classList.toggle("on",j===Math.max(i,0)))}
document.addEventListener("scroll",mark,{passive:true});mark();
</script></body></html>'''
    TARGET.write_text(html,encoding="utf8",newline="\n")


if __name__=="__main__":
    build()
