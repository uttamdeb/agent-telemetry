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
import http.client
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
# Request options a parser carries as a suffix on the model name (parser.FAST_SUFFIX,
# parser.US_SUFFIX): the same model, priced differently. Replay counts them as the model.
MODEL_SUFFIXES = (" (fast)", " (US)")
# Names a parser records when no model answered: prompts, Claude Code's own messages,
# Cursor's automatic choice, an unreadable name, and Codex's built-in reviewer.
NOT_MODELS = {"", "(user)", "user", "unknown", "(unknown)", "auto", "(synthetic)", "<synthetic>",
              "codex-auto-review"}


def display_text(value, limit=LABEL_LIMIT):
    """One line, printable characters only, at most `limit` characters."""
    if not isinstance(value, str):
        return ""
    clean = " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())
    return clean[:limit].strip()


def _leaf(path):
    parts = [p for p in re.split(r"[/\\]", path or "") if p]
    return parts[-1] if parts else ""


_PATHLIKE = re.compile(r"[/~.]|[A-Za-z]:[\\/]|[A-Za-z][A-Za-z0-9+.-]*://")
# What a model's weights are saved as: "team/weights/llama.gguf" is a file, "Qwen/Qwen3-Coder" an id.
_WEIGHTS = re.compile(r"\.(gguf|ggml|bin|safetensors|pt|pth|onnx|ckpt|h5|keras|npz|tflite|mlmodel|"
                      r"mlpackage|llamafile|model)$", re.IGNORECASE)


def _without_suffixes(name):
    stripped = True
    while stripped:
        stripped = False
        for suffix in MODEL_SUFFIXES:
            if name.endswith(suffix):
                name, stripped = name[:-len(suffix)].strip(), True
    return name


def model_name(raw):
    """The model a row's tokens went to, as the dashboard names it, or "" when no
    model answered (prompt rows, placeholders). Fast and US-only rows are the model,
    in either order ("Claude Opus 5 (fast) (US)"). A local server can name its model
    by the file it loaded ("/Users/me/models/x.gguf", "team/weights/x.gguf"): only the
    file's own name is kept (no query or fragment), taken after those suffixes are set
    aside and before the name is shortened, so no folder is shown or travels in a copy.
    A name with three or more parts keeps its last ("org/team/x"); an "owner/model" id
    stays whole."""
    if not isinstance(raw, str):
        return ""
    name = _without_suffixes(" ".join(raw.split()))
    bare = re.split(r"[?#]", name, maxsplit=1)[0]
    parts = [p for p in re.split(r"[/\\]", bare) if p]
    if (_PATHLIKE.match(name) or "\\" in name or len(parts) > 2
            or (len(parts) > 1 and _WEIGHTS.search(bare))):
        name = parts[-1] if parts else ""
    name = _without_suffixes(display_text(name))
    return "" if name.casefold() in NOT_MODELS else name


_SPDX_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+-]{0,39}")


