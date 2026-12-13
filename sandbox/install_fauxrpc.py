"""Download the pinned public release at build time; verify hash before extraction."""
import hashlib,pathlib,tarfile,tempfile,urllib.request,platform
if platform.machine()!="x86_64":raise SystemExit("Only linux/amd64 has been verified")
checksum="644cd27ce054d91d6d34b250db65a8f26c52af30d50e0f9ba456ea621393e405"
dest=pathlib.Path(__file__).resolve().parent
url="https://github.com/sudorandom/fauxrpc/releases/download/v0.30.0/fauxrpc_0.30.0_linux_amd64.tar.gz"
with tempfile.TemporaryDirectory() as td:
    p=pathlib.Path(td)/"release.tar.gz"
    with urllib.request.urlopen(url,timeout=90) as r:p.write_bytes(r.read(32*1024*1024))
    if hashlib.sha256(p.read_bytes()).hexdigest()!=checksum:raise SystemExit("FauxRPC checksum mismatch")
    with tarfile.open(p) as t:
        for name in ("fauxrpc","LICENSE"):
            members=[x for x in t.getmembers() if pathlib.PurePosixPath(x.name).name==name and x.isfile()]
            if len(members)!=1:raise SystemExit("Unexpected release archive")
            (dest/("LICENSE.fauxrpc" if name=="LICENSE" else name)).write_bytes(t.extractfile(members[0]).read())
    (dest/"fauxrpc").chmod(0o755)
