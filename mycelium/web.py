"""Loopback-only UI for one trusted local user. No credentials or external service."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import json
import sys
import sqlite3
from .local import NAMES
from .memory import compact
from .agent import card
from .__main__ import BASE,read,presets,local_agent


def snapshot(db):
    graph=db.graph()
    names=sorted({e["topic"] for e in graph.active.values() if e["kind"]!="grade" and e["value"] is not None})
    return dict(revision=graph.rev,nodes=[dict(topic=t,**graph.recall(t)) for t in names],
                events=db.history()[-12:][::-1],recent=list(db.decisions())[-12:][::-1],
                issues=[card(r) for r in read(BASE/"examples/issues.json")["test"]+read(BASE/"examples/support.json")],
                models=NAMES)


def action(db,data):
    name=data["action"]
    result=None
    if name=="init":
        if db.history():
            raise ValueError("This workspace already contains history")
        presets(db,True)
    elif name=="teach":
        result=db.teach(data["topic"],data["queue"])
    elif name=="undo":
        result=db.undo(int(data["id"]))
    elif name in ("handoff","triage"):
        item=card(data["item"])
        with local_agent(db,data["model"]) as agent:
            result=agent.handoff(item) if name=="handoff" else agent.triage(item)
    elif name!="state":
        raise ValueError("Unknown action")
    return dict(state=snapshot(db),result=result)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send(self,status,data,mime="application/json"):
        body=data if isinstance(data,bytes) else compact(data).encode()
        self.send_response(status)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; "
                         "style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        return self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        pages = {"/": "index.html", "/demo": "living.html"}
        if not self.valid_host() or self.path not in pages:
            return self.send(404,{})
        self.send(200,Path(__file__).with_name(pages[self.path]).read_bytes(),"text/html")

    def do_POST(self):
        if (not self.valid_host() or self.path!="/api" or
            self.headers.get("Origin")!="http://"+self.headers["Host"] or
            self.headers.get("X-Mycelium")!="local" or
            self.headers.get_content_type()!="application/json"):
            return self.send(403,{"error":"Local browser only"})
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=16384:
                raise ValueError("Invalid input length")
            payload=json.loads(self.rfile.read(n))
            if not isinstance(payload,dict):
                raise ValueError("JSON object required")
            reply=action(self.server.memory,payload)
            self.send(200,reply)
        except (ValueError,TypeError,KeyError,AttributeError,RuntimeError,OSError,sqlite3.Error) as exc:
            self.send(400,{"error":str(exc)})


def launch(db,port):
    with HTTPServer(("127.0.0.1",port),Handler) as server:
        server.memory=db
        print(f"Mycelium running on http://127.0.0.1:{server.server_port}/  ·  Ctrl+C to stop",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