def shared_repo(value):
    """A public, licensed repository another device found for one of its projects, checked
    field by field: {"slug": "owner/repo", "license": SPDX id}, or None."""
    if not isinstance(value, dict):
        return None
    slug, spdx = value.get("slug"), value.get("license")
    if (not isinstance(slug, str) or len(slug) > 200 or not _SLUG.fullmatch(slug)
            or ".." in slug or not isinstance(spdx, str) or not _SPDX_RE.fullmatch(spdx)):
        return None
    return {"slug": slug, "license": spdx}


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
    """(project label, working directory, records, shared repository) per session where a
    file holds several. A paired device's export names a public repository per log, or
    per session for a file that holds several (`replay_repo`, see dashboard._export_repos):
    a session without its own has none, whatever another session's is."""
    sessions = agg.get("sessions", [])
    if sessions and all(isinstance(s, dict) and "records" in s for s in sessions):
        return [(s.get("project") or agg.get("project") or "", s.get("cwd") or agg.get("cwd"),
                 s["records"], s.get("replay_repo")) for s in sessions]
    return [(agg.get("project") or "", agg.get("cwd"), agg.get("records", {}), agg.get("replay_repo"))]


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
    devices those came from, the resolved project labels, this device's project
    folders (for the open-source lookup), the tokens per model and day ("" for tokens
    no named model answered), and the public repositories other devices found for
    their own projects (`shared_repos`, by lowercased owner/repo; each of their rows
    names its own as "repo")."""
    through = through or END
    first, last = START.isoformat(), min(END, through).isoformat()
    home_key = _norm_path(home) if home else ""
    raw_rows = []
    hourly = defaultdict(lambda: [0, 0])
    courtesy = defaultdict(lambda: [0, 0, 0])
    hourly_devices, courtesy_devices = set(), set()
    models = defaultdict(Counter)
    model_devices = set()
    shared = {}
    for agg in files:
        if not isinstance(agg, dict):
            continue
        source = agg.get("source")
        if not isinstance(source, str) or not source:
            continue
        device = agg.get("_device") or local_device
        remote = device != local_device
        per_key, overall = _status_map(agg)
        for label, cwd, bucket, repo in _buckets(agg):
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
            # Only another device names repositories: this device reads its own checkouts.
            # Each row keeps its own, since two of that device's folders can share a label.
            repo = shared_repo(repo) if remote and ident else None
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
                if tokens:
                    models[model_name(model)][day] += tokens
                    model_devices.add(device)
                if repo and row["user"]:
                    shared.setdefault(repo["slug"].casefold(), repo)
                raw_rows.append({"date": day, "source": source, "device": device, "ident": ident,
                                 "label": label, "cwd": _norm_path(cwd) if isinstance(cwd, str) else "",
                                 "repo": repo["slug"] if repo else None,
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
    sinks = {"rows": raw_rows, "hourly": hourly, "courtesy": courtesy, "hourly_devices": hourly_devices,
             "courtesy_devices": courtesy_devices, "models": models, "model_devices": model_devices,
             "shared": shared}
    for copy in copies or ():
        _add_copy(copy, first, last, sinks)
    rows, labels, folders = _resolve(raw_rows, local_device)
    return {"rows": rows, "hourly": dict(hourly), "courtesy": dict(courtesy),
            "hourly_devices": sorted(d for d in hourly_devices if isinstance(d, str)),
            "courtesy_devices": sorted(d for d in courtesy_devices if isinstance(d, str)),
            "labels": labels, "folders": folders,
            "models": {name: dict(days) for name, days in models.items()},
            "model_devices": sorted(d for d in model_devices if isinstance(d, str)),
            "shared_repos": shared}


# ---------------------------------------------------------------------------
# A device's year in portable form, for devices reached some other way than
# pairing (a downstream build reaches the devices on its own account). See
# docs/replay.md, "Devices reached another way".
# ---------------------------------------------------------------------------
PORTABLE_FORMAT = 1
PORTABLE_MAX_ROWS = 40_000
PORTABLE_MAX_PROJECTS = 2_000
PORTABLE_MAX_MODELS = 200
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


def portable(files, local_device, home=None, through=None, repos=None):
    """This device's own year as another of the owner's devices adds it to its
    Replay: counts per day, tool and project, the hours and the please/thank-you
    counts, and tokens per model and day. No folders, file names, session titles,
    branches or prompts: a project travels as its label only, under an id that means
    nothing outside this copy. `device` is this device's pairing id, so a device
    paired here too isn't counted twice.

    `repos(folders)` (project id -> folder, for this device's projects with prompts)
    returns the ones whose checkout is a public, licensed GitHub repository, as
    {"slug", "license"}; only those names travel (`open_source`), since GitHub shows
    them to anyone. Without it, a copy names no repository."""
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
    ranked = sorted(data["models"].items(), key=lambda item: (-sum(item[1].values()), item[0]))
    out = {"format": PORTABLE_FORMAT, "through": last.isoformat(), "device": local_device,
           "projects": {ids[p]: labels[p]["label"] for p in order},
           "rows": rows[:PORTABLE_MAX_ROWS],
           "hourly": {f"{d}\t{h}": v for (d, h), v in sorted(data["hourly"].items())},
           "courtesy": dict(sorted(data["courtesy"].items())),
           "models": {name: dict(sorted(days.items())) for name, days in ranked[:PORTABLE_MAX_MODELS]},
           "seen": seen, "seen_rate": rate}
    if repos is not None:
        active = {r["project"] for r in data["rows"] if r["user"] and r["project"] in ids}
        found = repos({p: f for p, f in data["folders"].items() if p in active}) or {}
        public = {ids[p]: repo for p, value in found.items()
                  if p in active and (repo := shared_repo(value))}
        if public:
            out["open_source"] = dict(sorted(public.items()))
    return out


def _add_copy(copy, first, last, sinks):
    """Another device's portable year, checked field by field: it came over a network.
    `sinks` holds collect()'s accumulators (rows, hourly, courtesy, models, shared, and
    the sets of devices each came from)."""
    data = copy.get("data") if isinstance(copy, dict) else None
    device = copy.get("device") if isinstance(copy, dict) else None
    if (not isinstance(data, dict) or data.get("format") != PORTABLE_FORMAT
            or not isinstance(device, str) or not device):
        return
    projects = data.get("projects") if isinstance(data.get("projects"), dict) else {}
    # Since 2.3.14: the projects whose checkout that device found public and licensed.
    public = {}
    raw_public = data.get("open_source") if isinstance(data.get("open_source"), dict) else {}
    for project, repo in list(raw_public.items())[:PORTABLE_MAX_PROJECTS]:
        repo = shared_repo(repo)
        if (repo and isinstance(project, str) and len(project) <= 16
                and _is_project(display_text(projects.get(project)))):
            public[project] = repo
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
        repo = public.get(project) if project else None
        if repo and counts["user"]:
            sinks["shared"].setdefault(repo["slug"].casefold(), repo)
        sinks["rows"].append({"date": day, "source": source, "device": device,
                              "ident": ("copy", device, project) if project and _is_project(label) else None,
                              "label": label, "cwd": "", "repo": repo["slug"] if repo else None,
                              "missing": r.get("missing") is True,
                              "estimated": r.get("estimated") is True, **counts})
    raw_hourly = data.get("hourly") if isinstance(data.get("hourly"), dict) else {}
    for key, v in list(raw_hourly.items())[:20_000]:
        day, _, hour = str(key).partition("\t")
        if (_DAY_RE.fullmatch(day) and first <= day <= last and hour.isdigit() and int(hour) < 24
                and isinstance(v, list) and len(v) == 2 and (_count(v[0]) or _count(v[1]))):
            slot = sinks["hourly"][(day, int(hour))]
            slot[0] += _count(v[0])
            slot[1] += _count(v[1])
            sinks["hourly_devices"].add(device)
    raw_courtesy = data.get("courtesy") if isinstance(data.get("courtesy"), dict) else {}
    for day, counts in list(raw_courtesy.items())[:400]:
        if (isinstance(day, str) and _DAY_RE.fullmatch(day) and first <= day <= last
                and isinstance(counts, list) and len(counts) == 3):
            for i in range(3):
                sinks["courtesy"][day][i] += _count(counts[i])
            if _count(counts[0]):
                sinks["courtesy_devices"].add(device)
    # Since 2.3.14: tokens per model and day. A copy from an older version has none, and
    # its device is then left out of the model chapter rather than guessed.
    raw_models = data.get("models") if isinstance(data.get("models"), dict) else {}
    for name, days in list(raw_models.items())[:PORTABLE_MAX_MODELS]:
        if not isinstance(name, str) or not isinstance(days, dict):
            continue
        model = model_name(name)
        for day, tokens in list(days.items())[:400]:
            if isinstance(day, str) and _DAY_RE.fullmatch(day) and first <= day <= last and _count(tokens):
                sinks["models"][model][day] += _count(tokens)
                sinks["model_devices"].add(device)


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


def _favorite_model(models, maker_of=None, total=0):
    """The model that answered with the most tokens, its share of every token, the days
    it worked and the next two. `maker_of(name)` names its maker ("" or "Other": none).
    The whole is the year's `total` tokens where that is more than the models account
    for: tokens no named model answered (under ""), and a device whose copy names no
    models (made by a version before 2.3.14) or only its 200 largest. So a share is
    never overstated, and 1 only when this model answered every token."""
    totals = {name: sum(_count(v) for v in days.values()) for name, days in (models or {}).items()
              if isinstance(days, dict)}
    whole = max(sum(totals.values()), _count(total))
    named = sorted(((n, t) for n, t in totals.items() if n and t > 0), key=lambda x: (-x[1], x[0].casefold(), x[0]))
    if not whole or not named:
        return None
    name, tokens = named[0]
    maker = ""
    if maker_of is not None:
        try:
            maker = display_text(maker_of(name), 40)
        except Exception as error:      # the chapter still shows, without the maker
            import sys
            sys.stderr.write(f"[replay] naming {name}'s maker: {type(error).__name__}: {error}\n")
    dates = sorted(d for d, v in models[name].items() if _count(v))
    return {"name": name, "maker": "" if maker.casefold() == "other" else maker, "tokens": tokens,
            "share": tokens / whole, "days": len(dates), "dates": dates, "count": len(named),
            "others": [{"name": n, "tokens": t, "share": t / whole} for n, t in named[1:3]]}


def profile(rows, hourly, courtesy, labels, devices, local_device, today, open_source=None,
            hourly_devices=None, courtesy_devices=None, models=None, maker_of=None):
    """The facts each chapter and share card shows. Plain data, no wording.
    `models` is collect()'s tokens per model and day; `maker_of(model)` names a maker."""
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
        "model": _favorite_model(models, maker_of, tokens),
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
    if p.get("model"):
        keys.append("model")
    if p["active_seconds"] >= 86400:
        keys.append("active_time")
    c = p.get("courtesy")
    if c and c["prompts"] and (c["please"] or c["thank_you"]):
        keys.append("courtesy")
    return keys + ["bento"]


