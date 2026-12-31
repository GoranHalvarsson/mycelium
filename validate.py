"""Private acceptance run using the same API as the everyday agent."""
from contextlib import contextmanager
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from mycelium import Memory
from mycelium.agent import Agent
from mycelium.local import NAMES,verify,serve
from mycelium.memory import compact

ROOT=Path(__file__).resolve().parent
STAGES={"write":"qwen25","read":"llama32","swap":"smollm2","return":"qwen25"}
def load(path):
    return json.loads(path.read_text(encoding="utf-8"))
def example(name):
    return load(ROOT/"examples"/(name+".json"))
def save(path,data):
    with path.open("x",encoding="utf-8") as f:
        f.write(compact(data)+"\n")
def check(value,why):
    if not value:
        raise ValueError(why)
def digest(obj):
    return hashlib.sha256(compact(obj).encode()).hexdigest()

def perform(stage,db,infer):
    agent=Agent(db,NAMES[STAGES[stage]],infer)
    issues=example("issues")
    out={}
    if stage=="write":
        for tag,queue in example("priorities").items():
            db.teach(tag,queue)
        out["handoffs"]=[agent.handoff(item) for item in issues["train"]]
        for triple in example("bridges"):
            db.observe(*triple)
        out["snapshot"]=db.graph().rev
    elif stage in ("read","swap"):
        for i,item in enumerate(issues["test"]+example("support")):
            key=str(item["number"])
            # Alternate whether cold or memory comes first. Both are actual fresh calls.
            order=[False,True] if (i%2==0)==(stage=="read") else [True,False]
            out[key]={}
            for cold in order:
                out[key]["cold" if cold else "memory"]=agent.triage(item,cold=cold)
    else:
        task=example("support")[0]
        out["before"]=agent.triage(task)
        # Repeating the current priority reuses its event ID. Never undo that event.
        original=db.graph()
        initial=original.recall("kind/bug")["value"]
        temporary="NOW" if initial=="LATER" else "LATER"
        rev=db.teach("kind/bug",temporary)
        check(rev>original.rev,"Correction did not create a new event")
        out["change"]=rev
        out["affected"]=[d["id"] for d in db.decisions() if d["stale"]]
        out["after"]=agent.triage(task)
        out["restored_event"]=db.undo(rev)
        check(db.graph().recall("kind/bug")["value"]==initial,"Undo changed the original priority")
        out["restored"]=agent.triage(task)
        out["challenges"]=[agent.triage(row) for row in example("checks")]
    return out


def execute(folder,stage):
    model=STAGES[stage]
    model_hash=verify(model)
    db=Memory(folder/"memory.sqlite3")
    calls=[]
    with serve(model) as generate:
        def inference(payload):
            response=generate(payload)
            calls.append(dict(request=payload,response=response))
            save(folder/f"{stage}-{len(calls):02}.json",calls[-1])
            print(stage,len(calls),response["content"][:165],flush=True)
            return response
        result=perform(stage,db,inference)
    save(folder/f"{stage}.json",dict(model=model,sha256=model_hash,process=os.getpid(),
         calls=len(calls),events=db.history(),results=result))
    print("Closed",stage,flush=True)


def evaluate(folder):
    expected=example("priorities")
    aliases={k:v for k,v,_ in example("bridges")}
    authored={r["topic"]:r for r in load(folder/"write.json")["results"]["handoffs"]}
    stats={}
    for stage in ("read","swap"):
        cases=load(folder/(stage+".json"))["results"]
        for domain in ("github","support"):
            selected=[v for k,v in cases.items() if k.startswith("S")== (domain=="support")]
            rows=[]
            for row in selected:
                topic=row["memory"]["issue"]["labels"][0]
                canonical=aliases.get(topic,topic)
                rows.append(dict(number=row["memory"]["issue"]["number"],topic=topic,
                    expected=expected[canonical],check=authored[canonical]["check"],
                    cold=row["cold"]["raw"],memory=row["memory"]["raw"],status=row["memory"]["status"]))
            totals={}
            for condition in ("cold","memory"):
                totals[condition]=dict(queue=sum(v[condition]["queue"]==v["expected"] for v in rows),
                    check=sum(v[condition]["check"]==v["check"] for v in rows),
                    both=sum(v[condition]==dict(queue=v["expected"],check=v["check"]) for v in rows))
            stats[stage+"/"+domain]=dict(count=len(rows),scores=totals,rows=rows)
    return stats


def replay(folder):
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        db=Memory(Path(t)/"replay.db")
        seen=set()
        expected_hashes={p[1][:-5]:p[2] for line in (ROOT/"assets.sh").read_text().splitlines()
                         if (p:=line.split()) and len(p)==4 and p[0]=="fetch_asset" and p[1].endswith(".gguf")}
        for stage,model in STAGES.items():
            meta=load(folder/(stage+".json"))
            check(meta["model"]==model and meta["sha256"]==expected_hashes[model],stage)
            i=0
            servers=set()
            def recorded(payload):
                nonlocal i
                i+=1
                entry=load(folder/f"{stage}-{i:02}.json")
                check(digest(entry["request"])==digest(payload),"Prompt changed")
                response=entry["response"]
                servers.add(response["server"])
                check(response["usage"]["completion_tokens"]>0,"Empty completion")
                return response
            out=perform(stage,db,recorded)
            check(i==meta["calls"] and out==meta["results"] and len(servers)==1,"Output mismatch")
            check(not servers&seen,"Server reused")
            seen.update(servers)
            strip=lambda rows:[{k:v for k,v in r.items() if k!="ts"} for r in rows]
            check(strip(db.history())==strip(meta["events"]),"Events changed")
        saved=Memory(folder/"memory.sqlite3")
        check(strip(db.history())==strip(saved.history()),"Memory mismatch")
        check(strip(db.decisions())==strip(saved.decisions()),"Log mismatch")
        check(evaluate(folder)==load(folder/"summary.json"),"Scoring mismatch")
        print("Verified",len(seen),"separate servers,",len(saved.history()),"events,",len(list(saved.decisions())),"saved decisions")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("run","replay","stage"))
    cli.add_argument("folder",type=Path)
    cli.add_argument("stage",choices=STAGES,nargs="?")
    args=cli.parse_args()
    if args.action=="run":
        args.folder.mkdir(parents=True,exist_ok=False)
        for stage in STAGES:
            subprocess.run([sys.executable,__file__,"stage",str(args.folder),stage],check=True)
        save(args.folder/"summary.json",evaluate(args.folder))
        replay(args.folder)
    elif args.action=="stage":
        execute(args.folder,args.stage)
    else:
        replay(args.folder)
