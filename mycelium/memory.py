"""Event-sourced graph with provenance, contradiction handling and reversible revisions."""
from collections import defaultdict, Counter
from contextlib import contextmanager, closing
from pathlib import Path
import json
import sqlite3

QUEUES = ("NOW", "NEXT", "LATER")


def compact(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def text(value, limit=128):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c)<32 for c in value):
        raise ValueError(f"Expected nonempty single-line text up to {limit} characters")
    return value.strip()


def validate_value(field, value):
    if field == "priority" and value not in QUEUES:
        raise ValueError("Priority must be NOW, NEXT or LATER")
    return text(value, 600)


class Graph:
    """One consistent revision. A prior graph remains queryable without rewriting events."""
    def __init__(self, rows):
        self.rev = 0
        self.active = {}
        for event in rows:
            self.rev = event["id"]
            self.active[event["slot"]] = event
        self.facts, self.links, self.notes = {}, {}, {}
        self.samples, self.reports = defaultdict(list), defaultdict(list)
        self.ratings = defaultdict(Counter)
        for ev in self.active.values():
            if ev["value"] is None:
                continue
            topic, field = ev["topic"], ev["field"]
            kind = ev["kind"]
            if kind == "fact":
                self.facts[topic, field] = ev
            elif kind == "link":
                self.links[topic] = ev
            elif kind in ("observe", "association"):
                self.samples[topic].append(ev)
            elif kind == "report":
                self.reports[topic, field].append(ev)
            elif kind == "grade":
                self.ratings[topic][ev["value"]] += 1
            elif kind == "note":
                self.notes[topic] = ev

    def edge(self, topic):
        if topic in self.links:
            e = self.links[topic]
            return dict(target=e["value"], kind="confirmed", evidence=[e["id"]], share=1.)
        batch = self.samples.get(topic, [])
        if not batch:
            return None
        attributed = [e for e in batch if e["kind"] == "association"]
        if attributed:
            return self.association(attributed)
        label, n = Counter(e["value"] for e in batch).most_common(1)[0]
        share = n/len(batch)
        return dict(target=label if n>=2 and share>=.8 else None,
                    kind="observed", evidence=sorted(e["id"] for e in batch), share=share)

    def association(self, rows):
        """One vote per connected set of eligible sources and upstream origins."""
        parent = {}

        def root(key):
            parent.setdefault(key, key)
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key

        excluded = sorted({e["actor"] for e in rows if self.trust(e["actor"]) < .5})
        eligible = [e for e in rows if e["actor"] not in excluded]
        for e in eligible:
            source = root(("source", e["actor"]))
            origin = root(("origin", e["origin"]))
            parent[origin] = source

        groups = defaultdict(set)
        for e in eligible:
            groups[root(("source", e["actor"]))].add(e["value"])
        conflict = any(len(values) > 1 for values in groups.values())
        votes = Counter(next(iter(values)) for values in groups.values() if len(values) == 1)
        winner, count = votes.most_common(1)[0] if votes else (None, 0)
        share = count / len(groups) if groups else 0.
        target = winner if not conflict and count >= 2 and share >= .8 else None
        return dict(kind="association", target=target, share=share, groups=len(groups),
                    conflict=conflict, excluded=excluded, evidence=sorted(e["id"] for e in rows))

    def trust(self, source):
        hits = self.ratings.get(source, {})
        return (2+hits.get("right",0))/(4+sum(hits.values()))

    def consensus(self, rows):
        # Each upstream origin contributes at most one vote, regardless of fanout.
        origins = defaultdict(list)
        for e in rows:
            origins[e["origin"]].append(e)
        votes = Counter()
        for cohort in origins.values():
            claims = {e["value"] for e in cohort}
            if len(claims) != 1:
                return None
            quality = min(self.trust(e["actor"]) for e in cohort)
            if quality >= .5:
                votes[cohort[0]["value"]] += quality
        if not votes:
            return None
        top, score = votes.most_common(1)[0]
        if score >= 1.0 and score/sum(votes.values()) >= .8:
            return top
        return None

    def recall(self, topic, field="priority"):
        current = text(topic)
        field = text(field)
        path, seen, note = [], set(), None
        def result(status, value=None, evidence=None):
            return dict(status=status, value=value, path=path, evidence=evidence or [], note=note)
        for depth in range(5):
            if current in seen:
                return result("cycle")
            seen.add(current)
            path.append(dict(topic=current))
            if note is None and current in self.notes:
                n = self.notes[current]
                note = dict(id=n["id"], author=n["actor"], **n["value"])
            fact = self.facts.get((current,field))
            if fact:
                return result("owner",fact["value"],[fact["id"]])
            rows = self.reports.get((current,field))
            if rows:
                choice = self.consensus(rows)
                return result("supported" if choice else "uncertain",choice,sorted(r["id"] for r in rows))
            edge = self.edge(current)
            if not edge:
                return result("unknown")
            path[-1]["edge"] = edge
            if not edge["target"]:
                return result("ambiguous")
            current = edge["target"]
        return result("depth_limit")

    def context(self, topics):
        rows = [self.recall(t) for t in sorted(set(topics))]
        if not rows:
            return dict(status="unknown", priority=None, notes=[], proofs=[])
        values = {row["value"] for row in rows}
        status = "resolved" if len(values)==1 and None not in values else (
            "conflict" if len(values)>1 else "unknown")
        notes = {r["note"]["id"]:r["note"] for r in rows if r["note"]}
        return dict(status=status, priority=rows[0]["value"] if status=="resolved" else None,
                    notes=list(notes.values()), proofs=rows)