# ---------------------------------------------------------------------------
# Open source: which of the projects' GitHub repositories are public with a license.
# The license is read from the checkout on disk (detect_license), so only a project that
# has a recognised license file is ever asked about. Whether it is public is asked when a
# Replay is made (refresh_open_source) of github.com's git endpoint, which doesn't count
# against the REST API's 60 requests an hour per network; the answers are kept and asked
# again after a day.
# ---------------------------------------------------------------------------
_SLUG = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_OS_LOCK = threading.Lock()
OPEN_SOURCE_FILE = "replay-open-source.json"


def _checkout(folder):
    """(root, config file) of the checkout holding `folder`: the nearest folder above it
    with a .git, whether a directory or a worktree's pointer file. None if there is none."""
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
            return path, config
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent
    return None


def git_origin(folder):
    """github.com owner/repo of a checkout's origin, read from its own config file."""
    found = _checkout(folder)
    return _origin_from_config(found[1]) if found else None


# The files that hold a project's license, at the checkout's root.
_LICENSE_FILE = re.compile(r"(?:licen[cs]e|copying|unlicense)(?:\.(?:md|txt|rst))?", re.IGNORECASE)
LICENSE_READ = 64 * 1024


def _plain(text):
    """Lower case, punctuation and line breaks gone, one space between words. A dot stays
    only between digits, so "2.0" survives and a sentence's end doesn't join its words."""
    text = re.sub(r"[^a-z0-9.]+", " ", text.casefold())
    return " ".join(re.sub(r"\.(?!\d)|(?<!\d)\.", " ", text).split())


