"""Generate an offline inspection page for a completed local model swap."""
from pathlib import Path
import argparse
import json
from validate import STAGES,load,replay,ROOT
from mycelium.memory import compact


def build(folder):
    replay(folder)
    models={}
    for k in STAGES:
        run=load(folder/(k+".json"))
        responses=[load(path)["response"] for path in sorted(folder.glob(k+"-*.json"))]
        models[k]=dict(model=run["model"],calls=len(responses),results=run["results"],
           tokens=sum(r["usage"]["total_tokens"] for r in responses),
           seconds=round(sum(r["seconds"] for r in responses),1))
    data=dict(stages=models,scores=load(folder/"summary.json"))
    return (ROOT/"review.html.in").read_text(encoding="utf-8").replace(
        "@@DATA@@",compact(data).replace("<",r"\u003c"))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    args.output.write_bytes(build(args.folder).encode())
