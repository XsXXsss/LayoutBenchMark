"""Paths and integrity checks shared by the SKY130 review entry points."""
import hashlib
import os
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
WORKSPACE = os.environ.get("LAYOUTBENCH_WORKSPACE")
ROOT = Path(WORKSPACE).resolve() if WORKSPACE else HERE
DATA = ROOT/"layout/benchmarks/analoglayoutworld" if WORKSPACE else HERE
REV="312c3a02635de9b8c74eac00f784a164c1ddbe0b"

def need(x,msg):
    if not x:raise ValueError(msg)


def digest(b):return hashlib.sha256(b).hexdigest()


def git(root,*args):
    return subprocess.check_output(["git","-C",str(root),*args])


class Upstream:
    def __init__(self,root):
        self.root=root.resolve()
        need(git(root,"rev-parse","HEAD").decode().strip()==REV,"expected upstream commit "+REV)
        self.blobs={}
        for line in git(root,"ls-tree","-rz",REV).split(b"\0"):
            if not line:continue
            header,name=line.split(b"\t",1);mode,kind,blob=header.split()
            if kind==b"blob" and mode in (b"100644",b"100755"):
                self.blobs[name.decode()]=blob.decode()

    def read(self,name,expected=None):
        need(name in self.blobs,"not a pinned upstream file: "+name)
        path=(self.root/name).resolve()
        need(path.is_relative_to(self.root),"file outside upstream")
        raw=path.read_bytes()
        need(hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==self.blobs[name],
             "modified upstream file (use original LF bytes): "+name)
        if expected:need(digest(raw)==expected,"manifest digest mismatch: "+name)
        return raw