def _has(text, *phrases):
    return all(phrase in text for phrase in phrases)


_PERMISSION = "permission is hereby granted free of charge to any person obtaining a copy of this software"
_FEE = "permission to use copy modify and or distribute this software for any purpose with or without fee is hereby granted"
_FEE_OLD = "permission to use copy modify and distribute this software for any purpose with or without fee is hereby granted"
_REDISTRIBUTION = "redistribution and use in source and binary forms with or without modification are permitted provided that the following conditions are met"


def license_from_text(text):
    """The SPDX id a license text is, or "" when it isn't one of the well-known ones.
    Signatures are deliberately narrow: an unrecognised text means "not counted".
    Order matters: the GNU licenses quote each other (GPL-3.0 names the AGPL, the MPL and
    EPL name the GPL as a secondary license), so the more specific header goes first."""
    t = _plain(text) if isinstance(text, str) else ""
    if not t:
        return ""
    if _has(t, "apache license version 2.0"):
        return "Apache-2.0"
    if _has(t, "mozilla public license version 2.0"):
        return "MPL-2.0"
    if _has(t, "eclipse public license v 2.0") or _has(t, "eclipse public license version 2.0"):
        return "EPL-2.0"
    if _has(t, "boost software license version 1.0"):
        return "BSL-1.0"
    if _has(t, "cc0 1.0 universal"):
        return "CC0-1.0"
    if _has(t, "this is free and unencumbered software released into the public domain"):
        return "Unlicense"
    if _has(t, "gnu affero general public license version 3"):
        return "AGPL-3.0"
    if _has(t, "gnu lesser general public license version 3"):
        return "LGPL-3.0"
    if _has(t, "gnu lesser general public license version 2.1") or _has(t, "gnu library general public license version 2.1"):
        return "LGPL-2.1"
    if _has(t, "gnu library general public license version 2"):
        return "LGPL-2.0"           # quotes "the ordinary GNU General Public License, version 2"
    if _has(t, "gnu general public license version 3"):
        return "GPL-3.0"
    if _has(t, "gnu general public license version 2"):
        return "GPL-2.0"
    if _has(t, _PERMISSION, "the above copyright notice and this permission notice shall be included in all copies or substantial portions of the software"):
        return "MIT"
    if _has(t, _FEE) or _has(t, _FEE_OLD):
        return ("ISC" if "provided that the above copyright notice and this permission notice appear in all copies" in t
                else "0BSD")
    if _has(t, _REDISTRIBUTION, "redistributions of source code must retain the above copyright notice",
            "redistributions in binary form must reproduce the above copyright notice"):
        if "all advertising materials mentioning features" in t:
            return ""               # BSD-4-Clause: not an open-source license worth guessing at
        return "BSD-3-Clause" if "neither the name of" in t else "BSD-2-Clause"
    return ""


