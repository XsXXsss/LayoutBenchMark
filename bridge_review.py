"""Run the local SKY130 review profile via Bridge Lite. Does not write OA."""
from pathlib import Path
import argparse
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import sys
import tarfile

from bench import DATA, ROOT, WORKSPACE, REV, Upstream, need
from collect_netlists import BASE

UP = DATA / ".upstream"
DECKS = UP / "docker/pdk/sky130/klayout"
SHA = {"drc": "0d2fb47af78697b56ec8cb819a49d54c64a64ac08dd4160f31889415f5004ad7",
       "lvs": "5b4ede4bdb4744b60e42c9b29baa93f40bb24430fb8f3a48a276a712a492ac38"}
TASK = "sky130-internet-ajc-schmitt-layout"
CIRCUIT = (BASE if WORKSPACE else UP)/"tasks"/TASK/"environment/task/circuit.spice"
TOP = "schmitt_trigger"
PORTS = ("dvdd", "in", "out", "dvss")
DECK_FLAGS = {
    "drc": dict(report="report.lyrdb",feol="true",beol="true",offgrid="true",
                floating_met="true",sram_exclude="false",seal="false",info="false"),
    "lvs": dict(report="report.lvsdb",schematic="reference.spice",
                target_netlist="extracted.spice",run_mode="deep",convert_subckts="true",
                scale="true",schematic_simplify="true",spice_net_names="true",
                spice_comments="true",verbose="true",lvs_sub="dvss",ports_result="ports.json"),
}
# As in AnalogLayoutWorld's verify.py, the log and the external port pairing
# must BOTH be checked in addition to the comparison status.
LVS_TAIL = b"""
require "json"
ports_ok = flag_missing_ports
File.write($ports_result, JSON.generate({completed: true, top_ports_valid: ports_ok}))
exit(2) unless ports_ok
"""


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def effective(mode):
    source = DECKS / ("sky130A_mr.drc" if mode == "drc" else "sky130.lvs")
    need(sha(source) == SHA[mode], "unexpected SKY130 rule deck")
    data = source.read_bytes()
    return data if mode == "drc" else b"ignore_extraction_errors(true)\n" + data + LVS_TAIL


def arguments(mode):
    args = ["-b", "-r", "run."+mode]
    for k,v in dict(input="input.gds", top_cell=TOP, thr="2", **DECK_FLAGS[mode]).items():
        args += ["-rd", k+"="+v]
    return args


def port_copy(raw, dst):
    """Translate the four real OA top pin rectangles to label text. Zero mask changes."""
    import gdstk
    lib = gdstk.read_gds(raw)
    top, = lib.top_level()
    need(top.name == TOP and not any(c.labels for c in lib.cells), "expected label-free native OA export")
    ref = json.loads((ROOT/"output/sky130_native_20261206/oa_via_recipe/disk_geometry/actual_layout_geometry.json").read_bytes())
    pins = [x for x in ref["geometry"] if x["scope"]=="top" and x["kind"]=="shape"
            and x["layer"]=="met2" and x["purpose"]=="pin"]
    need(len(pins)==4 and {p["net"] for p in pins}==set(PORTS), "missing native port")
    rects = top.get_polygons(layer=69, datatype=16, depth=0)
    need(len(rects)==4, "wrong stream pin count")
    for p in pins:
        x,y,u,v = p["bbox"]
        pts = [(x,y),(u,v)]
        need(sum(all(abs(a-b)<1e-9 for m,n in zip(r.bounding_box(),pts)
                     for a,b in zip(m,n)) and abs(r.area()-(u-x)*(v-y))<1e-9 for r in rects)==1,
             "stream pin not identical to OA")
        top.add(gdstk.Label(p["net"], ((x+u)/2,(y+v)/2),layer=69,texttype=5))
    lib.write_gds(dst, timestamp=datetime.datetime(2000,1,1))


def connect(home):
    old = Path.cwd()
    try:
        os.chdir(home)
        sys.path.insert(0,str(home/"src"))
        from virtuoso_bridge import VirtuosoClient
        return VirtuosoClient.from_env(timeout=30,log_to_ciw=False)
    finally:
        os.chdir(old)


def stage_el7(client, cache):
    """Use the verified local package cache on the CentOS 7 Bridge VM. No system install."""
    files = {
        "klayout.rpm": "87cde856c7e5db3a66ba4ed811b0630b6a70cc53ec9c20fbc5d792398add0411",
        "deps.tar": "fd50de64e9efe8dcdeae8859265b591a8941bd7e061fcb1393e404ee379481d7",
    }
    for filename,expected in files.items():
        need(sha(cache/filename)==expected, "changed runtime file "+filename)
    def command(cmd):
        result=client.ssh_runner.run_command("set -e\n"+cmd,timeout=120)
        need(result.returncode==0,str((result.stderr[-600:],result.stdout[-300:])))
        return result.stdout.strip()
    tmp=command("mktemp -d /tmp/sky130-klayout.XXXXXXXXXXXX")
    need(re.fullmatch(r"/tmp/sky130-klayout[.][A-Za-z0-9]{12}",tmp), "unexpected runtime path")
    for filename,expected in files.items():
        t=client.upload_file(cache/filename,tmp+"/"+filename,timeout=180)
        need(t.ok,str(t.errors))
        command(f"cd {tmp}\necho '{expected}  {filename}' | sha256sum -c -")
    command(f"""cd {tmp}
set -o pipefail
tar xf deps.tar
mkdir app
for f in ./*.rpm; do
  rpm2cpio "$f" | (cd app && cpio -idmu --quiet)
done
cat > klayout-batch <<'SH'
#!/bin/bash
set -e
A={tmp}/app/usr
export LD_LIBRARY_PATH=$A/lib64/klayout:$A/lib64
export PYTHONHOME=$A
export RUBYLIB=$A/lib64/ruby:$A/share/ruby:$A/share/rubygems:$A/share/gems/gems/json-1.7.7/lib:$A/lib64/gems/ruby/json-1.7.7/lib:$A/lib64/ruby/vendor_ruby:$A/share/ruby/vendor_ruby
export QT_QPA_PLATFORM=offscreen
export KLAYOUT_PATH=$A/lib64/klayout
export RUBYOPT=--disable-gems
exec "$A/bin/klayout" "$@"
SH
chmod 700 klayout-batch""")
    return tmp+"/klayout-batch"


