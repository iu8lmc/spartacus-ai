"""Create a sibling Reflex profile pair for PolyStrata switch_on_request."""
import json
from pathlib import Path
import sys

source, exe = (Path(arg).resolve(strict=True) for arg in sys.argv[1:])
cfg = json.loads(source.read_text(encoding="utf-8-sig"))
args = cfg["args"]
if str(args[args.index("--tail-skip")+1]) != "3" or str(args[args.index("--defer-rank")+1]) != "4":
    raise ValueError("Expected tail-skip 3 and defer-rank 4")
dest = source.parent / "reflex"
dest.mkdir(exist_ok=True)
cfg["exe"] = str(exe)
cfg.setdefault("env", {})["SPARTACUS_REFLEX_GAP"] = "0.4"
for name, data in [(source.name.replace("-veloce.", "-lungo."), None), (source.name, cfg)]:
    tmp = dest / (name + ".tmp")
    tmp.write_bytes((source.parent / name).read_bytes() if data is None else json.dumps(data, indent=2).encode())
    tmp.replace(dest / name)
print(dest / source.name)