def detect_license(root):
    """The SPDX id of the license file at a checkout's root, or "". Reads at most 64 KB
    of each LICENSE / LICENCE / COPYING / UNLICENSE file; nothing leaves the machine."""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return ""
    for name in names:
        if not _LICENSE_FILE.fullmatch(name):
            continue
        full = os.path.join(root, name)
        try:
            if not os.path.isfile(full):
                continue
            with open(full, "rb") as fh:
                found = license_from_text(fh.read(LICENSE_READ).decode("utf-8", errors="replace"))
        except OSError:
            continue
        if found:
            return found
    return ""


def checkout_license(folder):
    """The license of the checkout `folder` is in ("" if none is recognised)."""
    found = _checkout(folder)
    return detect_license(found[0]) if found else ""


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
    for key in ("paused_until", "checked_at"):     # times are compared with now: never a string
        value = data.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
            data.pop(key)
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


GIT_ADVERTISEMENT = b"001e# service=git-upload-pack"
MAX_REDIRECTS = 3


def _github_url(url):
    """A plain https://github.com/ address: no credentials, no port, nothing else."""
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(url)
        return (parts.scheme == "https" and parts.hostname == "github.com"
                and parts.username is None and parts.password is None and parts.port is None)
    except ValueError:
        return False


def check_repository(slug, opener=None, timeout=6):
    """Ask GitHub whether owner/repo is public: {"public": bool}, or None for a bad name.

    This is git's own discovery request, `GET github.com/{slug}.git/info/refs?service=
    git-upload-pack`. A public repository answers 200 with a pkt-line starting
    "001e# service=git-upload-pack"; a private or missing one answers 401. Unlike the REST
    API it doesn't count against its 60 requests an hour per network. No credentials, no
    proxy, and no more than the first kilobyte of the answer is read (a big repository's
    ref list follows it). It says nothing about the license, which is read from disk.
    Raises RuntimeError: "rate limited", "HTTP <code>" or "Could not reach GitHub."
    """
    if not isinstance(slug, str) or not _SLUG.fullmatch(slug) or any(not p.strip(".") for p in slug.split("/")):
        return None
    from urllib.parse import urljoin
    url = f"https://github.com/{slug}.git/info/refs?service=git-upload-pack"
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    for _ in range(MAX_REDIRECTS + 1):
        request = urllib.request.Request(url, headers={"User-Agent": "AgentTelemetry", "Accept": "*/*"}, method="GET")
        try:
            with opener.open(request, timeout=timeout) as response:
                body = response.read(1024)
            return {"public": body.startswith(GIT_ADVERTISEMENT)}
        except urllib.error.HTTPError as error:
            code = error.code
            if code in (301, 302, 303, 307, 308):
                where = (error.headers.get("Location") if error.headers else "") or ""
                try:
                    nxt = urljoin(url, where) if where else ""
                except ValueError:                  # e.g. "https://[::1/x"
                    nxt = ""
                if not _github_url(nxt):
                    return {"public": False}        # only ever followed within github.com
                url = nxt
                continue
            if code in (401, 404):
                return {"public": False}
            if code == 429 or (code == 403 and _rate_limit_sign(error)):
                raise RuntimeError("rate limited") from None
            raise RuntimeError(f"HTTP {code}") from None
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as error:
            raise RuntimeError("Could not reach GitHub.") from error   # HTTPException: a cut-off or garbled answer
    return {"public": False}                        # too many redirects