def run(client, exe, gds, out):
    need(re.fullmatch(r"/[A-Za-z0-9_./-]+",exe) and ".." not in exe, "expected absolute KLayout executable")
    need(sha(CIRCUIT)=="c6c35ed0e5505a707545dba3b00e4b3dbdcb788c32d3430b594324de9ffc9f80", "wrong DUT")
    up = Upstream(UP)
    need(up.read(f"tasks/{TASK}/environment/task/circuit.spice") == CIRCUIT.read_bytes(),"mismatched source")
    out.mkdir(parents=True,exist_ok=False)
    scratch = out/"work"
    scratch.mkdir()
    shutil.copyfile(gds, out/"input.gds")
    shutil.copyfile(CIRCUIT, scratch/"reference.spice")
    for mode in SHA:
        (scratch/("run."+mode)).write_bytes(effective(mode))
    with tarfile.open(scratch/"inputs.tar","w") as pack:
        for f in (out/"input.gds",scratch/"reference.spice",scratch/"run.drc",scratch/"run.lvs"):
            pack.add(f,arcname=f.name)
    def command(cmd):
        result=client.ssh_runner.run_command("set -e\n"+cmd,timeout=390)
        need(result.returncode==0,str((result.stderr[-800:],result.stdout[-500:])))
        return result.stdout.strip()
    tmp=command("mktemp -d /tmp/sky130-assess.XXXXXXXXXXXX")
    need(re.fullmatch("/tmp/sky130-assess[.][A-Za-z0-9]{12}",tmp), "invalid remote directory")
    init = f"cd {tmp}\nexport QT_QPA_PLATFORM=offscreen KLAYOUT_HOME={tmp}/klayout\n"
    version = command(init+exe+" -b -v 2>&1")
    need(version.strip()=="KLayout 0.30.12", "unexpected KLayout version "+version)
    transfer=client.upload_file(scratch/"inputs.tar",tmp+"/inputs.tar",timeout=75)
    need(transfer.ok,str(transfer.errors))
    command(init+f"echo '{sha(scratch/'inputs.tar')}  inputs.tar' | sha256sum -c -\ntar xf inputs.tar")
    receipt=dict(schema="sky130-bridge-review/1",revision=REV,top=TOP,version=version,
                 gds_sha256=sha(out/"input.gds"),dut_sha256=sha(CIRCUIT),checks={})
    for mode in ("drc","lvs"):
        args=arguments(mode)
        code=command(init+f"rc=0\n/usr/bin/timeout 180 {exe} {shlex.join(args)} > {mode}.log 2>&1 || rc=$?\necho $rc")
        receipt["checks"][mode]=dict(returncode=int(code),argv=args,deck=SHA[mode],
                                    effective_sha256=sha(scratch/("run."+mode)))
    files="drc.log lvs.log report.lyrdb report.lvsdb ports.json extracted.spice".split()
    result=command(init+"sha256sum input.gds reference.spice run.drc run.lvs\n"+
                   "for p in "+" ".join(files)+'; do if test -s "$p"; then sha256sum "$p"; fi; done')
    hashes = {line.split()[1]:line.split()[0] for line in result.splitlines()}
    for f in ("input.gds","reference.spice","run.drc","run.lvs"):
        need(hashes[f] == sha((out if f=="input.gds" else scratch)/f), "input changed")
    for f in files:
        if f in hashes:
            r=client.download_file(tmp+"/"+f,out/f,timeout=90)
            need(r.ok and sha(out/f)==hashes[f],"missing or corrupt report "+f)
    receipt["sha256"]=hashes
    (out/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n",encoding="utf8")
    print(version,receipt["gds_sha256"],{k:v["returncode"] for k,v in receipt["checks"].items()})
    print("receipt_sha256",sha(out/"receipt.json"))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bridge",type=Path,required=True)
    runtime=p.add_mutually_exclusive_group(required=True)
    runtime.add_argument("--klayout",help="Absolute path on the Bridge host")
    runtime.add_argument("--el7-cache",type=Path,help="Local verified CentOS 7 runtime packages")
    p.add_argument("--out",type=Path,required=True)
    choice=p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--gds",type=Path,help="Already labelled schmitt_trigger submission")
    choice.add_argument("--native",type=Path,help="Project's unlabelled native Schmitt export only")
    args=p.parse_args()
    need(not args.out.exists(), "choose a fresh output directory")
    need(not args.native or WORKSPACE, "--native requires the original capture workspace")
    client=connect(args.bridge.resolve())
    exe=args.klayout or stage_el7(client,args.el7_cache)
    if args.native:
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            labelled=Path(tmp)/"schmitt.gds"
            port_copy(args.native,labelled)
            run(client,exe,labelled,args.out)
    else:
        run(client,exe,args.gds,args.out)
