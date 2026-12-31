"""Local Fly controller. Check the organization and Sprite before every workload."""
import argparse
import json
import re
import subprocess
import sys


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check_billing(bill, org):
    require(bill.get("organization") == org and bill.get("billed_by_parent") is False,
            "Cannot verify the billing organization")
    require(str(bill.get("plan", "")).casefold() in ("free", "free plan"), "Free plan not verified")
    require(bill.get("card_on_file") is True, "Monthly Free allowance not verified")
    credits = bill.get("credits")
    require(isinstance(credits, list) and any(
        isinstance(c, dict) and c.get("name") == "Free Plan Credit"
        and type(c.get("remaining_cents")) is int and c["remaining_cents"] >= 100
        for c in credits), "Less than $1 of Free Plan Credit verified")
    period = bill.get("period")
    require(isinstance(period, dict) and "summary" not in bill.get("unavailable", [])
            and "usage" not in bill.get("unavailable", []), "Monthly usage unavailable")
    usage = period.get("usage_cents")
    require(type(usage) is int and 0 <= usage <= 400, "Less than $1 of $5 allowance verified")
    return usage


def check_limit(info, org, name):
    require(info.get("name") == name and info.get("organization") == org, "Wrong Sprite or owner")
    require((info.get("url_settings") or {}).get("auth") == "sprite", "Private URL required")
    limit = info.get("spend_limit")
    require(isinstance(limit, dict) and type(limit.get("amount_cents")) is int
            and limit["amount_cents"] == 100 and limit.get("reached") is False,
            "Require an active $1 monthly Sprite limit")
    usage = limit.get("month_spend_cents")
    require(type(usage) is int and 0 <= usage < 100, "Missing or exhausted Sprite estimate")
    return usage


def control(*args):
    out = subprocess.run(["fly", *args, "--json"], capture_output=True, check=True, timeout=75)
    data = json.loads(out.stdout)
    require(isinstance(data, dict), "Unexpected Fly response")
    return data


def guarded(org, name, operation, args):
    for identifier in (org, name):
        require(re.fullmatch(r"[a-z0-9][a-z0-9-]*", identifier), "Use exact lowercase names")
    org_usage = check_billing(control("billing", "-o", org), org)
    target = ["-o", org, "-s", name]
    usage = check_limit(control("sprites", "info", *target), org, name)
    print(f"Verified Free in {org} ({org_usage} cents used). {name} is private, "
          f"monthly limit 100 cents, estimate {usage} cents.", file=sys.stderr, flush=True)
    if operation == "check":
        require(not args, "check takes no arguments")
        return 0
    if operation in ("exec", "stream"):
        require(args, "A command is required")
        # A single HTTP POST can time out during the multi-GB download.
        transport = (["--http-post"] if operation == "exec" else
                     ["--no-stdin", "--no-port-forward", "--timeout", "12m"])
        cmd = ["exec", *transport, *target, "--", *args]
    else:
        require(operation in ("push", "pull") and len(args) == 2, "Two file paths required")
        require(all(p and not p.startswith("-") and ":" not in p for p in args),
                "Use simple paths without flags or Sprite prefixes")
        cmd = ["file", operation, *target, *args]
    return subprocess.call(["fly", "sprites", *cmd])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("org")
    cli.add_argument("sprite")
    cli.add_argument("operation", choices=["check", "exec", "stream", "push", "pull"])
    cli.add_argument("args", nargs=argparse.REMAINDER)
    options = cli.parse_args()
    try:
        sys.exit(guarded(options.org, options.sprite, options.operation, options.args))
    except (AttributeError, OSError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Preflight stopped the workload. {exc}")