def _rate_limit_sign(error):
    headers = error.headers
    if headers is not None and (headers.get("Retry-After") or headers.get("X-RateLimit-Remaining") == "0"):
        return True
    try:
        text = error.read(1024).decode("utf-8", errors="replace").casefold()
    except (OSError, AttributeError, ValueError, http.client.HTTPException):
        return False
    return "rate limit" in text or "abuse" in text


CHECK_LIMIT = 80               # repositories asked about per Replay, at most
CHECK_BUDGET = 5.0             # seconds a Replay waits for GitHub; later answers are kept for the next one
CHECK_WORKERS = 6
RECHECK_AFTER = 86400          # a repository's answer is asked again after a day
PAUSE_RATE_LIMITED = 3600      # GitHub asked for a wait (429, or 403 with a rate-limit sign)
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
    answered = {k.casefold() for k in repos}        # GitHub names are case-insensitive
    when = {}
    for k, v in at.items():
        if isinstance(v, (int, float)):
            when[k.casefold()] = max(v, when.get(k.casefold(), v))
    return [s for s in slugs[:CHECK_LIMIT]
            if s.casefold() not in answered or now - (when.get(s.casefold()) or legacy) > RECHECK_AFTER]


STORE_VERSION = 3              # 2 also kept GitHub's license and name; only "public" is read now
SHARE_MAX_AGE = 7 * 86400      # an answer older than this is never shared with another device


def fresh_answers(stored, max_age, now=None):
    """The stored answers asked within `max_age` seconds, by lowercased owner/repo. A pause
    (rate limit, offline) keeps older answers in the store: they still show in this
    device's own Replay, which asks again, but aren't vouched for to another device. An
    answer without its own time (a version 1 store kept one time for all, and it moves
    whenever any answer is kept) is never fresh: it is asked again first."""
    now = time.time() if now is None else now
    stored = stored if isinstance(stored, dict) else {}
    repos = stored.get("repos") if isinstance(stored.get("repos"), dict) else {}
    at = stored.get("at") if isinstance(stored.get("at"), dict) else {}
    out = {}
    for slug, info in repos.items():
        when = at.get(slug)
        if (isinstance(info, dict) and isinstance(when, (int, float)) and not isinstance(when, bool)
                and 0 <= now - when <= max_age):
            out[slug.casefold()] = info
    return out


