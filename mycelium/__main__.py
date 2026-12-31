"""One local workspace, interchangeable agents. Python 3.10+ and SQLite."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
from .memory import Memory, QUEUES
from .local import verify, serve, NAMES
from .agent import Agent, card

BASE=Path(__file__).resolve().parents[1]
def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def presets(db, bridges=False):
    for topic,value in read(BASE/"examples"/"priorities.json").items():
        db.teach(topic,value)
    if bridges:
        for triple in read(BASE/"examples"/"bridges.json"):
            db.observe(*triple)


@contextmanager
def local_agent(db,name):
    verify(name)
    with serve(name) as infer:
        yield Agent(db,NAMES[name],infer)


def output(obj):
    print(json.dumps(obj,ensure_ascii=False,indent=2))


def show_decision(decision):
    t=decision["issue"]
    row=decision["raw"]
    print(f'#{t["number"]}  {t["title"]}')
    print(f'  {decision["status"].upper()}  Model {row["queue"]} / {row["check"]}  '
          f'· Stored priority {decision["priority"] or "unresolved"}')
    for proof in decision["context"]["proofs"]:
        print("  "+" → ".join(p["topic"] for p in proof["path"])+
              "  "+(proof["value"] or proof["status"]))
    for n in decision["context"]["notes"]:
        print(f'  {n["author"]} · {n["memo"]}')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,default=Path(os.environ.get(
        "MYCEL_DB",Path.home()/".local/share/mycelium/personal.sqlite3")))
    subs=parser.add_subparsers(dest="cmd",required=True)
    for name in ("history","pending","status"):
        subs.add_parser(name)
    p=subs.add_parser("init",help="Opt in to the six example priorities")
    p.add_argument("--bridges",action="store_true",help="Include synthetic support observations")
    p=subs.add_parser("teach")
    p.add_argument("topic");p.add_argument("value");p.add_argument("--field",default="priority")
    p=subs.add_parser("recall")
    p.add_argument("topic");p.add_argument("--field",default="priority");p.add_argument("--at",type=int)
    for name in ("observe","link"):
        p=subs.add_parser(name)
        p.add_argument("topic");p.add_argument("target")
        if name=="observe":
            p.add_argument("record",help="Stable record ID within the topic")
            p.add_argument("--source",help="Reporting source, requires --origin")
            p.add_argument("--origin",help="Original upstream record, requires --source")
    p=subs.add_parser("report")
    p.add_argument("topic");p.add_argument("value");p.add_argument("source");p.add_argument("origin")
    p.add_argument("--field",default="priority")
    p=subs.add_parser("grade")
    p.add_argument("source");p.add_argument("record");p.add_argument("outcome",choices=("right","wrong"))
    p=subs.add_parser("undo");p.add_argument("event",type=int)
    for name in ("triage","handoff"):
        p=subs.add_parser(name)
        p.add_argument("--model",required=True,choices=NAMES)
        p.add_argument("--file",type=Path,help="Local JSON issue, array, or train/test object")
        p.add_argument("--group",choices=("train","test"),default="train" if name=="handoff" else "test")
        p.add_argument("--title");p.add_argument("--label",action="append",default=[])
        p.add_argument("--limit",type=int);p.add_argument("--json",action="store_true")
        if name=="triage":p.add_argument("--cold",action="store_true")
    p=subs.add_parser("ui")
    p.add_argument("--port",default=8790,type=int)
    args=parser.parse_args()
    db=Memory(args.db)
    cmd=args.cmd
    if cmd=="ui":
        from .web import launch
        launch(db,args.port)
        return
    if cmd=="status":
        graph=db.graph()
        output(dict(file=str(db.path),revision=graph.rev,facts=len(graph.facts),
                    notes=len(graph.notes),relations=len(graph.samples)+len(graph.links),
                    decisions=sum(1 for _ in db.decisions())))
    elif cmd=="init":
        if db.history():
            raise ValueError("Choose an empty workspace for init")
        presets(db,args.bridges)
        output(dict(revision=db.graph().rev,db=str(db.path)))
    elif cmd=="history":output(db.history())
    elif cmd=="pending":
        output([d for d in db.decisions() if d["stale"] or d["status"]!="matched"])
    elif cmd=="recall":output(db.graph(args.at).recall(args.topic,args.field))
    elif cmd in ("triage","handoff"):
        if bool(args.file)==bool(args.title):
            raise ValueError("Provide either --file or --title")
        if args.limit is not None and args.limit<1:
            raise ValueError("Limit must be positive")
        raw=read(args.file) if args.file else dict(title=args.title,labels=args.label)
        if isinstance(raw,dict) and args.group in raw:
            raw=raw[args.group]
        if isinstance(raw,dict):
            raw=[raw]
        items=[card(x) for x in raw[:args.limit]]
        if not items:
            raise ValueError("No issues selected")
        if cmd=="handoff" and any(len(x["labels"])!=1 for x in items):
            raise ValueError("Choose a single label per handoff")
        results=[]
        with local_agent(db,args.model) as agent:
            for item in items:
                x=agent.handoff(item) if cmd=="handoff" else agent.triage(item,cold=args.cold)
                results.append(x)
                if not args.json:
                    if cmd=="handoff":print(x["topic"],x["check"],x["memo"])
                    else:show_decision(x)
        if args.json:output(results)
    else:
        if cmd=="teach": event=db.teach(args.topic,args.value,args.field)
        elif cmd=="report":event=db.report(args.topic,args.value,args.source,args.origin,args.field)
        elif cmd=="grade":event=db.grade(args.source,args.record,args.outcome=="right")
        elif cmd=="link":event=db.link(args.topic,args.target)
        elif cmd=="observe":
            event=db.observe(args.topic,args.target,args.record,source=args.source,origin=args.origin)
        elif cmd=="undo":event=db.undo(args.event)
        output(dict(event=event,stale=[d["id"] for d in db.decisions() if d["stale"]]))


if __name__=="__main__":
    try:
        main()
    except (ValueError,KeyError,TypeError,RuntimeError,OSError) as exc:
        sys.exit(f"Mycelium · {exc}")
