"""Produce portable Windows DLL SDK with verified manifest."""
import argparse,hashlib,json,os,pathlib,platform,shutil,zipfile,tomllib
ROOT=pathlib.Path(__file__).resolve().parents[1]
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()
def verify(root):
    m=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    actual={p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.name!="manifest.json"}
    if actual!=set(m["files"]):raise RuntimeError("Package file set mismatch")
    for k,v in m["files"].items():
        if sha(root/k)!=v:raise RuntimeError(f"Hash mismatch: {k}")
def package(output):
    output=output.resolve();output.mkdir(parents=True,exist_ok=True)
    root=output/"vibration-engine-windows-x64"
    if root.exists():raise FileExistsError(f"Refusing to replace existing package directory: {root}")
    root.mkdir()
    dll=ROOT/"target/release/vibration_engine.dll"
    if not dll.is_file():raise FileNotFoundError(dll)
    (root/"target/release").mkdir(parents=True)
    shutil.copy2(dll,root/"target/release/vibration_engine.dll")
    for d in ("include","python","tests","docs"):
        shutil.copytree(ROOT/d,root/d,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    for f in ("README.md","Cargo.toml","Cargo.lock","dependency-tree.txt","dll-dependencies.txt"):
        if (ROOT/f).is_file():shutil.copy2(ROOT/f,root/f)
    shutil.copy2(ROOT.parent/"DEVELOPMENT_PLAN.md",root/"DEVELOPMENT_PLAN.md")
    files={p.relative_to(root).as_posix():sha(p) for p in sorted(root.rglob("*")) if p.is_file()}
    (root/"manifest.json").write_text(json.dumps({"target":"windows-x64","abi_version":1,"version":tomllib.loads((ROOT/"Cargo.toml").read_text())["package"]["version"],"qualification":"software release candidate; hardware NOT RUN","commit":os.environ.get("GITHUB_SHA","local-unverified"),"python":platform.python_version(),"files":files},indent=2),encoding="utf-8")
    verify(root)
    archive=output/"vibration-engine-windows-x64.zip"
    with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for p in sorted(root.rglob("*")):
            if p.is_file():z.write(p,p.relative_to(root).as_posix())
    print(archive);return root
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--output",default=str(ROOT/"dist"));a.add_argument("--verify")
    x=a.parse_args()
    if x.verify:verify(pathlib.Path(x.verify));print("Package manifest verified")
    else:package(pathlib.Path(x.output))