def _keep_answers(path, answers, pause=0.0, now=None, reason=""):
    """Merge answers in, each stamped with the time its check began. A pause is stored with
    why it began ("rate_limited" or "unreachable"), so a Replay can say so."""
    now = time.time() if now is None else now
    with _OS_LOCK:
        stored = load_open_source(path) or {}
        repos = dict(stored.get("repos") or {})
        at = dict(stored.get("at") or {})
        for slug, info in answers.items():
            for old in [k for k in repos if k != slug and k.casefold() == slug.casefold()]:
                repos.pop(old, None)                # one answer per repository, whatever its spelling
                at.pop(old, None)
            repos[slug] = info
            at[slug] = now
        data = {"version": STORE_VERSION, "checked_at": now if answers else stored.get("checked_at"),
                "repos": repos, "at": at}
        if pause:
            data["paused_until"] = now + pause
            data["paused_reason"] = reason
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
                _keep_answers(path, {}, PAUSE_RATE_LIMITED if limited else PAUSE_UNREACHABLE, now,
                              "rate_limited" if limited else "unreachable")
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


def open_source_status(path, slugs, now=None):
    """Whether the check of `slugs` (the licensed candidates) finished, for the Replay page:
    "ok" when each has a stored answer; otherwise why not: "checking" (still asking GitHub),
    "rate_limited" (GitHub's limit, while that pause lasts) or "unreachable" (anything else
    that stopped the last check)."""
    now = time.time() if now is None else now
    slugs = list(slugs)[:CHECK_LIMIT]
    with _OS_LOCK:
        stored = load_open_source(path) or {}
        job = _CHECKS.get(path)
        running = job is not None and job.is_alive()
    answered = {k.casefold() for k in (stored.get("repos") or {})}
    if all(s.casefold() in answered for s in slugs):
        return "ok"
    if running:
        return "checking"
    limited = stored.get("paused_reason") == "rate_limited" and (stored.get("paused_until") or 0) > now
    return "rate_limited" if limited else "unreachable"


def open_source_activity(rows, slug_of, results, licenses):
    """Projects whose checkout is a public, licensed GitHub repository.

    `slug_of` maps project id -> owner/repo as written in that folder's git config;
    `results` maps owner/repo -> what GitHub said (only "public" is read);
    `licenses` maps owner/repo -> the SPDX id found in the checkout's license file.
    A row from another device names its own repository ("repo"; its projects have no
    folder here, so none in `slug_of`): that device's folders travel as labels, and two
    of them can share one label."""
    public = {slug.casefold() for slug, info in results.items() if isinstance(info, dict) and info.get("public")}
    licensed = {}
    for slug, spdx in licenses.items():
        if spdx and slug.casefold() in public:
            licensed.setdefault(slug.casefold(), spdx)
    names = {}
    for pid in sorted(slug_of):
        names.setdefault((slug_of[pid] or "").casefold(), slug_of[pid])
    dates, devices, projects = defaultdict(set), defaultdict(set), defaultdict(set)
    for row in rows:
        slug = row.get("repo") or slug_of.get(row["project"])
        key = (slug or "").casefold()
        if slug:
            names.setdefault(key, slug)
        if key in licensed and row["user"]:
            dates[key].add(row["date"])
            devices[key].add(row["device"])
            projects[key].add(row["project"])
    if not dates:
        return None
    ordered = sorted(dates, key=lambda k: (-len(dates[k]), k))
    return {"repositories": [{"slug": names[k], "label": display_text(names[k].split("/")[-1], 60),
                              "license": licensed[k], "active_days": len(dates[k]),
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