class Memory:
    """One SQLite file per workspace. The append-only event table is authoritative."""
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True,exist_ok=True)
        if not self.path.exists():
            self.path.touch(mode=0o600,exist_ok=True)
        with closing(self.connect()) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS events(
              id INTEGER PRIMARY KEY, ts TEXT DEFAULT CURRENT_TIMESTAMP, slot TEXT, kind TEXT,
              topic TEXT, field TEXT, value TEXT, actor TEXT, origin TEXT, restores INTEGER);
            CREATE INDEX IF NOT EXISTS by_slot ON events(slot,id);
            CREATE TABLE IF NOT EXISTS decisions(
              id INTEGER PRIMARY KEY, ts TEXT DEFAULT CURRENT_TIMESTAMP, revision INTEGER,
              model TEXT, item TEXT, context TEXT, proposal TEXT, status TEXT);
            CREATE TRIGGER IF NOT EXISTS intact BEFORE UPDATE ON events
              BEGIN SELECT RAISE(ABORT,'Use another event'); END;
            CREATE TRIGGER IF NOT EXISTS keep BEFORE DELETE ON events
              BEGIN SELECT RAISE(ABORT,'Use another event'); END;
            """)

    def connect(self):
        db = sqlite3.connect(self.path,timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def decode(row):
        return dict(dict(row),value=json.loads(row["value"]))

    def history(self, until=None):
        with closing(self.connect()) as db:
            return [self.decode(r) for r in db.execute(
                "SELECT * FROM events WHERE ? IS NULL OR id<=? ORDER BY id",(until,until))]

    def graph(self, until=None):
        return Graph(self.history(until))

    @staticmethod
    def append(db,slot,kind,topic,field,value,actor,origin,restores=None):
        return db.execute("""INSERT INTO events(slot,kind,topic,field,value,actor,origin,restores)
            VALUES (?,?,?,?,?,?,?,?)""",(slot,kind,topic,field,compact(value),actor,origin,restores)).lastrowid

    def _record(self, kind, topic, field, value, actor, origin, discriminator=""):
        topic, field, actor, origin = map(text,(topic,field,actor,origin))
        slot = compact([kind,topic,field,discriminator])
        with self.transaction() as db:
            last = db.execute("SELECT * FROM events WHERE slot=? ORDER BY id DESC LIMIT 1",(slot,)).fetchone()
            if last and (last["value"],last["actor"],last["origin"])==(compact(value),actor,origin):
                return last["id"]
            return self.append(db,slot,kind,topic,field,value,actor,origin)

    def teach(self, topic, value, field="priority"):
        return self._record("fact",topic,field,validate_value(field.strip(),value),"owner","owner")

    def link(self, topic, target):
        return self._record("link",topic,"inherits",text(target),"owner","owner")

    def observe(self, topic, target, record, *, source=None, origin=None):
        if source is not None or origin is not None:
            if source is None or origin is None:
                raise ValueError("Provide both source and origin")
            return self._record("association",topic,"co-occurs",text(target),
                                source,origin,text(record))
        return self._record("observe",topic,"co-occurs",text(target),"import",record,text(record))

    def grade(self, source, record, correct):
        if type(correct) is not bool:
            raise ValueError("Grade must be boolean")
        return self._record("grade",source,"verification","right" if correct else "wrong",
                            "owner",record,text(record))

    def report(self, topic, value, source, origin, field="priority"):
        return self._record("report",topic,field,validate_value(field.strip(),value),source,origin,text(source))

    def note(self, topic, author, check, memo, reference):
        return self._record("note",topic,"handoff",dict(check=text(check,48),memo=text(memo,600)),
                            author,reference)

    def undo(self, event_id):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM events WHERE id=?",(event_id,)).fetchone()
            if not row:
                raise ValueError("No such event")
            version = db.execute("SELECT * FROM events WHERE slot=? ORDER BY id DESC LIMIT 2",(row["slot"],)).fetchall()
            if version[0]["id"] != event_id:
                raise ValueError("A later revision exists for this slot")
            prior = self.decode(version[1]) if len(version)>1 else dict(value=None,actor="owner",origin="undo")
            return self.append(db,row["slot"],row["kind"],row["topic"],row["field"],prior["value"],
                               prior["actor"],prior["origin"],event_id)

    def log(self, rev, model, item, context, proposal, status):
        with self.transaction() as db:
            return db.execute("""INSERT INTO decisions(revision,model,item,context,proposal,status)
                VALUES (?,?,?,?,?,?)""",(rev,model,compact(item),compact(context),compact(proposal),status)).lastrowid

    def decisions(self):
        with closing(self.connect()) as db:
            rows = db.execute("SELECT * FROM decisions ORDER BY id").fetchall()
        graph = self.graph()
        for row in rows:
            d = dict(row)
            for k in ("item","context","proposal"):
                d[k]=json.loads(d[k])
            current=graph.context(d["item"]["labels"])
            yield dict(d,stale=current!=d["context"], current=current)
