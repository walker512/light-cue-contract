"""Offline preflight for a fictional multi-screen timing contract."""
import argparse
from bisect import bisect_right
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", re.ASCII)
LIMIT = 1024 * 1024
HORIZON = 86_400_000


class Invalid(ValueError):
    """Input is not a supported cue contract."""


def shape(obj, fields):
    if not isinstance(obj, dict) or set(obj) != set(fields.split()):
        raise Invalid("unexpected fields")
    return obj


def ident(value):
    if not isinstance(value, str) or not IDENT.fullmatch(value):
        raise Invalid("invalid identifier")
    return value


def number(value, low=0, high=HORIZON):
    if type(value) is not int or not low <= value <= high:
        raise Invalid("expected integer in range")
    return value


def bounded(value, minimum, maximum):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise Invalid("collection outside limits")
    return value


def unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise Invalid("duplicate JSON key")
        out[key] = value
    return out


def no_constant(_):
    raise Invalid("non-finite JSON value")


def read(path):
    if path.is_symlink() or not path.is_file():
        raise Invalid("expected a regular input file")
    with path.open("rb") as file:
        raw = file.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise Invalid("input too large")
    return raw, json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=no_constant)


def parse(data):
    shape(data, "schema length_ms total_budget screens assets cues")
    if data["schema"] != "light-cue-contract/v1":
        raise Invalid("unsupported version")
    length, global_budget = number(data["length_ms"],1),number(data["total_budget"],1,10**6)
    screens, assets, cues = {}, {}, {}
    for screen in bounded(data["screens"], 1, 48):
        shape(screen, "id budget available")
        key = ident(screen["id"])
        if key in screens:
            raise Invalid("duplicate screen")
        windows = []
        for window in bounded(screen["available"],0,100):
            start,end = (number(i,0,length) for i in bounded(window,2,2))
            if start >= end or (windows and start < windows[-1][1]):
                raise Invalid("availability windows must be sorted, disjoint and positive")
            if windows and start == windows[-1][1]:
                windows[-1] = windows[-1][0],end
            else:
                windows.append((start,end))
        screens[key] = number(screen["budget"],1,10**6),windows
    for asset in bounded(data["assets"], 1, 500):
        shape(asset, "id duration_ms")
        key = ident(asset["id"])
        if key in assets:
            raise Invalid("duplicate asset")
        assets[key] = number(asset["duration_ms"],1)
    for cue in bounded(data["cues"], 1, 2000):
        shape(cue, "id screen layer asset in_ms start_ms end_ms cost")
        key = ident(cue["id"])
        if key in cues:
            raise Invalid("duplicate cue")
        screen, layer, asset = (ident(cue[f]) for f in ("screen","layer","asset"))
        start, end, offset = number(cue["start_ms"],0,length), number(cue["end_ms"],0,length),number(cue["in_ms"])
        cost = number(cue["cost"],1,10**6)
        if screen not in screens or asset not in assets or end <= start:
            raise Invalid("unknown screen/asset or nonpositive cue length")
        cues[key] = (screen,layer,asset,start,end,offset,cost)
    return global_budget,screens,assets,cues


def compress(segments, code, screen, layer, first, last, active, cost=None, limit=None):
    key = (code,screen,layer,tuple(sorted(active)),cost,limit)
    spans = segments.setdefault(key, [])
    if spans and spans[-1][1] == first:
        spans[-1][1] = last
    else:
        spans.append([first,last])


def check(document):
    budget,screens,assets,cues = parse(document)
    starts = {k:[a for a,_ in v[1]] for k,v in screens.items()}
    segments, events = {}, defaultdict(lambda:[[],[]])
    for key,(screen,layer,asset,start,end,offset,cost) in cues.items():
        windows = screens[screen][1]
        position = bisect_right(starts[screen],start)-1
        if position < 0 or end > windows[position][1]:
            compress(segments,"screen_unavailable",screen,layer,start,end,[key])
        if offset + end - start > assets[asset]:
            compress(segments,"asset_overrun",screen,layer,start,end,[key])
        events[start][1].append(key)
        events[end][0].append(key)

    active, by_screen, by_layer, used, total = set(),defaultdict(set),defaultdict(set),defaultdict(int),0
    points = sorted(events)
    for left,right in zip(points,points[1:]):
        exits, enters = events[left]
        for key in exits + enters:
            screen,layer,*_,cost = cues[key]
            direction = -1 if key in active else 1
            if direction == 1:
                active.add(key)
                by_screen[screen].add(key)
                by_layer[screen,layer].add(key)
            else:
                active.remove(key)
                by_screen[screen].remove(key)
                by_layer[screen,layer].remove(key)
            total += direction*cost
            used[screen] += direction*cost
        if total > budget:
            compress(segments,"show_budget_exceeded",None,None,left,right,active,total,budget)
        for screen,value in used.items():
            if value > screens[screen][0]:
                compress(segments,"screen_budget_exceeded",screen,None,left,right,by_screen[screen],value,screens[screen][0])
        for (screen,layer),keys in by_layer.items():
            if len(keys)>1:
                compress(segments,"layer_collision",screen,layer,left,right,keys)
    findings = []
    for (code,screen,layer,active,cost,limit),spans in segments.items():
        for first,last in spans:
            items = {"code":code,"start_ms":first,"end_ms":last,"cue_count":len(active),"cues":list(active[:24])}
            if len(active)>24:
                items["additional_cues"]=len(active)-24
            if screen is not None:
                items["screen"]=screen
            if layer is not None:
                items["layer"]=layer
            if cost is not None:
                items.update(cost=cost,limit=limit)
            findings.append(items)
    findings.sort(key=lambda item:(item["start_ms"],item["end_ms"],item["code"],item.get("screen",""),item.get("layer",""),item["cues"]))
    index = [{"cue":k,"screen":v[0],"start_ms":v[3],"end_ms":v[4]} for k,v in sorted(cues.items())]
    return {"schema":"light-cue-report/v1","status":"blocked" if findings else "pass",
            "cue_index":index,"finding_count":len(findings),"findings":findings[:2000],
            "findings_truncated":len(findings)>2000}


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract",type=Path)
    args = parser.parse_args(argv)
    try:
        raw, payload = read(args.contract)
        result = check(payload)
        result["input_sha256"] = sha256(raw).hexdigest()
        print(json.dumps(result,indent=2))
        return 0 if result["status"]=="pass" else 1
    except (ValueError,OSError,RecursionError):
        print("Invalid or unreadable cue contract.",file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(cli())
