"""Replay 2026: one person's year with their coding agents, built from the ledger.

Everything here is computed on this machine from the same aggregates the dashboard
reads (this device's ledger plus the copies paired devices shared). The page draws the
chapters, the share cards and the video itself; this module only decides what is true:
counts, dates, which project is which, and how complete the token figures are.

Project identity: a recorded working directory is the identity where one exists. Two
folders that happen to share a name stay two projects. Paired devices export no working
directories, so their projects are keyed by device and label and never joined to this
device's folders. See docs/replay.md.
"""

from collections import Counter, defaultdict
from datetime import date, timedelta
import hashlib
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request

YEAR = 2026
START = date(YEAR, 1, 1)
END = date(YEAR, 12, 31)
# Every ledger date is its own device's local date. Time zones lie up to 26 hours
# apart, so a paired device can already be two dates past this one's today.
AHEAD_DAYS = 2
TOKEN_FIELDS = ("in", "out", "cr", "cc")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
BANDS = ("nights", "mornings", "afternoons", "evenings")
TOOL_NAMES = {
    "claude": "Claude Code", "codex": "Codex", "copilot": "Copilot", "cursor": "Cursor",
    "claude-desktop": "Claude Desktop", "opencode": "OpenCode", "hermes": "Hermes Agent",
    "openclaw": "OpenClaw", "antigravity": "Antigravity",
}
# Labels a parser uses when there is no project folder at all.
NOT_PROJECTS = {"", "(unknown)", "unknown", "(other)", "(user)", "user", "(none)", "none",
                "(no cwd)", "(no folder)", "unassigned", "claude desktop", "opencode"}
_STATES = ("recorded", "partial", "unavailable")
DEVICE_STATES = ("off", "update", "offline")
LABEL_LIMIT = 100


def display_text(value, limit=LABEL_LIMIT):
    """One line, printable characters only, at most `limit` characters."""
    if not isinstance(value, str):
        return ""
    clean = " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())
    return clean[:limit].strip()


def _leaf(path):
    parts = [p for p in re.split(r"[/\\]", path or "") if p]
    return parts[-1] if parts else ""


def _norm_path(path):
    """Compare recorded folders the way their filesystem would."""
    if not isinstance(path, str) or not path.strip():
        return ""
    p = path.strip().replace("\\", "/")
    while len(p) > 1 and p.endswith("/") and not re.fullmatch(r"[A-Za-z]:/", p):
        p = p[:-1]
    if re.match(r"^[A-Za-z]:/", p) or p.startswith("//"):
        p = p.casefold()        # Windows paths are case-insensitive
    return p


def _count(value):
    if type(value) is int:
        return max(0, value)
    if type(value) is float and value > 0 and value.is_integer():
        return int(value)
    return 0


def _seconds(value):
    return float(value) if type(value) in (int, float) and value == value and 0 < value < 1e9 else 0.0


def _is_project(label):
    return bool(label) and label.casefold() not in NOT_PROJECTS and not label.startswith("OpenClaw · ")


def _status_map(agg):
    """Per "date\\tmodel" usage quality where a source records it (Antigravity, Cursor)."""
    source = agg.get("source")
    if source != "antigravity":
        return None, None
    summary = agg.get("antigravity") if isinstance(agg.get("antigravity"), dict) else {}
    per_key = {}
    raw = summary.get("record_availability")
    if isinstance(raw, dict):
        for key, fields in list(raw.items())[:20_000]:
            if isinstance(key, str) and isinstance(fields, dict):
                states = [s for s in fields.values() if s in _STATES]
                if states:
                    per_key[key] = _combine(states)
    overall = summary.get("usage_status") if summary.get("usage_status") in _STATES else None
    return per_key, overall


def _combine(states):
    states = [s for s in states if s in _STATES]
    if not states:
        return None
    if all(s == "recorded" for s in states):
        return "recorded"
    if all(s == "unavailable" for s in states):
        return "unavailable"
    return "partial"


def _buckets(agg):
    """(project label, working directory, records) per session where a file holds several."""
    sessions = agg.get("sessions", [])
    if sessions and all(isinstance(s, dict) and "records" in s for s in sessions):
        return [(s.get("project") or agg.get("project") or "", s.get("cwd") or agg.get("cwd"),
                 s["records"]) for s in sessions]
    return [(agg.get("project") or "", agg.get("cwd"), agg.get("records", {}))]


def window(today):
    """The last date Replay reads on `today`: this device's today, plus the dates a
    paired device in a later time zone may already have reached."""
    return min(END, today + timedelta(days=AHEAD_DAYS))


