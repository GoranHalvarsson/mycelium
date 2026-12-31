"""Small read-only sample from the public Kubernetes issue tracker via Sprites 2."""
from datetime import datetime, timezone
import hashlib
import json
import re
import subprocess
from urllib import parse, request, error

from .agent import card
from .memory import compact

REPO = "kubernetes/kubernetes"
# One per queue in the example profile. Do not select labels on the basis of model output.
TOPICS = ("kind/bug", "sig/api-machinery", "lifecycle/frozen")
MAX_BYTES = 4_000_000


def digest(obj):
    return hashlib.sha256(compact(obj).encode()).hexdigest()


def gateway():
    try:
        result = subprocess.run(["sprite-env", "connectors", "find", "github"],
                                capture_output=True, timeout=12, check=True)
        doc = json.loads(result.stdout)
        if doc["match"] != "connected":
            raise ValueError
        url = doc["connector"]["gateway_base_url"].rstrip("/")
        if not re.fullmatch(r"http://sprite\.internal/v1/gateway/github(?:/[a-zA-Z0-9_-]+)?", url):
            raise ValueError
        return url
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        raise RuntimeError("Check the GitHub connector in this Sprite and its access policy.") from None


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_page(base, topic):
    query = parse.urlencode(dict(state="open", labels=topic, per_page=30,
                                 sort="updated", direction="desc"))
    path = f"/repos/{REPO}/issues?{query}"
    opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
    req = request.Request(base + path, method="GET", headers={
        "Accept": "application/vnd.github+json", "User-Agent": "Mycelium-handoff"})
    try:
        with opener.open(req, timeout=25) as response:
            if response.status != 200:
                raise RuntimeError("GitHub read failed")
            raw = response.read(MAX_BYTES + 1)
    except error.HTTPError as exc:
        raise RuntimeError(f"GitHub connector returned HTTP {exc.code}") from None
    except OSError:
        raise RuntimeError("GitHub gateway unavailable") from None
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversized GitHub page")
    records = json.loads(raw)
    if not isinstance(records, list):
        raise ValueError("Unexpected GitHub response")
    return records, dict(path=path, count=len(records), sha256=hashlib.sha256(raw).hexdigest())


def pair(records, topic, used):
    """First two distinct open issues. Retain the requested label only."""
    items = []
    for row in records:
        if not isinstance(row, dict) or "pull_request" in row or row.get("state") != "open":
            continue
        if type(row.get("number")) is not int or row["number"] <= 0:
            continue
        if not isinstance(row.get("labels"), list):
            continue
        if topic not in [label.get("name") for label in row["labels"] if isinstance(label, dict)]:
            continue
        try:
            item = card(dict(number=row["number"], title=row.get("title"), labels=[topic]))
        except ValueError:
            continue
        keys = {item["number"], item["title"].casefold()}
        if used.intersection(keys):
            continue
        used.update(keys)
        items.append(item)
        if len(items) == 2:
            return dict(example=items[1], issue=items[0])
    raise ValueError(f"Need two distinct open issues for {topic}. No fallback to archived data.")


def snapshot(live, examples):
    groups, pages, used = [], [], set()
    if live:
        base = gateway()
        for topic in TOPICS:
            rows, receipt = read_page(base, topic)
            groups.append(pair(rows, topic, used))
            pages.append(receipt)
    else:
        data = json.loads((examples / "issues.json").read_text(encoding="utf-8"))
        for topic in TOPICS:
            def select(key):
                return next(item for item in map(card, data[key]) if item["labels"] == [topic])
            groups.append(dict(example=select("train"), issue=select("test")))
    return dict(repository=REPO, source="sprite-github" if live else "archive",
                sampled_at=datetime.now(timezone.utc).isoformat(), pages=pages,
                groups=groups, sha256=digest(groups))