def collect(files, local_device, home=None, through=None, copies=()):
    """Flatten ledger aggregates into 2026 day rows with a project identity each.

    `files` are aggregates after the dashboard's own de-duplication and display
    aliases (the same list /api/data is built from). `copies` are other devices'
    years in the `portable()` form ({"device": id, "data": ...}), for devices reached
    some other way than pairing. Returns the rows, the hourly activity and courtesy
    counts of every device that shares them (each in its own local time), which
    devices those came from, the resolved project labels and this device's project
    folders (for the open-source lookup)."""
    through = through or END
    first, last = START.isoformat(), min(END, through).isoformat()
    home_key = _norm_path(home) if home else ""
    raw_rows = []
    hourly = defaultdict(lambda: [0, 0])
    courtesy = defaultdict(lambda: [0, 0, 0])
    hourly_devices, courtesy_devices = set(), set()
    for agg in files:
        if not isinstance(agg, dict):
            continue
        source = agg.get("source")
        if not isinstance(source, str) or not source:
            continue
        device = agg.get("_device") or local_device
        remote = device != local_device
        per_key, overall = _status_map(agg)
        for label, cwd, bucket in _buckets(agg):
            label = display_text(label)
            ident = None
            if _is_project(label):
                folder = _norm_path(cwd) if isinstance(cwd, str) else ""
                if remote or not folder or source == "claude-desktop":
                    ident = ("label", device, label.casefold())
                elif folder != home_key:
                    ident = ("cwd", device, folder)
            if not isinstance(bucket, dict):
                continue
            for key, r in bucket.items():
                if not isinstance(key, str) or not isinstance(r, dict):
                    continue
                day, _, model = key.partition("\t")
                if not first <= day <= last or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                    continue
                row = {k: _count(r.get(k)) for k in (*TOKEN_FIELDS, "user", "asst", "req")}
                row["active"] = _seconds(r.get("active"))
                if not any(row.values()):
                    continue
                status = None
                if source == "cursor":
                    status = r.get("usage_status") if r.get("usage_status") in _STATES else None
                elif per_key is not None:
                    status = per_key.get(key) or overall
                tokens = sum(row[k] for k in TOKEN_FIELDS)
                exact = r.get("exact") if isinstance(r.get("exact"), dict) else None
                estimated = (source == "copilot" and model != "(user)" and tokens
                             and sum(_count((exact or {}).get(k)) for k in TOKEN_FIELDS) < tokens)
                missing = (status in ("partial", "unavailable")
                           or (model != "(user)" and not tokens and (row["asst"] or row["req"])))
                raw_rows.append({"date": day, "source": source, "device": device, "ident": ident,
                                 "label": label, "cwd": _norm_path(cwd) if isinstance(cwd, str) else "",
                                 "missing": bool(missing), "estimated": bool(estimated), **row})
        # A paired device's copy carries these too (courtesy since this release).
        raw_hourly = agg.get("hourly")
        for key, v in (raw_hourly.items() if isinstance(raw_hourly, dict) else ()):
            day, _, hour = str(key).partition("\t")
            if first <= day <= last and hour.isdigit() and 0 <= int(hour) < 24 and isinstance(v, dict):
                slot = hourly[(day, int(hour))]
                slot[0] += _count(v.get("tokens"))
                slot[1] += _count(v.get("msgs"))
                if slot[0] or slot[1]:
                    hourly_devices.add(device)
        raw_courtesy = agg.get("courtesy")
        for day, counts in (raw_courtesy.items() if isinstance(raw_courtesy, dict) else ()):
            if (isinstance(day, str) and first <= day <= last and isinstance(counts, list)
                    and len(counts) == 3):
                for i in range(3):
                    courtesy[day][i] += _count(counts[i])
                if _count(counts[0]):
                    courtesy_devices.add(device)
    for copy in copies or ():
        _add_copy(copy, first, last, raw_rows, hourly, courtesy, hourly_devices, courtesy_devices)
    rows, labels, folders = _resolve(raw_rows, local_device)
    return {"rows": rows, "hourly": dict(hourly), "courtesy": dict(courtesy),
            "hourly_devices": sorted(d for d in hourly_devices if isinstance(d, str)),
            "courtesy_devices": sorted(d for d in courtesy_devices if isinstance(d, str)),
            "labels": labels, "folders": folders}


# ---------------------------------------------------------------------------
# A device's year in portable form, for devices reached some other way than
# pairing (a downstream build reaches the devices on its own account). See
# docs/replay.md, "Devices reached another way".
# ---------------------------------------------------------------------------
PORTABLE_FORMAT = 1
PORTABLE_MAX_ROWS = 40_000
PORTABLE_MAX_PROJECTS = 2_000
SEEN_MIN, SEEN_MAX = 64, 4096
_COPY_COUNTS = (*TOKEN_FIELDS, "user", "asst", "req")
_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_SOURCE_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SEEN_RE = re.compile(r"[0-9a-f]{16}")


def conversation_ids(files):
    """A fingerprint per conversation: its tool and the id in its log's file name,
    the same on every device that holds that log. Two copies that share many hold
    the same logs: two apps on one machine, or one device reached two ways."""
    out = set()
    for agg in files:
        if not isinstance(agg, dict) or not isinstance(agg.get("source"), str):
            continue
        match = _UUID_RE.search(_leaf(agg.get("path") if isinstance(agg.get("path"), str) else ""))
        if match:
            out.add(hashlib.sha256(f"{agg['source']}:{match.group(0).lower()}".encode()).hexdigest()[:16])
    return out


def _sampled(ids, rate):
    return {i for i in ids if isinstance(i, str) and _SEEN_RE.fullmatch(i) and int(i[:8], 16) % rate == 0}


def seen_sample(ids):
    """Every `rate`-th fingerprint, chosen by value so any holder of the same logs
    picks the same ones: enough to recognise them, never the whole list."""
    rate = 1
    while rate < 1024 and len(_sampled(ids, rate * 2)) >= SEEN_MIN:
        rate *= 2
    return rate, sorted(_sampled(ids, rate))[:SEEN_MAX]


def same_logs(seen, rate, ids, ids_rate=1):
    """Whether a sample `seen` (every `rate`-th) and the fingerprints `ids` (every
    `ids_rate`-th) come from the same logs: a quarter of the smaller side is shared."""
    if type(rate) is not int or type(ids_rate) is not int or not 1 <= rate <= 1024 or not 1 <= ids_rate <= 1024:
        return False
    step = max(rate, ids_rate)
    mine, theirs = _sampled(ids, step), _sampled(seen if isinstance(seen, (list, set)) else (), step)
    shared = len(mine & theirs)
    return shared > 0 and shared * 4 >= min(len(mine), len(theirs))


def portable(files, local_device, home=None, through=None):
    """This device's own year as another of the owner's devices adds it to its
    Replay: counts per day, tool and project, the hours and the please/thank-you
    counts. No folders, file names, session titles, branches or prompts: a project
    travels as its label only, under an id that means nothing outside this copy.
    `device` is this device's pairing id, so a device paired here too isn't counted twice."""
    last = min(END, through or END)
    data = collect(files, local_device, home=home, through=last)
    labels = data["labels"]
    order = sorted({r["project"] for r in data["rows"] if r["project"]},
                   key=lambda p: (labels.get(p, {}).get("label", "").casefold(), p))[:PORTABLE_MAX_PROJECTS]
    ids = {p: f"p{n}" for n, p in enumerate(order, 1)}
    merged = {}
    for r in data["rows"]:
        key = (r["date"], r["source"], ids.get(r["project"], ""), r["missing"], r["estimated"])
        slot = merged.setdefault(key, dict.fromkeys((*_COPY_COUNTS, "active"), 0))
        for k in _COPY_COUNTS:
            slot[k] += r[k]
        slot["active"] += r["active"]
    rows = []
    for (day, source, project, missing, estimated), counts in sorted(merged.items()):
        counts["active"] = round(counts["active"], 1)
        rows.append({"date": day, "source": source, "project": project, "missing": missing,
                     "estimated": estimated, **{k: v for k, v in counts.items() if v}})
    rate, seen = seen_sample(conversation_ids(files))
    return {"format": PORTABLE_FORMAT, "through": last.isoformat(), "device": local_device,
            "projects": {ids[p]: labels[p]["label"] for p in order},
            "rows": rows[:PORTABLE_MAX_ROWS],
            "hourly": {f"{d}\t{h}": v for (d, h), v in sorted(data["hourly"].items())},
            "courtesy": dict(sorted(data["courtesy"].items())),
            "seen": seen, "seen_rate": rate}


def _add_copy(copy, first, last, raw_rows, hourly, courtesy, hourly_devices, courtesy_devices):
    """Another device's portable year, checked field by field: it came over a network."""
    data = copy.get("data") if isinstance(copy, dict) else None
    device = copy.get("device") if isinstance(copy, dict) else None
    if (not isinstance(data, dict) or data.get("format") != PORTABLE_FORMAT
            or not isinstance(device, str) or not device):
        return
    projects = data.get("projects") if isinstance(data.get("projects"), dict) else {}
    rows = data.get("rows") if isinstance(data.get("rows"), list) else []
    for r in rows[:PORTABLE_MAX_ROWS]:
        if not isinstance(r, dict):
            continue
        day, source, project = r.get("date"), r.get("source"), r.get("project", "")
        if (not isinstance(day, str) or not _DAY_RE.fullmatch(day) or not first <= day <= last
                or not isinstance(source, str) or not _SOURCE_RE.fullmatch(source)
                or not isinstance(project, str) or len(project) > 16):
            continue
        counts = {k: _count(r.get(k)) for k in _COPY_COUNTS}
        counts["active"] = _seconds(r.get("active"))
        if not any(counts.values()):
            continue
        label = display_text(projects.get(project)) if project else ""
        raw_rows.append({"date": day, "source": source, "device": device,
                         "ident": ("copy", device, project) if project and _is_project(label) else None,
                         "label": label, "cwd": "", "missing": r.get("missing") is True,
                         "estimated": r.get("estimated") is True, **counts})
    raw_hourly = data.get("hourly") if isinstance(data.get("hourly"), dict) else {}
    for key, v in list(raw_hourly.items())[:20_000]:
        day, _, hour = str(key).partition("\t")
        if (_DAY_RE.fullmatch(day) and first <= day <= last and hour.isdigit() and int(hour) < 24
                and isinstance(v, list) and len(v) == 2 and (_count(v[0]) or _count(v[1]))):
            slot = hourly[(day, int(hour))]
            slot[0] += _count(v[0])
            slot[1] += _count(v[1])
            hourly_devices.add(device)
    raw_courtesy = data.get("courtesy") if isinstance(data.get("courtesy"), dict) else {}
    for day, counts in list(raw_courtesy.items())[:400]:
        if (isinstance(day, str) and _DAY_RE.fullmatch(day) and first <= day <= last
                and isinstance(counts, list) and len(counts) == 3):
            for i in range(3):
                courtesy[day][i] += _count(counts[i])
            if _count(counts[0]):
                courtesy_devices.add(device)


def _resolve(raw_rows, local_device):
    """Join identities only where the ledger itself says they are the same folder."""
    folders = defaultdict(set)              # (device, label) -> cwd identities
    for row in raw_rows:
        ident = row["ident"]
        if ident and ident[0] == "cwd":
            folders[(ident[1], row["label"].casefold())].add(ident)
    alias = {}
    for (device, label), idents in folders.items():
        # A folder whose own name differs from its label was renamed by an explicit
        # display alias: the person said it is that project, so it joins the one
        # folder that really has the name (when exactly one does). Two renamed
        # folders that had the same name are still two folders: they stay apart.
        native = {i for i in idents if _leaf(i[2]).casefold() == label}
        renamed = idents - native
        names = Counter(_leaf(i[2]).casefold() for i in renamed)
        joinable = sorted(i for i in renamed if names[_leaf(i[2]).casefold()] == 1)
        if not joinable:
            continue
        target = next(iter(native)) if len(native) == 1 else joinable[0]
        for ident in joinable:
            alias[ident] = target
    for row in raw_rows:
        ident = row["ident"]
        if ident and ident[0] == "cwd":
            row["ident"] = alias.get(ident, ident)
    for row in raw_rows:
        ident = row["ident"]
        if ident and ident[0] == "label" and ident[1] == local_device:
            # This device without a folder (an editor that records only a workspace
            # name): it belongs to a folder only if this device has exactly one.
            matches = {alias.get(i, i) for i in folders.get((ident[1], ident[2]), ())}
            if len(matches) == 1:
                row["ident"] = next(iter(matches))
    # Names: the recorded label, plus what tells two same-named projects apart.
    by_label = defaultdict(set)
    label_of = {}
    folder_of = {}
    for row in raw_rows:
        ident = row["ident"]
        if not ident:
            continue
        label_of.setdefault(ident, row["label"])
        if ident[0] == "cwd":
            folder_of[ident] = ident[2]
        by_label[row["label"].casefold()].add(ident)
    labels = {}
    for idents in by_label.values():
        for ident in idents:
            base = label_of[ident]
            if len(idents) == 1:
                labels[ident] = {"label": base, "detail": ""}
            elif ident[0] == "cwd" and any(i[0] == "cwd" and i != ident for i in idents):
                labels[ident] = {"label": base, "detail": _distinguish(folder_of[ident],
                                 [folder_of[i] for i in idents if i[0] == "cwd" and i != ident])}
            else:               # only another device has a project by this name
                labels[ident] = {"label": base, "detail": "", "device": ident[1]}
    rows = []
    for row in raw_rows:
        ident = row.pop("ident")
        row.pop("cwd", None)
        row["project"] = _project_id(ident) if ident else ""
        rows.append(row)
    local_folders = {_project_id(i): f for i, f in folder_of.items() if i[1] == local_device}
    return rows, {_project_id(i): v for i, v in labels.items()}, local_folders


def _distinguish(folder, others):
    """The shortest run of parent folders that sets this folder apart."""
    parts = [p for p in folder.split("/") if p][:-1]
    for depth in range(1, len(parts) + 1):
        tail = "/".join(parts[-depth:])
        if not any("/".join([p for p in o.split("/") if p][:-1][-depth:]) == tail for o in others):
            return display_text(tail, 60)
    return display_text("/".join(parts[-2:]), 60) if parts else ""


def _project_id(ident):
    return "p" + hashlib.sha256(json.dumps(ident).encode("utf-8")).hexdigest()[:12]


def _streak(dates):
    best = {"days": 0, "first": None, "last": None}
    previous, length, first = None, 0, None
    for label in dates:
        day = date.fromisoformat(label)
        if previous is None or (day - previous).days != 1:
            first, length = label, 0
        length += 1
        if length > best["days"]:
            best = {"days": length, "first": first, "last": label}
        previous = day
    return best


def _week(rows, complete_through, names):
    weeks = defaultdict(list)
    for row in rows:
        day = date.fromisoformat(row["date"])
        monday = day - timedelta(days=day.weekday())
        if monday >= START and monday + timedelta(days=6) <= complete_through:
            weeks[monday].append(row)
    if len(weeks) < 4:
        return None
    monday = min(weeks, key=lambda d: (-sum(r["user"] for r in weeks[d]), d))
    days = Counter()
    by_project = defaultdict(Counter)
    for row in weeks[monday]:
        days[row["date"]] += row["user"]
        if row["project"] and row["user"]:
            by_project[row["project"]][row["date"]] += row["user"]
    total = sum(days.values())
    if not total:
        return None
    project = min(by_project, key=lambda p: (-sum(by_project[p].values()), names.get(p, ""), p), default="")
    featured = by_project.get(project, Counter())
    labels = [(monday + timedelta(days=i)).isoformat() for i in range(7)]
    return {"first": labels[0], "last": labels[-1], "prompts": total, "project": project,
            "project_prompts": sum(featured.values()),
            "days": [{"date": d, "prompts": days[d], "featured": featured[d]} for d in labels]}


def _rhythm(hourly):
    bands = defaultdict(set)
    for (day, hour), (tokens, msgs) in hourly.items():
        if tokens or msgs:
            bands[hour // 6].add(date.fromisoformat(day))
    observed = set().union(*bands.values()) if bands else set()
    if len(observed) < 20 or (max(observed) - min(observed)).days < 28:
        return None
    band, dates = min(bands.items(), key=lambda item: (-len(item[1]), item[0]))
    weekday_counts = Counter(d.weekday() for d in dates)
    weekday = min(weekday_counts, key=lambda d: (-weekday_counts[d], d))
    coverage = Counter(d.weekday() for d in observed)
    if min(coverage[i] for i in range(7)) < 3 or weekday_counts[weekday] < 5:
        return None
    return {"count": weekday_counts[weekday], "weekday": WEEKDAYS[weekday], "band": BANDS[band]}


def _where(device_ids, local_device):
    """Which devices a count came from, for "… on this device" and the like."""
    ids = set(device_ids or ()) or {local_device}
    if len(ids) > 1:
        return "many", len(ids)
    return ("this" if local_device in ids else "other"), 1


def _devices_shown(devices, local_device, last_days):
    """Every device Replay knows of, whether its usage is in the film and its last
    active day there: a paired device that didn't answer is in up to its last copy."""
    out = []
    for d in devices or ():
        if not isinstance(d, dict) or not isinstance(d.get("id"), str):
            continue
        local = d["id"] == local_device
        synced = d.get("synced")
        # Why a device reached another way has nothing newer: it shares nothing
        # ("off"), it didn't answer although it was online lately ("update"), or it
        # hasn't been online ("offline").
        status = d.get("status") if d.get("status") in DEVICE_STATES and not local else None
        out.append({"id": d["id"],
                    "name": display_text(d.get("name") or "", 40) or ("This device" if local else "Other device"),
                    "local": local, "included": d["id"] in last_days, "last_day": last_days.get(d["id"]),
                    "synced": synced if isinstance(synced, (int, float)) and not local else None,
                    "unreachable": bool(d.get("error")) and not local, "status": status})
    return out


def profile(rows, hourly, courtesy, labels, devices, local_device, today, open_source=None,
            hourly_devices=None, courtesy_devices=None):
    """The facts each chapter and share card shows. Plain data, no wording."""
    # Replay covers the year up to the day it is watched, or later where a paired
    # device's own date already is.
    dates = sorted({r["date"] for r in rows})
    through = min(END, today)
    if dates:
        through = max(through, date.fromisoformat(dates[-1]))
    if not dates:
        return {"year": YEAR, "empty": True, "through": through.isoformat(), "chapters": []}
    names = {pid: v["label"] for pid, v in labels.items()}
    by_tool = defaultdict(set)
    by_project = defaultdict(set)
    for row in rows:
        by_tool[row["source"]].add(row["date"])
        if row["project"]:
            by_project[row["project"]].add(row["date"])
    project = min(by_project, key=lambda p: (-len(by_project[p]), names.get(p, "").casefold(), p), default="")
    tools = [{"id": t, "label": TOOL_NAMES.get(t, t.replace("-", " ").title()), "days": len(by_tool[t])}
             for t in sorted(by_tool, key=lambda t: (-len(by_tool[t]), t))]
    device_ids = sorted({r["device"] for r in rows})
    last_days = {}
    for r in rows:
        if r["date"] > last_days.get(r["device"], ""):
            last_days[r["device"]] = r["date"]
    known = {d.get("id"): d for d in devices if isinstance(d, dict)}
    prompts = sum(r["user"] for r in rows)
    tokens = sum(sum(r[k] for k in TOKEN_FIELDS) for r in rows)
    missing = [r for r in rows if r["missing"]]
    estimated = [r for r in rows if r["estimated"]]
    tool_label = lambda t: TOOL_NAMES.get(t, t.replace("-", " ").title())
    coverage = {
        "complete": not missing and not estimated,
        "missing_tools": sorted({tool_label(r["source"]) for r in missing}),
        "missing_days": len({r["date"] for r in missing}),
        "estimated_tools": sorted({tool_label(r["source"]) for r in estimated}),
        "days_with_tokens": len({r["date"] for r in rows if any(r[k] for k in TOKEN_FIELDS)}),
    }
    p = {
        "year": YEAR, "empty": False, "through": through.isoformat(), "dates": dates,
        "devices": len(device_ids),
        "device_names": [display_text((known.get(d) or {}).get("name") or "", 40) for d in device_ids],
        "tools": tools, "streak": _streak(dates), "prompts": prompts, "tokens": tokens,
        "cache_reads": sum(r["cr"] for r in rows),
        "active_seconds": round(sum(r["active"] for r in rows)),
        "token_coverage": coverage,
        "projects": {},
        "project": None,
        "week": _week(rows, min(END, today - timedelta(days=1)), names),
        "rhythm": _rhythm(hourly),
        "device_list": _devices_shown(devices, local_device, last_days),
        "courtesy": None,
        "open_source": None,
    }
    if project:
        p["project"] = {"id": project, "days": len(by_project[project]), "dates": sorted(by_project[project])}
    active = set(dates)
    days_in_year = [d for d in courtesy if d in active]
    readable = sum(courtesy[d][0] for d in days_in_year)
    if readable and readable <= prompts:
        please = sum(courtesy[d][1] for d in days_in_year)
        thanks = sum(courtesy[d][2] for d in days_in_year)
        local = known.get(local_device) or {}
        mac = str(local.get("os", "")).casefold().startswith(("mac", "darwin"))
        kind, n = _where(courtesy_devices, local_device)
        scope = (("this Mac" if mac else "this device") if kind == "this" else
                 f"your {n} devices" if kind == "many" else "your other device")
        p["courtesy"] = {"prompts": readable, "please": please, "thank_you": thanks, "scope": scope}
    if open_source:
        p["open_source"] = open_source
    shown = {project} if project else set()
    if p["rhythm"]:
        kind, n = _where(hourly_devices, local_device)
        p["rhythm"]["where"] = ("on this device" if kind == "this" else
                                f"across your {n} devices" if kind == "many" else "on your other device")
    if p["week"] and p["week"]["project"]:
        shown.add(p["week"]["project"])
    for pid in shown:
        entry = dict(labels.get(pid) or {"label": "", "detail": ""})
        if entry.get("device"):
            entry["detail"] = display_text((known.get(entry.pop("device")) or {}).get("name") or "", 40)
        p["projects"][pid] = entry
    p["chapters"] = chapters(p)
    return p


def chapters(p):
    keys = ["welcome", "days"]
    if p.get("project") and p["project"]["days"] >= 5:
        keys.append("project")
    elif p["tools"]:
        keys.append("tool")
    if p.get("week"):
        keys.append("week")
    if p.get("open_source") and p["open_source"].get("repositories"):
        keys.append("open_source")
    if p["streak"]["days"] >= 3:
        keys.append("streak")
    if p["tokens"]:
        keys.append("tokens")
    if p["active_seconds"] >= 86400:
        keys.append("active_time")
    c = p.get("courtesy")
    if c and c["prompts"] and (c["please"] or c["thank_you"]):
        keys.append("courtesy")
    return keys + ["bento"]


# ---------------------------------------------------------------------------
# Open source: which of the projects' GitHub repositories are public with a license.
# Asked when a Replay is made (refresh_open_source): the repository names go to
# api.github.com, unauthenticated; the answers are kept and asked again after a day.
# ---------------------------------------------------------------------------
_SLUG = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_OS_LOCK = threading.Lock()
OPEN_SOURCE_FILE = "replay-open-source.json"


def git_origin(folder):
    """github.com owner/repo of a checkout's origin, read from its own config file."""
    if not isinstance(folder, str) or not folder:
        return None
    path = folder
    for _ in range(40):
        dot = os.path.join(path, ".git")
        config = None
        try:
            if os.path.isdir(dot):
                config = os.path.join(dot, "config")
            elif os.path.isfile(dot):
                with open(dot, encoding="utf-8", errors="replace") as fh:
                    pointer = fh.read(4096).strip()
                if pointer.startswith("gitdir:"):
                    gitdir = pointer[7:].strip()
                    gitdir = gitdir if os.path.isabs(gitdir) else os.path.join(path, gitdir)
                    common = os.path.join(gitdir, "commondir")
                    if os.path.isfile(common):
                        with open(common, encoding="utf-8", errors="replace") as fh:
                            rel = fh.read(4096).strip()
                        gitdir = rel if os.path.isabs(rel) else os.path.join(gitdir, rel)
                    config = os.path.join(gitdir, "config")
        except OSError:
            return None
        if config:
            return _origin_from_config(config)
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent
    return None


def _origin_from_config(config):
    try:
        with open(config, encoding="utf-8", errors="replace") as fh:
            text = fh.read(200_000)
    except OSError:
        return None
    section = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            section = line
            continue
        if section and re.fullmatch(r'\[remote\s+"origin"\]', section) and line.startswith("url"):
            _, _, url = line.partition("=")
            return github_slug(url.strip())
    return None


def github_slug(url):
    if not isinstance(url, str):
        return None
    m = (re.fullmatch(r"git@github\.com:([^?#\s]+?)(?:\.git)?/?", url)
         or re.fullmatch(r"(?:https|ssh|git)://(?:[^@/\s]+@)?github\.com(?::\d+)?/([^?#\s]+?)(?:\.git)?/?", url))
    if not m:
        return None
    slug = m.group(1)
    return slug if _SLUG.fullmatch(slug) else None


def load_open_source(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        import sys
        sys.stderr.write(f"[replay] open-source results unreadable: {type(error).__name__}\n")
        return None
    if not isinstance(data, dict) or not isinstance(data.get("repos"), dict):
        return None
    return data


def save_open_source(path, data):
    root = os.path.dirname(path) or "."
    os.makedirs(root, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".replay-", suffix=".tmp", dir=root)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_repository(slug, opener=None, timeout=6):
    """Ask GitHub whether owner/repo is public and which license it detected."""
    if not _SLUG.fullmatch(slug or ""):
        return None
    url = "https://api.github.com/repos/" + slug
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "AgentTelemetry",
        "X-GitHub-Api-Version": "2022-11-28"}, method="GET")
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            body = response.read(2_000_000)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {"public": False}
        raise RuntimeError("rate limited" if error.code in (403, 429) else f"HTTP {error.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise RuntimeError("Could not reach GitHub.") from error
    data = json.loads(body.decode("utf-8"))
    lic = data.get("license") if isinstance(data.get("license"), dict) else {}
    spdx = lic.get("spdx_id") if isinstance(lic.get("spdx_id"), str) else ""
    return {"public": data.get("private") is False and data.get("visibility", "public") == "public",
            "license": spdx if spdx and spdx != "NOASSERTION" else "",
            "name": display_text(data.get("name") or slug.split("/")[-1], 60),
            "slug": display_text(data.get("full_name") or slug, 120)}


CHECK_LIMIT = 80               # repositories asked about per Replay, at most
CHECK_BUDGET = 5.0             # seconds a Replay waits for GitHub; later answers are kept for the next one
CHECK_WORKERS = 6
RECHECK_AFTER = 86400          # a repository's answer is asked again after a day
PAUSE_RATE_LIMITED = 3600      # GitHub allows 60 unauthenticated requests an hour
PAUSE_UNREACHABLE = 600        # offline: don't make every Replay wait for the timeout
_CHECKS = {}                   # path -> the thread asking GitHub for it


def open_source_due(stored, slugs, now):
    """The repositories to ask about: never asked, or asked more than RECHECK_AFTER ago.
    Nothing while GitHub said to wait (rate limit) or couldn't be reached a moment ago."""
    stored = stored if isinstance(stored, dict) else {}
    if (stored.get("paused_until") or 0) > now:
        return []
    repos = stored.get("repos") if isinstance(stored.get("repos"), dict) else {}
    at = stored.get("at") if isinstance(stored.get("at"), dict) else {}
    legacy = stored.get("checked_at") or 0          # version 1 kept one time for every answer
    return [s for s in slugs[:CHECK_LIMIT]
            if s not in repos or now - (at.get(s) or legacy) > RECHECK_AFTER]


def _keep_answers(path, answers, pause=0.0, now=None):
    """Merge answers in, each stamped with the time its check began."""
    now = time.time() if now is None else now
    with _OS_LOCK:
        stored = load_open_source(path) or {}
        repos = dict(stored.get("repos") or {})
        at = dict(stored.get("at") or {})
        for slug, info in answers.items():
            repos[slug] = info
            at[slug] = now
        data = {"version": 2, "checked_at": now if answers else stored.get("checked_at"), "repos": repos, "at": at}
        if pause:
            data["paused_until"] = now + pause
        save_open_source(path, data)


def _ask_github(path, slugs, check, now):
    """Ask about every repository, a few at a time, keeping each answer as it comes."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import sys
    with ThreadPoolExecutor(max_workers=CHECK_WORKERS, thread_name_prefix="replay-github") as pool:
        futures = {pool.submit(check, slug): slug for slug in slugs}
        for future in as_completed(futures):
            slug = futures[future]
            try:
                info = future.result()
            except RuntimeError as error:   # rate limited or offline: stop, keep what came, try later
                for other in futures:
                    other.cancel()
                limited = str(error) == "rate limited"
                sys.stderr.write(f"[replay] GitHub check stopped: {error}\n")
                _keep_answers(path, {}, PAUSE_RATE_LIMITED if limited else PAUSE_UNREACHABLE, now)
                return
            except Exception as error:      # one odd answer doesn't stop the rest
                sys.stderr.write(f"[replay] GitHub check of a repository failed: {type(error).__name__}: {error}\n")
                continue
            if info is not None:
                _keep_answers(path, {slug: info}, now=now)


def refresh_open_source(path, slugs, budget=CHECK_BUDGET, check=None, now=None):
    """Ask GitHub about the repositories not asked lately, wait up to `budget` seconds,
    and return what is known. A check still running carries on and keeps its answers,
    so a Replay made a moment later has them."""
    now = time.time() if now is None else now
    with _OS_LOCK:
        job = _CHECKS.get(path)
        if job is None or not job.is_alive():
            due = open_source_due(load_open_source(path), list(slugs), now)
            job = None
            if due:
                job = threading.Thread(target=_ask_github, args=(path, due, check or check_repository, now),
                                       name="replay-open-source", daemon=True)
                _CHECKS[path] = job
                job.start()
    if job is not None:
        job.join(budget)
    with _OS_LOCK:
        return load_open_source(path) or {}


def open_source_activity(rows, slug_of, results):
    """Projects whose checkout is a public, licensed GitHub repository.

    `slug_of` maps project id -> owner/repo read from that folder's git config;
    `results` maps owner/repo -> what GitHub said about it."""
    repos = {}
    for slug, info in results.items():
        if isinstance(info, dict) and info.get("public") and info.get("license"):
            repos[slug.casefold()] = info
    dates, devices, projects = defaultdict(set), defaultdict(set), defaultdict(set)
    for row in rows:
        key = (slug_of.get(row["project"]) or "").casefold()
        if key in repos and row["user"]:
            dates[key].add(row["date"])
            devices[key].add(row["device"])
            projects[key].add(row["project"])
    if not dates:
        return None
    ordered = sorted(dates, key=lambda k: (-len(dates[k]), k))
    return {"repositories": [{"slug": repos[k].get("slug") or k, "label": repos[k].get("name") or k.split("/")[-1],
                              "license": repos[k]["license"], "active_days": len(dates[k]),
                              "projects": sorted(projects[k])} for k in ordered],
            "dates": sorted(set().union(*dates.values())),
            "devices": len(set().union(*devices.values()))}


# ---------------------------------------------------------------------------
# Saving a finished file from the native apps, whose web views can't download.
# ---------------------------------------------------------------------------
# "Recaps" was the share images' name until 2.3.8; a page still open from before the update sends it.
_SAVE_NAME = re.compile(r"AgentTelemetry (?:Replay|Recaps) 2026[A-Za-z0-9 ,.'()&+\-–]{0,80}\.(mp4|png|zip)")
SAVE_LIMIT = 200 * 1024 * 1024     # a full minute is about 20–50 MB; the ZIP about 30 MB
_MAGIC = {"mp4": (4, b"ftyp"), "png": (0, b"\x89PNG\r\n\x1a\n"), "zip": (0, b"PK\x03\x04")}


def downloads_dir():
    home = os.path.expanduser("~")
    if os.name != "nt":
        config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
        try:
            with open(os.path.join(config, "user-dirs.dirs"), encoding="utf-8") as fh:
                for line in fh:
                    m = re.match(r'\s*XDG_DOWNLOAD_DIR="(.+)"\s*$', line)
                    if m:
                        path = m.group(1).replace("$HOME", home)
                        if os.path.isabs(path) and os.path.isdir(path):
                            return path
        except OSError:
            pass
    base = os.environ.get("USERPROFILE") if os.name == "nt" else home
    path = os.path.join(base or home, "Downloads")
    return path if os.path.isdir(path) else (base or home)


def save_file(name, data, folder=None):
    """Write one Replay file into Downloads without replacing anything there."""
    m = _SAVE_NAME.fullmatch(name or "")
    if not m or "/" in name or "\\" in name or ".." in name or os.path.basename(name) != name:
        raise ValueError("That file name isn't one Replay saves.")
    offset, magic = _MAGIC[m.group(1)]
    if not isinstance(data, (bytes, bytearray)) or not 0 < len(data) <= SAVE_LIMIT \
            or data[offset:offset + len(magic)] != magic:
        raise ValueError("That isn't a finished Replay file.")
    folder = folder or downloads_dir()
    stem, ext = os.path.splitext(name)
    for n in range(1, 1000):
        candidate = os.path.join(folder, name if n == 1 else f"{stem} ({n}){ext}")
        try:
            fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
        except FileExistsError:
            continue
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        return candidate
    raise ValueError("Downloads already has too many files with that name.")


def now():
    return time.time()
