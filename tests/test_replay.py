"""Replay 2026: the facts behind each chapter, project identity and saving."""
from collections import Counter
from datetime import date, timedelta
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import parser as P
import replay as R

HERE = "this-device"
PC = "pc-device"
LAPTOP = "laptop-device"
DEVICES = [{"id": HERE, "name": "Studio Mac", "os": "macOS 27", "local": True},
           {"id": PC, "name": "Desk PC", "os": "Windows 11"},
           {"id": LAPTOP, "name": "Travel laptop", "os": "Ubuntu"}]
TODAY = date(2026, 12, 9)


MIT_TEXT = """MIT License

Copyright (c) 2026 Me

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.
"""
_BSD_HEAD = """Copyright (c) 2026, Me. All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
"""
_BSD_NAME = """
3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.
"""
_FEE = """Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted"""
LICENSE_TEXTS = {
    "MIT": MIT_TEXT,
    "Apache-2.0": "                                 Apache License\n                           Version 2.0, January 2004\n"
                  "                        http://www.apache.org/licenses/\n",
    "MPL-2.0": "Mozilla Public License Version 2.0\n==================================\n\n1. Definitions\n"
               "Secondary License means either the GNU General Public License, Version 2.0, the GNU Lesser\n"
               "General Public License, Version 2.1, the GNU Affero General Public License, Version 3.0.\n",
    "EPL-2.0": "Eclipse Public License - v 2.0\n\n    THE ACCOMPANYING PROGRAM IS PROVIDED UNDER THE TERMS OF THIS\n"
               "\"Secondary License\" means either the GNU General Public License, Version 2.0.\n",
    "BSL-1.0": "Boost Software License - Version 1.0 - August 17th, 2003\n\nPermission is hereby granted, free of charge\n",
    "CC0-1.0": "Creative Commons Legal Code\n\nCC0 1.0 Universal\n\n    CREATIVE COMMONS CORPORATION IS NOT A LAW FIRM\n",
    "Unlicense": "This is free and unencumbered software released into the public domain.\n\nAnyone is free to copy.\n",
    "AGPL-3.0": "                    GNU AFFERO GENERAL PUBLIC LICENSE\n                       Version 3, 19 November 2007\n"
                "Use with the GNU General Public License: version 3 of the GNU General Public License.\n",
    "LGPL-3.0": "                   GNU LESSER GENERAL PUBLIC LICENSE\n                       Version 3, 29 June 2007\n"
                "This version of the GNU Lesser General Public License incorporates the terms of version 3 of the\n"
                "GNU General Public License, supplemented by the additional permissions.\n",
    "LGPL-2.1": "                  GNU LESSER GENERAL PUBLIC LICENSE\n                       Version 2.1, February 1999\n"
                "the GNU General Public License, version 2 ... Library General Public License\n",
    "GPL-3.0": "                    GNU GENERAL PUBLIC LICENSE\n                       Version 3, 29 June 2007\n"
               "13. Use with the GNU Affero General Public License.\n"
               "under version 3 of the GNU Affero General Public License into a single combined work\n",
    "GPL-2.0": "                    GNU GENERAL PUBLIC LICENSE\n                       Version 2, June 1991\n",
    "ISC": "ISC License\n\nCopyright (c) 2026, Me\n\n" + _FEE + ", provided that the above copyright notice and this\n"
           "permission notice appear in all copies.\n",
    "0BSD": "Zero-Clause BSD\n\n" + _FEE + ".\n\nTHE SOFTWARE IS PROVIDED \"AS IS\" AND THE AUTHOR DISCLAIMS ALL WARRANTIES\n",
    "BSD-2-Clause": "BSD 2-Clause License\n\n" + _BSD_HEAD,
    "BSD-3-Clause": "BSD 3-Clause License\n\n" + _BSD_HEAD + _BSD_NAME,
}


def agg(source="claude", project="", cwd=None, device=None, records=None, **extra):
    out = {"source": source, "project": project, "records": records or {}, **extra}
    if cwd is not None:
        out["cwd"] = cwd
    if device:
        out["_device"] = device
    return out


def prompts(day, n, model="Claude Sonnet 5.5", tokens=0, **row):
    out = {f"{day}\t(user)": {"user": n}}
    if tokens or row:
        out[f"{day}\t{model}"] = {"in": tokens, "out": tokens // 10, "asst": max(1, n), **row}
    return out


def build(files, today=TODAY, open_source=None, devices=DEVICES):
    data = R.collect(files, HERE, home="/Users/me", through=R.window(today))
    return data, R.profile(data["rows"], data["hourly"], data["courtesy"], data["labels"],
                           devices, HERE, today, open_source=open_source,
                           hourly_devices=data["hourly_devices"], courtesy_devices=data["courtesy_devices"],
                           models=data["models"], maker_of=P.vendor_of)


def per_project(data):
    counts = Counter()
    for row in data["rows"]:
        if row["project"]:
            counts[row["project"]] += row["user"]
    return counts


class ProjectIdentity(unittest.TestCase):
    def test_three_unrelated_api_projects_across_devices_keep_separate_counts(self):
        files = [
            agg(project="api", cwd="/Users/me/work/payments/api", records=prompts("2026-03-02", 3)),
            agg(source="codex", project="api", cwd="/Users/me/side/weather/api",
                records=prompts("2026-03-03", 5)),
            agg(project="api", device=PC, records=prompts("2026-03-04", 7)),
        ]
        data, profile = build(files)
        counts = per_project(data)
        self.assertEqual(profile["prompts"], 15)
        self.assertEqual(sorted(counts.values()), [3, 5, 7])
        self.assertEqual(len(counts), 3)
        labels = {pid: data["labels"][pid] for pid in counts}
        self.assertEqual({v["label"] for v in labels.values()}, {"api"})
        details = sorted(v.get("detail") or v.get("device") for v in labels.values())
        self.assertEqual(details, sorted([PC, "payments", "weather"]))
        shown = profile["projects"][profile["project"]["id"]]
        self.assertEqual(shown["label"], "api")
        self.assertIn(shown["detail"], ("payments", "weather", "Desk PC"))

    def test_a_peer_project_is_named_with_its_device(self):
        files = [agg(project="api", cwd="/Users/me/api", records=prompts("2026-03-02", 3)),
                 agg(project="api", device=PC, records={**prompts("2026-03-03", 1), **prompts("2026-03-04", 1)})]
        _, profile = build(files)
        self.assertEqual(profile["projects"][profile["project"]["id"]], {"label": "api", "detail": "Desk PC"})
        files[1]["records"] = prompts("2026-03-03", 1)
        files[0]["records"] = {**prompts("2026-03-02", 3), **prompts("2026-03-05", 3)}
        _, profile = build(files)
        self.assertEqual(profile["projects"][profile["project"]["id"]], {"label": "api", "detail": "Studio Mac"})

    def test_peer_projects_never_join_local_or_each_other(self):
        files = [agg(project="web", cwd="/Users/me/web", records=prompts("2026-04-01", 2)),
                 agg(project="web", device=PC, records=prompts("2026-04-01", 4)),
                 agg(project="web", device=LAPTOP, records=prompts("2026-04-02", 6)),
                 agg(source="codex", project="web", device=PC, records=prompts("2026-04-03", 1))]
        data, _ = build(files)
        self.assertEqual(sorted(per_project(data).values()), [2, 5, 6])

    def test_same_folder_from_two_tools_is_one_project(self):
        files = [agg(project="site", cwd="/Users/me/site/", records=prompts("2026-05-01", 2)),
                 agg(source="codex", project="site", cwd="/Users/me/site", records=prompts("2026-05-02", 3))]
        data, _ = build(files)
        self.assertEqual(list(per_project(data).values()), [5])

    def test_windows_paths_compare_case_insensitively(self):
        files = [agg(project="Tool", cwd="C:\\Users\\me\\Tool", records=prompts("2026-05-01", 2)),
                 agg(source="codex", project="Tool", cwd="c:/users/ME/tool/", records=prompts("2026-05-02", 3))]
        data, _ = build(files)
        self.assertEqual(list(per_project(data).values()), [5])

    def test_folderless_local_rows_join_only_a_unique_folder(self):
        unique = [agg(project="app", cwd="/Users/me/app", records=prompts("2026-06-01", 2)),
                  agg(source="cursor", project="app", records=prompts("2026-06-02", 4))]
        data, _ = build(unique)
        self.assertEqual(list(per_project(data).values()), [6])
        ambiguous = [agg(project="app", cwd="/Users/me/a/app", records=prompts("2026-06-01", 2)),
                     agg(project="app", cwd="/Users/me/b/app", records=prompts("2026-06-01", 3)),
                     agg(source="cursor", project="app", records=prompts("2026-06-02", 4))]
        data, _ = build(ambiguous)
        self.assertEqual(sorted(per_project(data).values()), [2, 3, 4])

    def test_explicit_alias_joins_but_renamed_twins_stay_apart(self):
        joined = [agg(project="api", cwd="/Users/me/api", records=prompts("2026-07-01", 2)),
                  agg(project="api", cwd="/Users/me/old/api-v1", records=prompts("2026-07-02", 3))]
        data, _ = build(joined)
        self.assertEqual(list(per_project(data).values()), [5])
        twins = [agg(project="core", cwd="/Users/me/a/server", records=prompts("2026-07-01", 2)),
                 agg(project="core", cwd="/Users/me/b/server", records=prompts("2026-07-02", 3))]
        data, _ = build(twins)
        self.assertEqual(sorted(per_project(data).values()), [2, 3])

    def test_home_folder_and_placeholder_labels_are_not_projects(self):
        files = [agg(project="me", cwd="/Users/me", records=prompts("2026-08-01", 2)),
                 agg(project="(unknown)", cwd="/tmp/x", records=prompts("2026-08-01", 1)),
                 agg(source="claude-desktop", project="Claude Desktop", records=prompts("2026-08-01", 1))]
        data, profile = build(files)
        self.assertEqual(per_project(data), Counter())
        self.assertEqual(profile["prompts"], 4)
        self.assertIsNone(profile["project"])

    def test_multi_session_files_split_by_session_project(self):
        files = [agg(source="opencode", sessions=[
            {"project": "alpha", "cwd": "/Users/me/alpha", "records": prompts("2026-02-01", 2)},
            {"project": "beta", "cwd": "/Users/me/beta", "records": prompts("2026-02-01", 3)}])]
        data, _ = build(files)
        self.assertEqual(sorted(per_project(data).values()), [2, 3])

    def test_long_and_mixed_script_names_are_one_clean_line(self):
        name = "প্রকল্প-日本語-api\u200b\nserver " + "x" * 200
        files = [agg(project=name, cwd="/Users/me/" + name, records=prompts("2026-09-01", 1))]
        data, _ = build(files)
        (label,) = data["labels"].values()
        self.assertLessEqual(len(label["label"]), R.LABEL_LIMIT)
        self.assertTrue(label["label"].startswith("প্রকল্প-日本語-api"))
        self.assertNotIn("\n", label["label"])
        self.assertTrue(all(ch.isprintable() for ch in label["label"]))

    def test_rows_outside_2026_and_past_every_time_zone_are_ignored(self):
        records = {**prompts("2025-12-31", 9), **prompts("2026-01-01", 1),
                   **prompts("2026-12-08", 2), **prompts("2026-12-12", 50)}
        _, profile = build([agg(records=records)])
        self.assertEqual(profile["prompts"], 3)
        self.assertEqual(profile["dates"], ["2026-01-01", "2026-12-08"])


class Coverage(unittest.TestCase):
    """Replay reaches the day it is watched, and paired devices' later dates."""

    def test_a_quiet_today_still_counts_as_covered(self):
        _, profile = build([agg(records=prompts("2026-12-06", 2))])
        self.assertEqual(profile["through"], TODAY.isoformat())
        self.assertEqual(profile["dates"], ["2026-12-06"])

    def test_todays_prompts_are_in(self):
        _, profile = build([agg(records={**prompts("2026-12-08", 1), **prompts(TODAY.isoformat(), 4)})])
        self.assertEqual(profile["prompts"], 5)
        self.assertEqual(profile["dates"][-1], TODAY.isoformat())

    def test_a_paired_device_already_on_tomorrow_is_kept(self):
        # A device a few time zones east of this one has already started its next day.
        files = [agg(records=prompts(TODAY.isoformat(), 1)),
                 agg(project="tokyo", device=PC, records=prompts("2026-12-10", 3))]
        _, profile = build(files)
        self.assertEqual(profile["prompts"], 4)
        self.assertEqual(profile["dates"], [TODAY.isoformat(), "2026-12-10"])
        self.assertEqual(profile["through"], "2026-12-10")

    def test_the_window_is_two_dates_ahead_and_stops_at_year_end(self):
        self.assertEqual(R.window(TODAY), date(2026, 12, 11))
        self.assertEqual(R.window(date(2026, 12, 30)), R.END)
        self.assertEqual(R.window(date(2027, 1, 20)), R.END)
        _, profile = build([agg(records=prompts("2026-12-31", 1))], today=date(2027, 1, 20))
        self.assertEqual(profile["through"], "2026-12-31")

    def test_the_dashboard_reads_the_logs_again_before_building(self):
        import dashboard as D
        calls = []
        files = [agg(records=prompts(TODAY.isoformat(), 2))]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(D, "_refresh_locked", side_effect=lambda **kw: calls.append("refresh")), \
                mock.patch.object(D, "sync_peers_now", side_effect=lambda: calls.append("peers")), \
                mock.patch.object(D, "_replay_files", side_effect=lambda *a: calls.append("files") or (files, HERE)), \
                mock.patch.object(D, "_devices_meta", return_value=DEVICES), \
                mock.patch.object(D, "_replay_open_source_path", return_value=os.path.join(tmp, "os.json")), \
                mock.patch.object(D._dt, "date", wraps=D._dt.date) as day:
            day.today.return_value = TODAY
            body = D.build_replay()
        self.assertEqual(sorted(calls[:2]), ["peers", "refresh"], "paired devices are asked while the logs are read")
        self.assertEqual(calls[2:], ["files"])
        self.assertEqual(body["profile"]["prompts"], 2)
        self.assertEqual(body["profile"]["through"], TODAY.isoformat())

    def test_a_failed_read_still_builds_from_the_ledger(self):
        import dashboard as D
        files = [agg(records=prompts(TODAY.isoformat(), 2))]
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(D, "_refresh_locked", side_effect=OSError("disk asleep")), \
                mock.patch.object(D, "sync_peers_now"), \
                mock.patch.object(D, "_replay_files", return_value=(files, HERE)), \
                mock.patch.object(D, "_devices_meta", return_value=DEVICES), \
                mock.patch.object(D, "_replay_open_source_path", return_value=os.path.join(tmp, "os.json")), \
                mock.patch.object(D.sys, "stderr", err):
            body = D.build_replay()
        self.assertFalse(body["profile"]["empty"])
        self.assertIn("disk asleep", err.getvalue())


class TokenCoverage(unittest.TestCase):
    def test_complete_when_every_row_has_tokens(self):
        _, profile = build([agg(records=prompts("2026-03-01", 2, tokens=1000))])
        self.assertTrue(profile["token_coverage"]["complete"])
        self.assertEqual(profile["tokens"], 1100)

    def test_cursor_partial_and_requests_without_tokens_are_floors(self):
        files = [agg(records=prompts("2026-03-01", 2, tokens=1000)),
                 agg(source="cursor", project="app", records={
                     "2026-03-02\tComposer 2": {"in": 50, "asst": 1, "usage_status": "partial"},
                     "2026-03-03\tComposer 2": {"asst": 2, "usage_status": "unavailable"}}),
                 agg(source="hermes", records={"2026-03-04\tHermes 4": {"req": 3}})]
        _, profile = build(files)
        coverage = profile["token_coverage"]
        self.assertFalse(coverage["complete"])
        self.assertEqual(coverage["missing_tools"], ["Cursor", "Hermes Agent"])
        self.assertEqual(coverage["missing_days"], 3)
        self.assertEqual(coverage["days_with_tokens"], 2)
        self.assertEqual(profile["tokens"], 1150)          # what was recorded, never invented

    def test_antigravity_status_comes_from_its_availability_map(self):
        files = [agg(source="antigravity", project="ag", records={
            "2026-04-01\tGemini 4 Pro": {"in": 10, "asst": 1}, "2026-04-02\tGemini 4 Pro": {"in": 10, "asst": 1}},
            antigravity={"usage_status": "recorded", "record_availability": {
                "2026-04-02\tGemini 4 Pro": {"input": "partial", "output": "recorded"}}})]
        _, profile = build(files)
        self.assertEqual(profile["token_coverage"]["missing_tools"], ["Antigravity"])
        self.assertEqual(profile["token_coverage"]["missing_days"], 1)

    def test_copilot_estimates_are_flagged(self):
        files = [agg(source="copilot", records={"2026-05-01\tGPT-6": {
            "in": 900, "out": 100, "asst": 1, "exact": {"in": 300, "out": 100}}})]
        _, profile = build(files)
        self.assertEqual(profile["token_coverage"]["estimated_tools"], ["Copilot"])
        self.assertFalse(profile["token_coverage"]["complete"])


class Chapters(unittest.TestCase):
    def test_empty_ledger_has_no_chapters(self):
        _, profile = build([])
        self.assertTrue(profile["empty"])
        self.assertEqual(profile["chapters"], [])

    def test_sparse_year_uses_the_tool_chapter(self):
        _, profile = build([agg(source="codex", project="x", cwd="/Users/me/x",
                                records=prompts("2026-11-30", 2, model="GPT-6", tokens=500))])
        self.assertEqual(profile["chapters"], ["welcome", "days", "tool", "tokens", "model", "bento"])
        self.assertIsNone(profile["week"])
        self.assertIsNone(profile["rhythm"])

    def rich(self):
        files, hourly = [], {}
        start = date(2026, 1, 5)
        for i in range(300):
            day = (start + timedelta(days=i)).isoformat()
            proj = "atlas" if i % 3 else "beacon"
            records = prompts(day, 4 + (i % 5), tokens=20000, active=600.0)
            files.append(agg(project=proj, cwd=f"/Users/me/code/{proj}", records=records,
                             hourly={f"{day}\t{9 + i % 3}": {"tokens": 100, "msgs": 2}},
                             courtesy={day: [4, 1 if i % 4 == 0 else 0, 1 if i % 7 == 0 else 0]}))
            if i % 10 == 0:
                files.append(agg(project="atlas", device=PC, records=prompts(day, 3, tokens=1000)))
        return files

    def test_rich_year_has_every_chapter(self):
        data, profile = build(self.rich())
        self.assertEqual(profile["chapters"], ["welcome", "days", "project", "week", "streak", "tokens",
                                               "model", "active_time", "courtesy", "bento"])
        self.assertEqual(profile["devices"], 2)
        self.assertEqual(profile["device_names"], ["Desk PC", "Studio Mac"])
        self.assertEqual(profile["streak"]["days"], 300)
        self.assertEqual(profile["courtesy"]["scope"], "this Mac")
        self.assertEqual(profile["rhythm"]["band"], "mornings")
        week = profile["week"]
        self.assertEqual(sum(d["prompts"] for d in week["days"]), week["prompts"])
        self.assertIn(week["project"], profile["projects"])
        top = profile["project"]["id"]
        self.assertEqual(profile["projects"][top]["label"], "atlas")

    def test_week_needs_four_complete_weeks(self):
        files = [agg(project="a", cwd="/Users/me/a", records=prompts((date(2026, 11, 9) + timedelta(days=i)).isoformat(), 2))
                 for i in range(21)]
        _, profile = build(files)
        self.assertIsNone(profile["week"])

    def test_courtesy_counts_every_device_that_shares_it(self):
        here = agg(records=prompts("2026-03-01", 5), courtesy={"2026-03-01": [5, 2, 1]})
        pc = agg(device=PC, records=prompts("2026-03-01", 10), courtesy={"2026-03-01": [10, 10, 10]})
        _, profile = build([here, pc])
        self.assertEqual(profile["courtesy"], {"prompts": 15, "please": 12, "thank_you": 11, "scope": "your 2 devices"})
        # A paired device on an older version shares no counts: only this one's, said so.
        _, profile = build([here, agg(device=PC, records=prompts("2026-03-01", 10))])
        self.assertEqual(profile["courtesy"], {"prompts": 5, "please": 2, "thank_you": 1, "scope": "this Mac"})
        # Only the other device has readable prompts.
        _, profile = build([agg(records=prompts("2026-03-01", 5)), pc])
        self.assertEqual(profile["courtesy"]["scope"], "your other device")
        self.assertEqual(profile["courtesy"]["prompts"], 10)

    def test_the_rhythm_includes_every_device_and_says_so(self):
        days = [(date(2026, 6, 1) + timedelta(days=i)).isoformat() for i in range(60)]
        here = [agg(records=prompts(d, 1), hourly={f"{d}\t21": {"tokens": 5, "msgs": 1}}) for d in days[::2]]
        pc = [agg(device=PC, records=prompts(d, 1), hourly={f"{d}\t22": {"tokens": 5, "msgs": 1}}) for d in days[1::2]]
        data, _ = build(here)
        self.assertEqual(sum(m for _, m in data["hourly"].values()), 30)
        data, both = build(here + pc)
        self.assertEqual(data["hourly_devices"], sorted([HERE, PC]))
        self.assertEqual(sum(m for _, m in data["hourly"].values()), 60, "the other device's hours count too")
        self.assertEqual(both["rhythm"]["band"], "evenings")
        self.assertEqual(both["rhythm"]["where"], "across your 2 devices")
        _, local = build([agg(records=prompts(d, 1), hourly={f"{d}\t21": {"tokens": 5, "msgs": 1}}) for d in days])
        self.assertEqual(local["rhythm"]["where"], "on this device")

    def test_every_device_is_listed_with_whether_it_is_in(self):
        meta = [dict(DEVICES[0]),
                dict(DEVICES[1], synced=1796704586.5, error="192.168.0.126:7879 didn't answer."),
                dict(DEVICES[2], synced=None, error=None)]
        _, profile = build([agg(records=prompts("2026-03-01", 5)), agg(device=PC, records=prompts("2026-03-02", 2))],
                           devices=meta)
        self.assertEqual(profile["device_list"], [
            {"id": HERE, "name": "Studio Mac", "local": True, "included": True, "last_day": "2026-03-01",
             "synced": None, "unreachable": False, "status": None},
            {"id": PC, "name": "Desk PC", "local": False, "included": True, "last_day": "2026-03-02", "synced": 1796704586.5,
             "unreachable": True, "status": None},
            {"id": LAPTOP, "name": "Travel laptop", "local": False, "included": False, "last_day": None, "synced": None,
             "unreachable": False, "status": None}])


ACCOUNT_PC = "account:5d0f1c2e-0000-4000-8000-000000000001"


def session(source, n, project="api", cwd="/Users/me/work/api", day="2026-05-04", **extra):
    """One conversation's aggregate, named the way its tool names the log."""
    sid = str(uuid.UUID(int=n))
    return agg(source=source, project=project, cwd=cwd, path=f"/Users/me/.{source}/projects/x/{sid}.jsonl",
               records=prompts(day, 2, tokens=1000), title=f"Fix the login bug {n}", branch="feat/login",
               **extra)


class DevicesReachedAnotherWay(unittest.TestCase):
    """A downstream build's copies of other devices' years (RP.portable)."""

    def test_a_portable_copy_counts_like_the_device_itself(self):
        pc_files = [session("claude", n, day=f"2026-05-{n:02d}") for n in range(1, 6)]
        pc_files.append(agg(source="codex", project="notes", records=prompts("2026-06-01", 3),
                            hourly={"2026-06-01\t09": {"tokens": 50, "msgs": 3}},
                            courtesy={"2026-06-01": [3, 2, 1]}))
        copy = R.portable(pc_files, "pc-local-id", home="/Users/me", through=date(2026, 12, 9))
        here = [agg(project="site", cwd="/Users/me/site", records=prompts("2026-03-02", 4))]
        _, profile = build(here + [dict(a, _device=PC) for a in pc_files])
        copied = R.collect(here, HERE, home="/Users/me", through=R.window(TODAY),
                           copies=[{"device": PC, "data": copy}])
        from_copy = R.profile(copied["rows"], copied["hourly"], copied["courtesy"], copied["labels"], DEVICES,
                              HERE, TODAY, hourly_devices=copied["hourly_devices"],
                              courtesy_devices=copied["courtesy_devices"])
        for key in ("prompts", "tokens", "devices"):
            self.assertEqual(from_copy[key], profile[key], key)
        self.assertEqual(sorted(v["label"] for v in copied["labels"].values()), ["api", "notes", "site"])
        self.assertIn(PC, copied["hourly_devices"])
        self.assertIn(PC, copied["courtesy_devices"])
        self.assertEqual(copy["through"], "2026-12-09")

    def test_a_portable_copy_carries_no_paths_titles_or_branches(self):
        files = [session("claude", n, cwd="/Users/uttam/secret-client/api") for n in range(1, 4)]
        text = json.dumps(R.portable(files, "pc", home="/Users/uttam"))
        for leaked in ("/Users", "secret-client", "Fix the login", "feat/login", ".jsonl", str(uuid.UUID(int=1))):
            self.assertNotIn(leaked, text)
        self.assertIn('"api"', text)

    def test_a_copy_from_the_network_is_checked_field_by_field(self):
        copy = {"format": 1, "projects": {"p1": "api\u0000\n<b>", "p2": ""},
                "rows": [{"date": "2026-02-01", "source": "claude", "project": "p1", "user": 2, "in": 10},
                         {"date": "2025-12-31", "source": "claude", "user": 9},
                         {"date": "2026-02-02", "source": "../x", "user": 9},
                         {"date": "2026-02-03", "source": "codex", "user": -4, "in": "7", "out": 1.5},
                         "not a row",
                         {"date": "2026-02-04", "source": "codex", "project": "p9", "user": 1}],
                "hourly": {"2026-02-01\t25": [1, 1], "2026-02-01\t10": [5, 1], "x": [1]},
                "courtesy": {"2026-02-01": [2, 1, 0], "2026-02-02": [1]}}
        data = R.collect([], HERE, through=R.window(TODAY), copies=[{"device": PC, "data": copy},
                                                                     {"device": LAPTOP, "data": "nope"},
                                                                     {"data": copy}])
        self.assertEqual(sum(r["user"] for r in data["rows"]), 3)
        self.assertEqual({r["device"] for r in data["rows"]}, {PC})
        self.assertEqual([v["label"] for v in data["labels"].values()], ["api <b>"])
        self.assertEqual(data["hourly"], {("2026-02-01", 10): [5, 1]})
        self.assertEqual(data["courtesy"], {"2026-02-01": [2, 1, 0]})

    def test_the_same_logs_are_recognised_from_a_sample(self):
        mac = [session("claude", n) for n in range(1, 400)]
        pc = [session("claude", n) for n in range(1000, 1400)]
        rate, seen = R.seen_sample(R.conversation_ids(mac))
        self.assertGreater(rate, 1)
        self.assertLess(len(seen), 399)
        self.assertTrue(R.same_logs(seen, rate, R.conversation_ids(mac)))
        self.assertTrue(R.same_logs(seen, rate, R.conversation_ids(mac[:200])), "an older copy of the same logs")
        self.assertFalse(R.same_logs(seen, rate, R.conversation_ids(pc)))
        self.assertFalse(R.same_logs(seen, "16", R.conversation_ids(mac)))
        small_rate, small = R.seen_sample(R.conversation_ids(mac[:3]))
        self.assertEqual((small_rate, len(small)), (1, 3))
        self.assertTrue(R.same_logs(small, small_rate, R.conversation_ids(mac)))

    def test_devices_reached_another_way_say_why_they_are_missing(self):
        meta = [dict(DEVICES[0]), {"id": ACCOUNT_PC, "name": "Desk PC", "status": "update"},
                {"id": "account:2", "name": "Old laptop", "status": "offline", "error": True},
                {"id": "account:3", "name": "Work Mac", "status": "off"},
                {"id": HERE + "x", "name": "Odd", "status": "<script>"}]
        _, profile = build([agg(records=prompts("2026-03-01", 5))], devices=meta)
        self.assertEqual([d["status"] for d in profile["device_list"]], [None, "update", "offline", "off", None])


class DashboardDeviceSources(unittest.TestCase):
    """dashboard.REPLAY_SOURCES: asked while Replay is made, copies de-duplicated."""

    class Source:
        def __init__(self, copies):
            self.asked, self._copies = [], copies

        def refresh(self, budget):
            self.asked.append(budget)

        def copies(self):
            return self._copies

    def run_build(self, local_files, copies, peers=None, paired=True):
        import dashboard as D
        source = self.Source(copies)
        peer_mirrors = peers or {}
        state = {"files": {a["path"]: a for a in local_files}}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(D, "REPLAY_SOURCES", [source]), \
                mock.patch.object(D, "_refresh_locked"), \
                mock.patch.object(D, "sync_peers_now") as self.synced, \
                mock.patch.dict(D._state, state), \
                mock.patch.dict(D._peer, {"mirrors": peer_mirrors}), \
                mock.patch.object(D, "_local_id", return_value=HERE), \
                mock.patch.object(D, "_project_preferences", return_value=({}, None)), \
                mock.patch.object(D, "_devices_meta", return_value=[dict(DEVICES[0])] + [
                    {"id": pid, "name": "LAN PC", "local": False, "synced": 1.0} for pid in peer_mirrors]), \
                mock.patch.object(D, "_replay_open_source_path", return_value=os.path.join(tmp, "os.json")), \
                mock.patch.object(D._dt, "date", wraps=D._dt.date) as day:
            day.today.return_value = TODAY
            body = D.build_replay(paired=paired)
        return source, body["profile"]

    def copy_of(self, files, device=ACCOUNT_PC, **meta):
        return {"device": device, "name": "Desk PC", "os": "Windows 11", "synced": 1796704586.5, "status": "ok",
                "data": R.portable(files, "x", through=TODAY), **meta}

    def test_sources_are_asked_and_their_devices_counted(self):
        mac = [session("claude", n) for n in range(1, 5)]
        pc = [session("codex", n, day="2026-05-05") for n in range(100, 103)]
        source, profile = self.run_build(mac, [self.copy_of(pc)])
        self.assertEqual(source.asked, [6.0])
        self.assertEqual(profile["prompts"], 14)
        self.assertEqual(profile["devices"], 2)
        listed = {d["name"]: d for d in profile["device_list"]}
        self.assertTrue(listed["Desk PC"]["included"])

    def test_a_copy_of_this_machines_logs_is_left_out(self):
        mac = [session("claude", n) for n in range(1, 30)]
        _, profile = self.run_build(mac, [self.copy_of(mac[:20], name="Studio Mac (Beta)")])
        self.assertEqual(profile["prompts"], 58)
        self.assertEqual([d["name"] for d in profile["device_list"]], ["Studio Mac"])

    def test_two_copies_of_one_device_count_once_newest_first(self):
        mac = [session("claude", n) for n in range(1, 4)]
        pc = [session("codex", n, day="2026-05-05") for n in range(100, 110)]
        older = self.copy_of(pc[:6], device="account:old", name="Desk PC (old app)")
        older["data"]["through"] = "2026-12-01"
        _, profile = self.run_build(mac, [older, self.copy_of(pc)])
        self.assertEqual(profile["prompts"], 6 + 20)
        self.assertEqual([d["name"] for d in profile["device_list"]], ["Studio Mac", "Desk PC"])

    def test_a_newer_copy_replaces_a_paired_devices_copy_of_the_same_logs(self):
        mac = [session("claude", n) for n in range(1, 4)]
        pc = [session("codex", n, day="2026-05-05") for n in range(100, 110)]
        lan = {"lanpc": {a["path"]: dict(a, _device="lanpc") for a in pc[:6]}}
        _, profile = self.run_build(mac, [self.copy_of(pc)], peers=lan)
        self.assertEqual(profile["prompts"], 6 + 20)
        self.assertEqual([d["name"] for d in profile["device_list"]], ["Studio Mac", "Desk PC"])

    def test_a_paired_devices_newer_copy_wins_over_an_older_one(self):
        mac = [session("claude", n) for n in range(1, 4)]
        pc = [session("codex", n, day="2026-12-08") for n in range(100, 110)]
        lan = {"lanpc": {a["path"]: dict(a, _device="lanpc") for a in pc}}
        stale = self.copy_of([session("codex", n, day="2026-05-05") for n in range(100, 104)])
        stale["data"]["through"] = "2026-05-05"
        _, profile = self.run_build(mac, [stale], peers=lan)
        self.assertEqual(profile["prompts"], 6 + 20)
        self.assertEqual([d["name"] for d in profile["device_list"]], ["Studio Mac", "LAN PC"])

    def test_a_copy_names_its_device_so_logs_without_ids_count_once(self):
        mac = [session("claude", n) for n in range(1, 4)]
        cursor = [agg(source="cursor", project="api", path="/Users/me/.cursor/state.vscdb",
                      records=prompts("2026-12-08", 9, tokens=500))]
        lan = {"lanpc": {a["path"]: dict(a, _device="lanpc") for a in cursor}}
        same = self.copy_of(cursor)
        same["data"]["device"] = "lanpc"
        self.assertEqual(same["data"]["seen"], [], "nothing to recognise the logs by")
        _, profile = self.run_build(mac, [same], peers=lan)
        self.assertEqual(profile["prompts"], 6 + 9)
        self.assertEqual([d["name"] for d in profile["device_list"]], ["Studio Mac", "Desk PC"])
        mine = self.copy_of(cursor)
        mine["data"]["device"] = HERE
        _, profile = self.run_build(mac, [mine])
        self.assertEqual(profile["prompts"], 6, "a copy of this very device is left out")

    def test_a_portable_year_names_its_device(self):
        self.assertEqual(R.portable([session("claude", 1)], HERE, through=TODAY)["device"], HERE)

    def test_without_paired_devices_a_copy_stands_in_for_the_paired_one(self):
        mac = [session("claude", n) for n in range(1, 4)]
        pc = [session("codex", n, day="2026-12-08") for n in range(100, 110)]
        lan = {"lanpc": {a["path"]: dict(a, _device="lanpc") for a in pc},
               "lanonly": {a["path"]: dict(a, _device="lanonly") for a in [session("copilot", 300)]}}
        stale = self.copy_of([session("codex", n, day="2026-05-05") for n in range(100, 104)])
        stale["data"]["through"] = "2026-05-05"
        _, profile = self.run_build(mac, [stale], peers=lan, paired=False)
        self.synced.assert_not_called()
        self.assertEqual(profile["prompts"], 6 + 8, "the account's copy counts, no paired device's logs do")
        self.assertEqual([d["name"] for d in profile["device_list"]], ["Studio Mac", "Desk PC"])

    def test_a_device_without_a_copy_is_listed_with_its_status(self):
        mac = [session("claude", n) for n in range(1, 4)]
        _, profile = self.run_build(mac, [{"device": ACCOUNT_PC, "name": "Desk PC", "synced": None,
                                           "status": "update", "data": None}])
        pc = profile["device_list"][1]
        self.assertEqual((pc["name"], pc["included"], pc["status"], pc["unreachable"]),
                         ("Desk PC", False, "update", True))

    def test_this_devices_portable_year_holds_only_its_own_logs(self):
        import dashboard as D
        mine = [session("claude", n) for n in range(1, 4)]
        lan = {"lanpc": {a["path"]: dict(a, _device="lanpc") for a in [session("codex", n) for n in range(50, 60)]}}
        with mock.patch.object(D, "_refresh_locked") as refreshed, \
                mock.patch.dict(D._state, {"files": {a["path"]: a for a in mine}}), \
                mock.patch.dict(D._peer, {"mirrors": lan}), \
                mock.patch.object(D, "_local_id", return_value=HERE), \
                mock.patch.object(D, "_project_preferences", return_value=({}, None)), \
                mock.patch.object(D, "_replay_public_repos", return_value={}) as repos:
            year = D.replay_portable()
            repos.assert_called_once()
            repos.reset_mock()
            unnamed = D.replay_portable(open_source=False)
            repos.assert_not_called()   # project names aren't shared: GitHub isn't asked either
        self.assertNotIn("open_source", unnamed)
        self.assertEqual(refreshed.call_count, 2)
        self.assertEqual(sum(r.get("user", 0) for r in year["rows"]), 6)
        self.assertEqual({r["source"] for r in year["rows"]}, {"claude"})
        self.assertTrue(R.same_logs(year["seen"], year["seen_rate"], R.conversation_ids(mine)))

    def test_a_failing_source_does_not_stop_replay(self):
        import dashboard as D

        class Broken:
            def refresh(self, budget):
                raise OSError("relay down")

            def copies(self):
                raise ValueError("bad mirror")

        err = io.StringIO()
        files = [session("claude", 1)]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(D, "REPLAY_SOURCES", [Broken()]), \
                mock.patch.object(D, "_refresh_locked"), mock.patch.object(D, "sync_peers_now"), \
                mock.patch.object(D, "_replay_files", return_value=(files, HERE)), \
                mock.patch.object(D, "_devices_meta", return_value=[dict(DEVICES[0])]), \
                mock.patch.object(D, "_replay_open_source_path", return_value=os.path.join(tmp, "os.json")), \
                mock.patch.object(D.sys, "stderr", err):
            body = D.build_replay()
        self.assertEqual(body["profile"]["prompts"], 2)
        self.assertIn("relay down", err.getvalue())
        self.assertIn("bad mirror", err.getvalue())


class OpenSource(unittest.TestCase):
    def test_activity_lists_each_repositorys_projects(self):
        files = [agg(project="lib", cwd="/Users/me/lib", records=prompts("2026-03-01", 2)),
                 agg(project="app", cwd="/Users/me/app", records=prompts("2026-03-02", 2)),
                 agg(project="secret", cwd="/Users/me/secret", records=prompts("2026-03-03", 2))]
        data = R.collect(files, HERE, home="/Users/me", through=TODAY)
        ids = {data["labels"][p]["label"]: p for p in data["labels"]}
        slugs = {ids["lib"]: "me/lib", ids["app"]: "me/app", ids["secret"]: "me/secret"}
        results = {"me/lib": {"public": True}, "me/app": {"public": True}, "me/secret": {"public": False}}
        licenses = {"me/lib": "MIT", "me/app": "", "me/secret": "MIT"}
        activity = R.open_source_activity(data["rows"], slugs, results, licenses)
        self.assertEqual([r["slug"] for r in activity["repositories"]], ["me/lib"],
                         "no license file, or not public: not counted")
        self.assertEqual(activity["repositories"][0]["license"], "MIT")
        self.assertEqual(activity["repositories"][0]["label"], "lib", "the repo part of the slug")
        self.assertEqual(activity["repositories"][0]["projects"], [ids["lib"]])
        self.assertIsNone(R.open_source_activity(data["rows"], slugs, {"me/secret": {"public": False}}, licenses))
        # Version 2 answers carried GitHub's own license and name; only "public" is read now.
        v2 = {"me/lib": {"public": True, "license": "GPL-3.0", "name": "Renamed", "slug": "Me/Lib"}}
        again = R.open_source_activity(data["rows"], slugs, v2, licenses)["repositories"][0]
        self.assertEqual((again["slug"], again["label"], again["license"]), ("me/lib", "lib", "MIT"))

    def test_github_slugs(self):
        good = {"git@github.com:me/repo.git": "me/repo", "https://github.com/me/repo": "me/repo",
                "https://token@github.com/me/repo.git/": "me/repo", "ssh://git@github.com:22/me/re.po.git": "me/re.po"}
        for url, slug in good.items():
            self.assertEqual(R.github_slug(url), slug, url)
        for url in ("https://gitlab.com/me/repo", "https://github.com/me", "https://github.com/me/repo/extra",
                    "https://evil.example/github.com/me/repo", None):
            self.assertIsNone(R.github_slug(url), url)

    def test_git_origin_reads_checkouts_and_worktrees(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "repo")
            (repo / ".git" / "worktrees" / "feature").mkdir(parents=True)
            (repo / ".git" / "config").write_text(
                '[core]\n\tbare = false\n[remote "upstream"]\n\turl = https://github.com/other/x\n'
                '[remote "origin"]\n\turl = git@github.com:me/repo.git\n', encoding="utf-8")
            (repo / "src").mkdir()
            self.assertEqual(R.git_origin(str(repo / "src")), "me/repo")
            work = Path(tmp, "feature")
            work.mkdir()
            (work / ".git").write_text(f"gitdir: {repo / '.git' / 'worktrees' / 'feature'}\n", encoding="utf-8")
            (repo / ".git" / "worktrees" / "feature" / "commondir").write_text("../..\n", encoding="utf-8")
            self.assertEqual(R.git_origin(str(work)), "me/repo")
            self.assertIsNone(R.git_origin(str(Path(tmp, "missing"))))


class AutomaticOpenSourceCheck(unittest.TestCase):
    """Making a Replay asks GitHub by itself; answers are kept for a day. No network here."""
    PUBLIC = {"public": True}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "os.json")
        self.asked = []

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, answers):
        def fake(slug):
            self.asked.append(slug)
            answer = answers.get(slug, {"public": False})
            if isinstance(answer, Exception):
                raise answer
            return answer
        return fake

    def test_asks_once_then_keeps_the_answers_for_a_day(self):
        fake = self.check({"me/lib": self.PUBLIC})
        stored = R.refresh_open_source(self.path, ["me/lib", "me/secret"], check=fake, now=1000)
        self.assertEqual(sorted(self.asked), ["me/lib", "me/secret"])
        self.assertEqual(stored["repos"]["me/lib"], self.PUBLIC)
        self.assertEqual(stored["repos"]["me/secret"], {"public": False})
        self.asked.clear()
        R.refresh_open_source(self.path, ["me/lib", "me/secret"], check=fake, now=1000 + R.RECHECK_AFTER - 5)
        self.assertEqual(self.asked, [], "answered within a day: GitHub isn't asked again")
        R.refresh_open_source(self.path, ["me/lib", "me/secret", "me/new"], check=fake, now=1000 + 60)
        self.assertEqual(self.asked, ["me/new"], "only a repository never asked about")

    def test_asks_again_after_a_day(self):
        R.refresh_open_source(self.path, ["me/lib"], check=self.check({}), now=1000)
        self.asked.clear()
        stored = R.refresh_open_source(self.path, ["me/lib"], check=self.check({"me/lib": self.PUBLIC}),
                                       now=1000 + R.RECHECK_AFTER + 1)
        self.assertEqual(self.asked, ["me/lib"])
        self.assertTrue(stored["repos"]["me/lib"]["public"], "a repository that went public shows up")

    def test_rate_limited_pauses_for_an_hour(self):
        err = io.StringIO()
        with mock.patch.object(R, "CHECK_WORKERS", 1), mock.patch.object(sys, "stderr", err):
            stored = R.refresh_open_source(self.path, ["me/a", "me/b"],
                                           check=self.check({"me/a": RuntimeError("rate limited")}), now=1000)
        self.assertIn("rate limited", err.getvalue())
        self.assertGreaterEqual(stored["paused_until"], 1000 + R.PAUSE_RATE_LIMITED - 1)
        self.asked.clear()
        R.refresh_open_source(self.path, ["me/a", "me/b"], check=self.check({}), now=1000 + 60)
        self.assertEqual(self.asked, [], "paused: nothing is asked")

    def test_offline_pauses_briefly(self):
        with mock.patch.object(sys, "stderr", io.StringIO()):
            stored = R.refresh_open_source(self.path, ["me/a"],
                                           check=self.check({"me/a": RuntimeError("Could not reach GitHub.")}), now=1000)
        self.assertGreaterEqual(stored["paused_until"], 1000 + R.PAUSE_UNREACHABLE - 1)
        self.assertLess(stored["paused_until"], 1000 + R.PAUSE_RATE_LIMITED)

    def test_a_slow_answer_is_kept_for_the_next_replay(self):
        import threading
        gate = threading.Event()

        def slow(slug):
            gate.wait(5)
            return self.PUBLIC
        stored = R.refresh_open_source(self.path, ["me/lib"], check=slow, budget=0.05, now=1000)
        self.assertNotIn("me/lib", stored.get("repos", {}), "the Replay didn't wait past its budget")
        gate.set()
        R._CHECKS[self.path].join(5)
        self.assertEqual(R.load_open_source(self.path)["repos"]["me/lib"], self.PUBLIC)

    def test_version_one_answers_count_from_their_check_time(self):
        R.save_open_source(self.path, {"version": 1, "checked_at": 1000, "repos": {"me/lib": self.PUBLIC}})
        R.refresh_open_source(self.path, ["me/lib"], check=self.check({}), now=2000)
        self.assertEqual(self.asked, [])

    def test_the_store_is_version_three_and_older_answers_still_load(self):
        R.refresh_open_source(self.path, ["me/lib"], check=self.check({"me/lib": self.PUBLIC}), now=1000)
        self.assertEqual(R.load_open_source(self.path)["version"], 3)
        self.asked.clear()
        # A version-2 file carried GitHub's license and name per repository; its "public" still counts.
        v2 = {"me/lib": {"public": True, "license": "MIT", "name": "lib", "slug": "me/lib"}, "me/old": {"public": False}}
        R.save_open_source(self.path, {"version": 2, "checked_at": 1000, "repos": v2, "at": {"me/lib": 1000, "me/old": 1000}})
        stored = R.refresh_open_source(self.path, ["me/lib", "me/old", "me/new"], check=self.check({"me/new": self.PUBLIC}), now=2000)
        self.assertEqual(self.asked, ["me/new"], "version 2 answers are not asked again within a day")
        self.assertEqual(stored["version"], 3)
        self.assertTrue(stored["repos"]["me/lib"]["public"])
        self.assertEqual(R.open_source_status(self.path, ["me/lib", "me/old", "me/new"]), "ok")
        activity = R.open_source_activity(
            [{"project": "p", "user": 1, "date": "2026-03-01", "device": "d"}], {"p": "me/lib"}, stored["repos"], {"me/lib": "Apache-2.0"})
        self.assertEqual(activity["repositories"][0]["license"], "Apache-2.0", "the license is the checkout's, not GitHub's old answer")

    def test_a_pause_remembers_why_it_began(self):
        with mock.patch.object(R, "CHECK_WORKERS", 1), mock.patch.object(sys, "stderr", io.StringIO()):
            stored = R.refresh_open_source(self.path, ["me/a"], check=self.check({"me/a": RuntimeError("rate limited")}), now=1000)
            self.assertEqual(stored["paused_reason"], "rate_limited")
            stored = R.refresh_open_source(self.path, ["me/a"], check=self.check({"me/a": RuntimeError("Could not reach GitHub.")}),
                                           now=1000 + R.PAUSE_RATE_LIMITED + 1)
            self.assertEqual(stored["paused_reason"], "unreachable")

    def test_status_says_why_a_check_did_not_finish(self):
        import threading
        slugs = ["me/a", "me/b"]
        self.assertEqual(R.open_source_status(self.path, slugs), "unreachable", "nothing stored, nothing running")
        self.assertEqual(R.open_source_status(self.path, []), "ok", "nothing to ask about")
        with mock.patch.object(R, "CHECK_WORKERS", 1), mock.patch.object(sys, "stderr", io.StringIO()):
            R.refresh_open_source(self.path, slugs, check=self.check({"me/a": RuntimeError("rate limited")}), now=1000)
            self.assertEqual(R.open_source_status(self.path, slugs, now=1000), "rate_limited")
            R.refresh_open_source(self.path, slugs, check=self.check({"me/a": RuntimeError("Could not reach GitHub.")}),
                                  now=1000 + R.PAUSE_RATE_LIMITED + 1)
            self.assertEqual(R.open_source_status(self.path, slugs, now=1000 + R.PAUSE_RATE_LIMITED + 1), "unreachable")
        R.refresh_open_source(self.path, slugs, check=self.check({}), now=1000 + 2 * R.PAUSE_RATE_LIMITED + 5)
        self.assertEqual(R.open_source_status(self.path, slugs), "ok", "every candidate has an answer")
        self.assertEqual(R.open_source_status(self.path, [s.upper() for s in slugs]), "ok", "names compare case-insensitively")
        self.assertEqual(R.open_source_status(self.path, slugs + ["me/c"]), "unreachable", "a new one has none yet")
        gate = threading.Event()
        slow = lambda slug: gate.wait(5) and self.PUBLIC
        R.refresh_open_source(self.path, ["me/c"], check=slow, budget=0.05, now=1000 + 3 * R.PAUSE_RATE_LIMITED)
        self.assertEqual(R.open_source_status(self.path, slugs + ["me/c"]), "checking")
        gate.set()
        R._CHECKS[self.path].join(5)
        self.assertEqual(R.open_source_status(self.path, slugs + ["me/c"]), "ok")

    def test_a_limit_is_only_reported_while_its_pause_lasts(self):
        R.save_open_source(self.path, {"version": 3, "checked_at": None, "repos": {}, "at": {},
                                       "paused_until": 2000, "paused_reason": "rate_limited"})
        self.assertEqual(R.open_source_status(self.path, ["me/a"], now=1500), "rate_limited")
        with mock.patch.object(sys, "stderr", io.StringIO()):     # every answer odd: nothing is stored
            R.refresh_open_source(self.path, ["me/a"], check=self.check({"me/a": ValueError("odd")}), now=3000)
        self.assertEqual(self.asked, ["me/a"], "the pause ended, so GitHub was asked again")
        self.assertEqual(R.open_source_status(self.path, ["me/a"], now=3000), "unreachable",
                         "an hour-old limit isn't promised again")

    def test_names_that_differ_only_in_case_are_one_repository(self):
        R.refresh_open_source(self.path, ["Me/Lib"], check=self.check({"Me/Lib": self.PUBLIC}), now=1000)
        self.asked.clear()
        R.refresh_open_source(self.path, ["me/lib"], check=self.check({}), now=1060)
        self.assertEqual(self.asked, [], "already answered under another spelling")
        stored = R.refresh_open_source(self.path, ["me/lib"], check=self.check({"me/lib": self.PUBLIC}),
                                       now=1000 + R.RECHECK_AFTER + 1)
        self.assertEqual(self.asked, ["me/lib"])
        self.assertEqual(list(stored["repos"]), ["me/lib"], "one answer kept per repository")
        self.assertEqual(list(stored["at"]), ["me/lib"])

    def test_a_damaged_store_is_still_read_safely(self):
        R.save_open_source(self.path, {"repos": {"me/a": {"public": True}}, "at": {"me/a": "x"},
                                       "checked_at": "yesterday", "paused_until": "soon", "paused_reason": "rate_limited"})
        now = 1000 + R.RECHECK_AFTER + 1
        stored = R.refresh_open_source(self.path, ["me/a"], check=self.check({"me/a": self.PUBLIC}), now=now)
        self.assertEqual(self.asked, ["me/a"], "an unreadable time means asked again, never a crash")
        self.assertTrue(stored["repos"]["me/a"]["public"])
        self.assertEqual(R.open_source_status(self.path, ["me/a"], now=now), "ok")

    def test_the_chapter_comes_and_goes_with_the_answer(self):
        import dashboard as D
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "lib")
            (repo / ".git").mkdir(parents=True)
            (repo / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/me/lib\n', encoding="utf-8")
            (repo / "LICENSE").write_text(MIT_TEXT, encoding="utf-8")
            files = [agg(project="lib", cwd=str(repo), records=prompts(TODAY.isoformat(), 3))]

            def made(answers):
                self.asked.clear()
                with mock.patch.object(D, "_refresh_locked"), mock.patch.object(D, "sync_peers_now"), \
                        mock.patch.object(D, "_replay_files", return_value=(files, HERE)), \
                        mock.patch.object(D, "_devices_meta", return_value=DEVICES), \
                        mock.patch.object(D, "_replay_open_source_path", return_value=os.path.join(tmp, f"os{len(answers)}.json")), \
                        mock.patch.object(R, "check_repository", self.check(answers)), \
                        mock.patch.object(D._dt, "date", wraps=D._dt.date) as day:
                    day.today.return_value = TODAY
                    return D.build_replay()
            body = made({"me/lib": self.PUBLIC})
            self.assertEqual(self.asked, ["me/lib"], "nobody had to ask for it")
            self.assertIn("open_source", body["profile"]["chapters"])
            self.assertEqual(body["profile"]["open_source"]["repositories"][0]["slug"], "me/lib")
            body = made({})
            self.assertNotIn("open_source", body["profile"]["chapters"], "no open-source work: no chapter")
            self.assertIsNone(body["profile"]["open_source"])

    def test_only_licensed_projects_are_asked_about_and_the_status_is_reported(self):
        import dashboard as D
        with tempfile.TemporaryDirectory() as tmp:
            def checkout(name, license_text=None):
                repo = Path(tmp, name)
                (repo / ".git").mkdir(parents=True)
                (repo / ".git" / "config").write_text(f'[remote "origin"]\n\turl = https://github.com/me/{name}\n', encoding="utf-8")
                if license_text:
                    (repo / "LICENSE").write_text(license_text, encoding="utf-8")
                return str(repo)
            files = [agg(project=n, cwd=checkout(n, t), records=prompts(TODAY.isoformat(), 3))
                     for n, t in (("lib", MIT_TEXT), ("bare", None), ("mystery", "Do what you like with it."))]
            store = os.path.join(tmp, "os.json")

            def made(answers):
                self.asked.clear()
                with mock.patch.object(D, "_refresh_locked"), mock.patch.object(D, "sync_peers_now"), \
                        mock.patch.object(D, "_replay_files", return_value=(files, HERE)), \
                        mock.patch.object(D, "_devices_meta", return_value=DEVICES), \
                        mock.patch.object(D, "_replay_open_source_path", return_value=store), \
                        mock.patch.object(R, "check_repository", self.check(answers)), \
                        mock.patch.object(sys, "stderr", io.StringIO()), \
                        mock.patch.object(D._dt, "date", wraps=D._dt.date) as day:
                    day.today.return_value = TODAY
                    return D.build_replay()
            body = made({"me/lib": self.PUBLIC})
            self.assertEqual(self.asked, ["me/lib"], "no license file, or an unknown one: the name never leaves")
            self.assertEqual(body["open_source"]["candidates"], 1)
            self.assertEqual(body["open_source"]["checked"], 1)
            self.assertEqual(body["open_source"]["status"], "ok")
            self.assertEqual(body["profile"]["open_source"]["repositories"][0]["license"], "MIT")
            os.remove(store)
            body = made({"me/lib": RuntimeError("rate limited")})
            self.assertEqual(body["open_source"]["status"], "rate_limited")
            self.assertIsNone(body["profile"]["open_source"])
            self.assertNotIn("open_source", body["profile"]["chapters"])
            os.remove(store)
            body = made({"me/lib": RuntimeError("Could not reach GitHub.")})
            self.assertEqual(body["open_source"]["status"], "unreachable")
            os.remove(store)
            import threading
            gate, real = threading.Event(), R.refresh_open_source
            slow = lambda slug: gate.wait(5) and self.PUBLIC
            with mock.patch.object(D, "_refresh_locked"), mock.patch.object(D, "sync_peers_now"), \
                    mock.patch.object(D, "_replay_files", return_value=(files, HERE)), \
                    mock.patch.object(D, "_devices_meta", return_value=DEVICES), \
                    mock.patch.object(D, "_replay_open_source_path", return_value=store), \
                    mock.patch.object(R, "check_repository", slow), \
                    mock.patch.object(R, "refresh_open_source", side_effect=lambda path, slugs: real(path, slugs, budget=0.05)), \
                    mock.patch.object(D._dt, "date", wraps=D._dt.date) as day:
                day.today.return_value = TODAY
                body = D.build_replay()
            self.assertEqual(body["open_source"]["status"], "checking", "past the wait budget, still asking")
            gate.set()
            R._CHECKS[store].join(5)

    def test_two_spellings_of_one_repository_are_asked_about_once(self):
        import dashboard as D
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for folder, spelled in (("first", "Me/Lib"), ("second", "me/lib")):
                repo = Path(tmp, folder)
                (repo / ".git").mkdir(parents=True)
                (repo / ".git" / "config").write_text(f'[remote "origin"]\n\turl = https://github.com/{spelled}\n', encoding="utf-8")
                (repo / "LICENSE").write_text(MIT_TEXT, encoding="utf-8")
                files.append(agg(project=folder, cwd=str(repo), records=prompts(TODAY.isoformat(), 3)))
            with mock.patch.object(D, "_refresh_locked"), mock.patch.object(D, "sync_peers_now"), \
                    mock.patch.object(D, "_replay_files", return_value=(files, HERE)), \
                    mock.patch.object(D, "_devices_meta", return_value=DEVICES), \
                    mock.patch.object(D, "_replay_open_source_path", return_value=os.path.join(tmp, "os.json")), \
                    mock.patch.object(R, "check_repository", self.check({"Me/Lib": self.PUBLIC, "me/lib": self.PUBLIC})), \
                    mock.patch.object(D._dt, "date", wraps=D._dt.date) as day:
                day.today.return_value = TODAY
                body = D.build_replay()
            self.assertEqual(len(self.asked), 1, self.asked)
            self.assertEqual(body["open_source"]["candidates"], 1)
            self.assertEqual(body["open_source"]["status"], "ok")
            [repo] = body["profile"]["open_source"]["repositories"]
            self.assertEqual(len(repo["projects"]), 2, "both checkouts count toward it")

    def test_no_licensed_project_means_nothing_to_wait_for(self):
        import dashboard as D
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "lib")
            (repo / ".git").mkdir(parents=True)
            (repo / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/me/lib\n', encoding="utf-8")
            files = [agg(project="lib", cwd=str(repo), records=prompts(TODAY.isoformat(), 3))]
            with mock.patch.object(D, "_refresh_locked"), mock.patch.object(D, "sync_peers_now"), \
                    mock.patch.object(D, "_replay_files", return_value=(files, HERE)), \
                    mock.patch.object(D, "_devices_meta", return_value=DEVICES), \
                    mock.patch.object(D, "_replay_open_source_path", return_value=os.path.join(tmp, "os.json")), \
                    mock.patch.object(R, "check_repository", side_effect=AssertionError("asked about an unlicensed project")), \
                    mock.patch.object(D._dt, "date", wraps=D._dt.date) as day:
                day.today.return_value = TODAY
                body = D.build_replay()
            self.assertEqual(body["open_source"], {"candidates": 0, "checked_at": None, "status": "ok", "checked": 0})
            self.assertFalse(os.path.exists(os.path.join(tmp, "os.json")))


class FakeResponse:
    def __init__(self, body=b""):
        self.body, self.reads = body, []

    def read(self, n=-1):
        self.reads.append(n)
        return self.body if n < 0 else self.body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(code, headers=None, body=b""):
    import urllib.error
    from email.message import Message
    message = Message()
    for key, value in (headers or {}).items():
        message[key] = value
    return urllib.error.HTTPError("https://github.com/x", code, "x", message, io.BytesIO(body))


class FakeOpener:
    """Stands in for urllib's opener: each call answers (or raises) the next scripted step."""
    def __init__(self, *steps):
        self.steps, self.requests = list(steps), []

    def open(self, request, timeout=None):
        self.requests.append((request, timeout))
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


ADVERT = b"001e# service=git-upload-pack\n0000" + b"x" * 5000


class PublicCheck(unittest.TestCase):
    """check_repository asks github.com's git endpoint, not the REST API. No network here."""
    def ask(self, *steps, slug="me/lib"):
        opener = FakeOpener(*steps)
        return R.check_repository(slug, opener=opener), opener

    def test_a_public_repository_answers_with_the_git_advertisement(self):
        response = FakeResponse(ADVERT)
        answer, opener = self.ask(response)
        self.assertEqual(answer, {"public": True})
        request, timeout = opener.requests[0]
        self.assertEqual(request.full_url, "https://github.com/me/lib.git/info/refs?service=git-upload-pack")
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.get_header("User-agent"), "AgentTelemetry")
        self.assertNotIn("api.github.com", request.full_url)
        self.assertFalse({"Authorization", "Cookie"} & set(request.headers), "no credentials")
        self.assertLessEqual(max(response.reads), 1024, "never reads past the first kilobyte")

    def test_a_200_without_the_advertisement_is_not_public(self):
        self.assertEqual(self.ask(FakeResponse(b"<html>Sign in to GitHub</html>"))[0], {"public": False})
        self.assertEqual(self.ask(FakeResponse(b""))[0], {"public": False})

    def test_private_and_missing_repositories_are_not_public(self):
        self.assertEqual(self.ask(http_error(401))[0], {"public": False})
        self.assertEqual(self.ask(http_error(404))[0], {"public": False})

    def test_rate_limits_and_other_errors_raise_what_the_check_expects(self):
        for error, message in ((http_error(429), "rate limited"),
                               (http_error(403, {"X-RateLimit-Remaining": "0"}), "rate limited"),
                               (http_error(403, {"Retry-After": "60"}), "rate limited"),
                               (http_error(403, body=b"You have exceeded a secondary rate limit"), "rate limited"),
                               (http_error(403), "HTTP 403"), (http_error(500), "HTTP 500"),
                               (http_error(451), "HTTP 451")):
            with self.assertRaises(RuntimeError) as caught:
                self.ask(error)
            self.assertEqual(str(caught.exception), message)

    def test_a_timeout_or_network_error_is_unreachable(self):
        import socket
        import urllib.error
        for error in (socket.timeout("timed out"), TimeoutError(), urllib.error.URLError("no route"), OSError("down")):
            with self.assertRaises(RuntimeError) as caught:
                self.ask(error)
            self.assertEqual(str(caught.exception), "Could not reach GitHub.")

    def test_a_renamed_repository_is_followed_within_github_only(self):
        moved = http_error(301, {"Location": "https://github.com/new-owner/new-lib.git/info/refs?service=git-upload-pack"})
        answer, opener = self.ask(moved, FakeResponse(ADVERT))
        self.assertEqual(answer, {"public": True})
        self.assertEqual([r.full_url for r, _ in opener.requests][1],
                         "https://github.com/new-owner/new-lib.git/info/refs?service=git-upload-pack")
        relative = http_error(302, {"Location": "/new-owner/new-lib.git/info/refs?service=git-upload-pack"})
        self.assertEqual(self.ask(relative, FakeResponse(ADVERT))[0], {"public": True})
        for where in ("https://evil.example/me/lib.git/info/refs", "http://github.com/me/lib.git/info/refs",
                      "https://github.com.evil.example/x", "https://user:pw@github.com/me/lib",
                      "https://github.com:8443/me/lib", "ftp://github.com/me/lib", ""):
            answer, opener = self.ask(http_error(302, {"Location": where}), FakeResponse(ADVERT))
            self.assertEqual(answer, {"public": False}, where)
            self.assertEqual(len(opener.requests), 1, f"never followed: {where}")

    def test_a_malformed_redirect_is_not_public(self):
        answer, opener = self.ask(http_error(301, {"Location": "https://[::1/x"}), FakeResponse(ADVERT))
        self.assertEqual(answer, {"public": False})
        self.assertEqual(len(opener.requests), 1)

    def test_a_cut_off_or_garbled_answer_is_unreachable(self):
        import http.client

        class Truncated(FakeResponse):
            def read(self, n=-1):
                raise http.client.IncompleteRead(b"001e")
        for step in (http.client.IncompleteRead(b""), http.client.BadStatusLine("x"),
                     http.client.RemoteDisconnected("closed"), Truncated()):
            with self.assertRaises(RuntimeError) as caught:
                self.ask(step)
            self.assertEqual(str(caught.exception), "Could not reach GitHub.", type(step).__name__)

    def test_a_403_whose_body_is_cut_off_is_not_taken_for_a_limit(self):
        import http.client
        import urllib.error
        from email.message import Message

        class CutOff(io.BytesIO):
            def read(self, *a):
                raise http.client.IncompleteRead(b"")
        error = urllib.error.HTTPError("https://github.com/x", 403, "x", Message(), CutOff())
        with self.assertRaises(RuntimeError) as caught:
            self.ask(error)
        self.assertEqual(str(caught.exception), "HTTP 403")

    def test_at_most_three_redirects(self):
        hop = lambda: http_error(301, {"Location": "https://github.com/me/other.git/info/refs"})
        answer, opener = self.ask(hop(), hop(), hop(), FakeResponse(ADVERT))
        self.assertEqual(answer, {"public": True}, "three hops are followed")
        answer, opener = self.ask(hop(), hop(), hop(), hop(), FakeResponse(ADVERT))
        self.assertEqual(answer, {"public": False})
        self.assertEqual(len(opener.requests), 4, "a fourth redirect is refused")

    def test_bad_names_are_never_sent(self):
        for slug in ("", None, "me", "me/lib/extra", "../..", "me/..", "a b/c", "me/lib?x=1"):
            opener = FakeOpener()
            self.assertIsNone(R.check_repository(slug, opener=opener), repr(slug))
            self.assertEqual(opener.requests, [])

    def test_the_real_opener_uses_no_proxy_and_no_automatic_redirect(self):
        built = []
        with mock.patch.object(R.urllib.request, "build_opener",
                               side_effect=lambda *h: built.append(h) or FakeOpener(FakeResponse(ADVERT))):
            R.check_repository("me/lib")
        self.assertEqual({type(h).__name__ for h in built[0]}, {"ProxyHandler", "_NoRedirect"})
        self.assertEqual([h.proxies for h in built[0] if hasattr(h, "proxies")], [{}])


class LicenseDetection(unittest.TestCase):
    def test_each_license_is_recognised(self):
        for spdx, text in LICENSE_TEXTS.items():
            self.assertEqual(R.license_from_text(text), spdx, spdx)

    def test_whitespace_and_case_do_not_matter(self):
        squashed = " ".join(MIT_TEXT.split()).upper()
        self.assertEqual(R.license_from_text(squashed), "MIT")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["GPL-3.0"].replace("\n", "\r\n")), "GPL-3.0")

    def test_the_more_specific_license_wins(self):
        # A GPL-3.0 text names the AGPL; an LGPL names the GPL; the MPL and EPL name them all.
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["AGPL-3.0"]), "AGPL-3.0")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["GPL-3.0"]), "GPL-3.0")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["LGPL-3.0"]), "LGPL-3.0")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["LGPL-2.1"]), "LGPL-2.1")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["GPL-2.0"]), "GPL-2.0")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["MPL-2.0"]), "MPL-2.0")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["EPL-2.0"]), "EPL-2.0")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["BSD-3-Clause"]), "BSD-3-Clause")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["BSD-2-Clause"]), "BSD-2-Clause")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["ISC"]), "ISC")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["0BSD"]), "0BSD")

    def test_older_and_combined_gnu_texts(self):
        library_21 = ("                  GNU LIBRARY GENERAL PUBLIC LICENSE\n                       Version 2.1, February 1999\n"
                      "you may apply the terms of the ordinary GNU General Public License, version 2, instead\n")
        library_20 = ("                    GNU LIBRARY GENERAL PUBLIC LICENSE\n                       Version 2, June 1991\n"
                      "you may apply the terms of the ordinary GNU General Public License, version 2, instead\n")
        self.assertEqual(R.license_from_text(library_21), "LGPL-2.1")
        self.assertEqual(R.license_from_text(library_20), "LGPL-2.0", "not the GPL it quotes")
        combined = LICENSE_TEXTS["LGPL-3.0"] + "\n\n" + LICENSE_TEXTS["GPL-3.0"]
        self.assertEqual(R.license_from_text(combined), "LGPL-3.0", "an LGPL shipped with the GPL it builds on")
        self.assertEqual(R.license_from_text(LICENSE_TEXTS["GPL-2.0"] + "use the GNU Library General Public License instead\n"),
                         "GPL-2.0", "the GPL naming the Library GPL is still the GPL")

    def test_unknown_text_is_not_a_license(self):
        for text in ("", "All rights reserved.", "Proprietary. Do not copy.", "Licensed under the Acme Terms.",
                     "Permission is hereby granted, free of charge, to any person obtaining a copy of this software",
                     LICENSE_TEXTS["BSD-3-Clause"] + "\n4. All advertising materials mentioning features of this software "
                     "must display the following acknowledgement", None, 7):
            self.assertEqual(R.license_from_text(text), "", repr(text)[:40])

    def test_reads_the_checkouts_own_license_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "repo")
            (repo / ".git").mkdir(parents=True)
            (repo / "src" / "deep").mkdir(parents=True)
            self.assertEqual(R.checkout_license(str(repo / "src" / "deep")), "", "no license file")
            for name, spdx in (("LICENSE", "MIT"), ("LICENCE.md", "Apache-2.0"), ("COPYING", "GPL-3.0"),
                               ("UNLICENSE", "Unlicense"), ("license.txt", "BSL-1.0"), ("License.rst", "ISC")):
                for old in repo.iterdir():
                    if old.is_file():
                        old.unlink()
                (repo / name).write_text(LICENSE_TEXTS[spdx], encoding="utf-8")
                self.assertEqual(R.detect_license(str(repo)), spdx, name)
                self.assertEqual(R.checkout_license(str(repo / "src" / "deep")), spdx, f"{name} from a subfolder")

    def test_other_files_and_subfolders_do_not_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "repo")
            (repo / ".git").mkdir(parents=True)
            (repo / "sub").mkdir()
            (repo / "sub" / "LICENSE").write_text(MIT_TEXT, encoding="utf-8")
            (repo / "LICENSE-THIRD-PARTY").write_text(MIT_TEXT, encoding="utf-8")
            (repo / "README.md").write_text(MIT_TEXT, encoding="utf-8")
            (repo / "LICENSE.d").mkdir()
            self.assertEqual(R.detect_license(str(repo)), "")
            self.assertEqual(R.detect_license(str(Path(tmp, "missing"))), "")
            self.assertEqual(R.checkout_license(str(Path(tmp, "missing"))), "")
            self.assertEqual(R.checkout_license(""), "")

    def test_reads_at_most_64_kb_of_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "repo")
            (repo / ".git").mkdir(parents=True)
            (repo / "LICENSE").write_text("x " * 40_000 + MIT_TEXT, encoding="utf-8")   # the license starts past 64 KB
            self.assertEqual(R.detect_license(str(repo)), "")
            (repo / "LICENSE").write_text(MIT_TEXT + "x " * 400_000, encoding="utf-8")
            self.assertEqual(R.detect_license(str(repo)), "MIT")

    def test_a_worktree_reads_its_own_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "repo")
            (repo / ".git" / "worktrees" / "feature").mkdir(parents=True)
            (repo / ".git" / "config").write_text('[remote "origin"]\n\turl = git@github.com:me/repo.git\n', encoding="utf-8")
            (repo / ".git" / "worktrees" / "feature" / "commondir").write_text("../..\n", encoding="utf-8")
            work = Path(tmp, "feature")
            (work / "pkg").mkdir(parents=True)
            (work / ".git").write_text(f"gitdir: {repo / '.git' / 'worktrees' / 'feature'}\n", encoding="utf-8")
            (work / "LICENSE").write_text(LICENSE_TEXTS["BSD-3-Clause"], encoding="utf-8")
            self.assertEqual(R.checkout_license(str(work / "pkg")), "BSD-3-Clause")
            self.assertEqual(R.git_origin(str(work / "pkg")), "me/repo")


class FavoriteModel(unittest.TestCase):
    """"Your favorite buddy": the model that answered with the most tokens, on every device."""

    def records(self, day, **tokens_by_model):
        out = {f"{day}\t(user)": {"user": 2}}
        for model, tokens in tokens_by_model.items():
            out[f"{day}\t{model}"] = {"in": tokens, "asst": 1}
        return out

    def test_names_follow_the_dashboard_and_placeholders_are_no_model(self):
        self.assertEqual(R.model_name("Claude Opus 5.5"), "Claude Opus 5.5")
        self.assertEqual(R.model_name("GPT-6.1 Terra (fast)"), "GPT-6.1 Terra")
        self.assertEqual(R.model_name("Claude Opus 5.5 (US)"), "Claude Opus 5.5")
        for placeholder in ("(user)", "Unknown", "Auto", "(synthetic)", "<synthetic>", "codex-auto-review", "", None, 7):
            self.assertEqual(R.model_name(placeholder), "", placeholder)
        self.assertEqual(R.MODEL_SUFFIXES, (P.FAST_SUFFIX, P.US_SUFFIX), "the parser's request-option suffixes")
        # Both options on one request: the parser writes "(fast) (US)".
        self.assertEqual(R.model_name("Claude Opus 5" + P.FAST_SUFFIX + P.US_SUFFIX), "Claude Opus 5")
        self.assertEqual(R.model_name("Claude Opus 5 (US) (fast)"), "Claude Opus 5")
        self.assertEqual(R.model_name(R.model_name("Claude Opus 5 (fast) (US)")), "Claude Opus 5",
                         "a copy's names are read again: the same name both times")

    def test_a_model_named_by_its_file_keeps_only_the_file_name(self):
        for raw in ("/Users/example/private-team/fine-tune.gguf", "~/models/fine-tune.gguf",
                    "C:\\Users\\me\\fine-tune.gguf", "./weights/fine-tune.gguf", "models\\fine-tune.gguf",
                    "file:///Users/me/fine-tune.gguf"):
            self.assertEqual(R.model_name(raw), "fine-tune.gguf", raw)
        self.assertEqual(R.model_name("Qwen/Qwen3-Coder-30B"), "Qwen/Qwen3-Coder-30B", "a hub id is a name")
        deep = "/Users/example/" + "private-project-long-name/" * 6 + "fine-tune.gguf"
        self.assertEqual(R.model_name(deep), "fine-tune.gguf", "the file's name, before it is shortened")
        self.assertEqual(R.model_name("private-team/weights/fine-tune.gguf"), "fine-tune.gguf")
        self.assertEqual(R.model_name("private-team/fine-tune.gguf"), "fine-tune.gguf", "weights, not an id")
        self.assertEqual(R.model_name("org/team/fine-tune"), "fine-tune")
        self.assertEqual(R.model_name("private-team/fine-tune.gguf (fast) (US)"), "fine-tune.gguf",
                         "the request options are set aside first")
        self.assertEqual(R.model_name("https://models.example/fine-tune.gguf?tag=sample#demo"), "fine-tune.gguf")
        for raw in ("private-team/fine-tune.gguf (fast) (US)", deep + " (US)", "Qwen/Qwen3-Coder-30B (fast)",
                    "Claude Opus 5 (US) (fast)", "https://h/x.bin?a=1", " GPT-6.1  Terra "):
            once = R.model_name(raw)
            self.assertEqual(R.model_name(once), once, "a copy's names are read again on the other device")
        files = [agg(project="x", cwd="/Users/me/x",
                     records={"2026-04-01\t/Users/me/private-team/fine-tune.gguf": {"in": 50, "asst": 1}})]
        copy = R.portable(files, "pc", home="/Users/me", through=TODAY)
        self.assertEqual(copy["models"], {"fine-tune.gguf": {"2026-04-01": 50}})
        self.assertNotIn("private-team", json.dumps(copy))

    def test_the_most_tokens_wins_across_tools_and_speeds(self):
        files = [agg(source="claude", project="api", cwd="/Users/me/api",
                     records={**self.records("2026-03-02", **{"Claude Opus 5.5": 600, "Unknown": 100}),
                              **self.records("2026-03-03", **{"Claude Opus 5.5 (fast)": 100})}),
                 agg(source="copilot", project="api", cwd="/Users/me/api",
                     records=self.records("2026-03-04", **{"Claude Opus 5.5": 100, "GPT-6.2 Sol": 150})),
                 agg(source="codex", project="web", cwd="/Users/me/web",
                     records=self.records("2026-03-05", **{"GPT-6.2 Sol": 50, "GLM 5.3": 1}))]
        _, profile = build(files)
        m = profile["model"]
        self.assertEqual(m["name"], "Claude Opus 5.5", "a Claude model in Copilot still counts as that model")
        self.assertEqual(m["tokens"], 800)
        self.assertEqual(m["share"], 800 / 1101, "tokens no named model answered stay in the whole")
        self.assertEqual(m["dates"], ["2026-03-02", "2026-03-03", "2026-03-04"])
        self.assertEqual(m["days"], 3)
        self.assertEqual(m["maker"], "Anthropic")
        self.assertEqual(m["count"], 3)
        self.assertEqual([o["name"] for o in m["others"]], ["GPT-6.2 Sol", "GLM 5.3"])
        self.assertEqual(profile["chapters"].index("model"), profile["chapters"].index("tokens") + 1)

    def test_a_maker_that_is_not_known_is_left_unsaid(self):
        _, profile = build([agg(project="x", cwd="/Users/me/x", records=self.records("2026-04-01", **{"GLM 5.3": 9}))])
        self.assertEqual(profile["model"]["maker"], "")
        self.assertEqual(profile["model"]["others"], [])

    def test_no_named_model_means_no_chapter(self):
        _, profile = build([agg(source="cursor", project="x", cwd="/Users/me/x",
                                records=self.records("2026-04-01", Unknown=500, Auto=20))])
        self.assertIsNone(profile["model"])
        self.assertNotIn("model", profile["chapters"])
        self.assertIn("tokens", profile["chapters"])

    def test_paired_devices_and_copies_count_their_models(self):
        here = [agg(project="x", cwd="/Users/me/x", records=self.records("2026-04-01", **{"GPT-6.2 Sol": 300}))]
        paired = [agg(project="y", device=PC, records=self.records("2026-04-02", **{"Claude Opus 5.5": 200}))]
        laptop = [agg(project="z", records=self.records("2026-04-03", **{"Claude Opus 5.5": 200}))]
        copy = R.portable(laptop, "laptop-pairing-id", through=TODAY)
        self.assertEqual(copy["models"], {"Claude Opus 5.5": {"2026-04-03": 200}})
        data = R.collect(here + paired, HERE, home="/Users/me", through=R.window(TODAY),
                         copies=[{"device": LAPTOP, "data": copy}])
        self.assertEqual(data["model_devices"], sorted([HERE, PC, LAPTOP]))
        p = R.profile(data["rows"], data["hourly"], data["courtesy"], data["labels"], DEVICES, HERE, TODAY,
                      models=data["models"])
        self.assertEqual((p["model"]["name"], p["model"]["tokens"], p["model"]["days"]), ("Claude Opus 5.5", 400, 2))

    def test_a_copy_from_an_older_version_has_no_models_and_is_left_out(self):
        laptop = [agg(project="z", records=self.records("2026-04-03", **{"Claude Opus 5.5": 900}))]
        copy = R.portable(laptop, "laptop", through=TODAY)
        copy.pop("models")
        here = [agg(project="x", cwd="/Users/me/x", records=self.records("2026-04-01", **{"GPT-6.2 Sol": 300}))]
        data = R.collect(here, HERE, home="/Users/me", through=R.window(TODAY), copies=[{"device": LAPTOP, "data": copy}])
        self.assertEqual(data["models"], {"GPT-6.2 Sol": {"2026-04-01": 300}})
        self.assertEqual(data["model_devices"], [HERE])
        p = R.profile(data["rows"], data["hourly"], data["courtesy"], data["labels"], DEVICES, HERE, TODAY,
                      models=data["models"])
        self.assertEqual(p["tokens"], 1200)
        self.assertEqual((p["model"]["name"], p["model"]["share"]), ("GPT-6.2 Sol", 0.25),
                         "the laptop's 900 tokens count in the whole although it names no model")

    def test_a_share_keeps_its_precision(self):
        files = [agg(project="x", cwd="/Users/me/x",
                     records=self.records("2026-04-01", **{"Claude Opus 5.5": 100_000, "GPT-6.2 Sol": 1}))]
        m = build(files)[1]["model"]
        self.assertLess(m["share"], 1, "another model answered too: never all of them")
        self.assertGreater(m["others"][0]["share"], 0, "it did answer: never 0%")

    def test_a_copys_models_are_checked_field_by_field(self):
        copy = {"format": 1, "projects": {}, "rows": [],
                "models": {"Claude Opus 5.5": {"2026-02-01": 10, "2025-12-31": 50, "x": 3, "2026-02-02": -4},
                           "Bad\u0000Name\n": {"2026-02-01": 5}, "GPT-6 (fast)": {"2026-02-03": 2},
                           "Unknown": {"2026-02-01": 7}, "Broken": ["2026-02-01"], "7": "nope"}}
        data = R.collect([], HERE, through=R.window(TODAY), copies=[{"device": LAPTOP, "data": copy}])
        self.assertEqual(data["models"], {"Claude Opus 5.5": {"2026-02-01": 10}, "Bad Name": {"2026-02-01": 5},
                                          "GPT-6": {"2026-02-03": 2}, "": {"2026-02-01": 7}})


class OpenSourceOnEveryDevice(unittest.TestCase):
    """A public, licensed repository found on another device counts too: its folder isn't here."""
    LIB = {"slug": "me/lib", "license": "MIT"}

    def test_a_copy_names_only_the_public_repositories_its_device_found(self):
        files = [agg(project="lib", cwd="/Users/me/lib", records=prompts("2026-05-01", 2)),
                 agg(project="secret", cwd="/Users/me/secret", records=prompts("2026-05-02", 2)),
                 agg(project="quiet", cwd="/Users/me/quiet", records={"2026-05-03\tGPT-6": {"in": 5, "asst": 1}})]
        asked = []

        def repos(folders):
            asked.append(sorted(folders.values()))
            return {pid: dict(self.LIB) for pid, folder in folders.items() if folder.endswith("/lib")}
        copy = R.portable(files, "pc", home="/Users/me", through=TODAY, repos=repos)
        self.assertEqual(asked, [["/Users/me/lib", "/Users/me/secret"]], "projects with prompts, by folder")
        lib = next(k for k, v in copy["projects"].items() if v == "lib")
        self.assertEqual(copy["open_source"], {lib: self.LIB})
        self.assertNotIn("secret", json.dumps(copy["open_source"]))
        self.assertNotIn("open_source", R.portable(files, "pc", home="/Users/me", through=TODAY),
                         "without a way to look, no repository is named")
        self.assertNotIn("/Users/me", json.dumps(copy))

    def test_a_copys_repositories_are_checked_field_by_field(self):
        copy = {"format": 1, "projects": {"p1": "lib", "p2": "two", "p3": "(unknown)", "p4": "four", "p5": "five"},
                "rows": [{"date": "2026-02-01", "source": "claude", "project": p, "user": 1} for p in ("p1", "p2", "p3", "p4", "p5")],
                "open_source": {"p1": {"slug": "me/lib", "license": "MIT"},
                                "p2": {"slug": "../../etc", "license": "MIT"},
                                "p3": {"slug": "me/x", "license": "MIT"},
                                "p4": {"slug": "me/four", "license": "MIT <script>"},
                                "p5": "me/five", "p9": {"slug": "me/nine", "license": "MIT"}}}
        data = R.collect([], HERE, through=R.window(TODAY), copies=[{"device": LAPTOP, "data": copy}])
        self.assertEqual(data["shared_repos"], {"me/lib": {"slug": "me/lib", "license": "MIT"}})
        self.assertEqual({r["label"]: r["repo"] for r in data["rows"]},
                         {"lib": "me/lib", "two": None, "(unknown)": None, "four": None, "five": None})

    def test_a_paired_device_names_its_repositories_per_log(self):
        here = [agg(project="site", cwd="/Users/me/site", records=prompts("2026-05-01", 1))]
        paired = [agg(project="lib", device=PC, records=prompts("2026-05-02", 3), replay_repo=dict(self.LIB)),
                  agg(project="lib", device=PC, records=prompts("2026-05-03", 3)),
                  agg(project="notes", device=PC, records={"2026-05-04\tGPT-6": {"in": 5, "asst": 1}},
                      replay_repo={"slug": "me/notes", "license": "MIT"}),
                  agg(project="store", device=PC, sessions=[
                      {"project": "kit", "records": prompts("2026-05-05", 1), "replay_repo": {"slug": "me/kit", "license": "ISC"}},
                      {"project": "other", "records": prompts("2026-05-05", 1)}],
                      replay_repo={"slug": "me/store", "license": "MIT"}),
                  agg(project="site", cwd="/Users/me/site", records=prompts("2026-05-06", 1), replay_repo=dict(self.LIB))]
        data = R.collect(here + paired, HERE, home="/Users/me", through=R.window(TODAY))
        shared = {v["slug"] for v in data["shared_repos"].values()}
        self.assertEqual(shared, {"me/lib", "me/kit"},
                         "prompts needed; a session names only its own; never this device's")

    def test_two_folders_with_one_label_keep_their_own_repositories(self):
        """A paired device's folders travel as labels, so its three "alpha" folders are one
        project here; each log still counts toward its own repository, or none."""
        paired = [agg(project="alpha", device=PC, records=prompts("2026-05-02", 1), replay_repo=dict(self.LIB)),
                  agg(project="alpha", device=PC, records=prompts("2026-05-03", 1),
                      replay_repo={"slug": "me/kit", "license": "ISC"}),
                  agg(project="alpha", device=PC, records=prompts("2026-05-04", 1))]
        data = R.collect(paired, HERE, home="/Users/me", through=R.window(TODAY))
        self.assertEqual(len({r["project"] for r in data["rows"]}), 1)
        found = R.open_source_activity(data["rows"], {}, {"me/lib": {"public": True}, "me/kit": {"public": True}},
                                       {"me/lib": "MIT", "me/kit": "ISC"})
        days = {r["slug"]: r["active_days"] for r in found["repositories"]}
        self.assertEqual(days, {"me/lib": 1, "me/kit": 1}, "the unclassified folder's day counts toward neither")

    def replay_with(self, tmp, here, copy, check, store=None):
        import dashboard as D
        with mock.patch.object(D, "REPLAY_SOURCES", [DashboardDeviceSources.Source(
                    [{"device": ACCOUNT_PC, "name": "Desk PC", "synced": 1.0, "status": "ok", "data": copy}])]), \
                mock.patch.object(D, "_refresh_locked"), mock.patch.object(D, "sync_peers_now"), \
                mock.patch.object(D, "_replay_files", return_value=(here, HERE)), \
                mock.patch.dict(D._state, {"files": {}}), \
                mock.patch.object(D, "_local_id", return_value=HERE), \
                mock.patch.object(D, "_devices_meta", return_value=[dict(DEVICES[0])]), \
                mock.patch.object(D, "_replay_open_source_path", return_value=store or os.path.join(tmp, "os.json")), \
                mock.patch.object(R, "check_repository", check), \
                mock.patch.object(D._dt, "date", wraps=D._dt.date) as day:
            day.today.return_value = TODAY
            return D.build_replay()["profile"]

    def test_a_check_that_did_not_finish_here_gives_way_to_the_other_devices_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "lib")
            (repo / ".git").mkdir(parents=True)
            (repo / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/me/lib\n', encoding="utf-8")
            (repo / "LICENSE").write_text(MIT_TEXT, encoding="utf-8")
            here = [agg(project="lib", cwd=str(repo), records=prompts("2026-05-01", 3), path="/l/1.jsonl")]
            pc = [agg(project="lib", records=prompts("2026-05-03", 2), path="/p/2.jsonl")]
            copy = R.portable(pc, "pc-pairing", through=TODAY)
            copy["open_source"] = {next(iter(copy["projects"])): dict(self.LIB)}

            def offline(slug):
                raise RuntimeError("unreachable")
            profile = self.replay_with(tmp, here, copy, offline)
            found = profile["open_source"]["repositories"]
            self.assertEqual([(r["slug"], r["active_days"]) for r in found], [("me/lib", 2)])

    def test_only_recent_answers_travel_in_a_copy(self):
        import dashboard as D
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "lib")
            (repo / ".git").mkdir(parents=True)
            (repo / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/me/lib\n', encoding="utf-8")
            (repo / "LICENSE").write_text(MIT_TEXT, encoding="utf-8")
            store = os.path.join(tmp, "os.json")
            now = time.time()
            # Public once, long ago; GitHub has asked for a wait since, so it isn't asked again now.
            R.save_open_source(store, {"version": 3, "repos": {"me/lib": {"public": True}},
                                       "at": {"me/lib": now - R.SHARE_MAX_AGE - 60},
                                       "paused_until": now + 600, "paused_reason": "rate_limited"})
            with mock.patch.object(D, "_replay_open_source_path", return_value=store), \
                    mock.patch.object(R, "check_repository", side_effect=AssertionError("paused")):
                self.assertEqual(D._replay_public_repos({"p1": str(repo)}), {})
            R.save_open_source(store, {"version": 3, "repos": {"me/lib": {"public": True}},
                                       "at": {"me/lib": now - 3600}})
            with mock.patch.object(D, "_replay_open_source_path", return_value=store):
                self.assertEqual(D._replay_public_repos({"p1": str(repo)}), {"p1": dict(self.LIB)})

    def test_an_answer_without_its_own_time_is_never_vouched_for(self):
        now = time.time()
        # Version 1 kept one time for every answer; it moves whenever any answer is kept.
        old = {"version": 1, "checked_at": now - 30 * 86400, "repos": {"me/lib": {"public": True}}}
        self.assertEqual(R.fresh_answers(old, R.SHARE_MAX_AGE, now), {})
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "os.json")
            R.save_open_source(path, old)
            R._keep_answers(path, {"me/other": {"public": False}}, now=now)
            stored = R.load_open_source(path)
            self.assertIn("me/lib", stored["repos"], "kept for this device's own Replay")
            self.assertEqual(set(R.fresh_answers(stored, R.SHARE_MAX_AGE, now)), {"me/other"})

    def test_a_fresh_answer_here_stands_without_a_checkout(self):
        """Checked private here a minute ago (its checkout since moved): another device's older
        "public" doesn't bring it back."""
        with tempfile.TemporaryDirectory() as tmp:
            store = os.path.join(tmp, "os.json")
            R.save_open_source(store, {"version": 3, "repos": {"me/lib": {"public": False}},
                                       "at": {"me/lib": time.time() - 60}})
            pc = [agg(project="lib", records=prompts("2026-05-03", 2), path="/p/2.jsonl")]
            copy = R.portable(pc, "pc-pairing", through=TODAY)
            copy["open_source"] = {next(iter(copy["projects"])): dict(self.LIB)}
            here = [agg(project="site", records=prompts("2026-05-01", 1), path="/l/1.jsonl")]
            profile = self.replay_with(tmp, here, copy, lambda slug: self.fail("nothing to ask"), store)
            self.assertIsNone(profile["open_source"])
            os.remove(store)
            profile = self.replay_with(tmp, here, copy, lambda slug: self.fail("nothing to ask"), store)
            self.assertEqual([r["slug"] for r in profile["open_source"]["repositories"]], ["me/lib"])

    def test_without_project_names_replay_asks_github_nothing(self):
        import dashboard as D
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "lib")
            (repo / ".git").mkdir(parents=True)
            (repo / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/me/lib\n', encoding="utf-8")
            (repo / "LICENSE").write_text(MIT_TEXT, encoding="utf-8")
            here = [agg(project="lib", cwd=str(repo), records=prompts("2026-05-01", 3), path="/l/1.jsonl")]
            pc = [agg(project="tool", records=prompts("2026-05-03", 2), path="/p/2.jsonl")]
            copy = R.portable(pc, "pc-pairing", through=TODAY)
            copy["open_source"] = {next(iter(copy["projects"])): {"slug": "me/tool", "license": "MIT"}}
            with mock.patch.object(D, "REPLAY_SOURCES", [DashboardDeviceSources.Source(
                        [{"device": ACCOUNT_PC, "name": "Desk PC", "synced": 1.0, "status": "ok", "data": copy}])]), \
                    mock.patch.object(D, "_refresh_locked"), mock.patch.object(D, "sync_peers_now"), \
                    mock.patch.object(D, "_replay_files", return_value=(here, HERE)), \
                    mock.patch.dict(D._state, {"files": {}}), \
                    mock.patch.object(D, "_local_id", return_value=HERE), \
                    mock.patch.object(D, "_devices_meta", return_value=[dict(DEVICES[0])]), \
                    mock.patch.object(D, "_replay_open_source_path", return_value=os.path.join(tmp, "os.json")), \
                    mock.patch.object(R, "check_repository", side_effect=AssertionError("names are off")), \
                    mock.patch.object(D._dt, "date", wraps=D._dt.date) as day:
                day.today.return_value = TODAY
                body = D.build_replay(open_source=False)
            self.assertIsNone(body["profile"]["open_source"])
            self.assertNotIn("open_source", body["profile"]["chapters"])
            self.assertEqual(body["open_source"]["candidates"], 0)
            self.assertEqual(body["profile"]["prompts"], 5, "the rest of the Replay is unchanged")

    def test_the_peer_export_is_made_again_when_an_answer_changes(self):
        import dashboard as D
        with tempfile.TemporaryDirectory() as tmp:
            store = os.path.join(tmp, "os.json")
            now = time.time()
            with mock.patch.object(D, "_replay_open_source_path", return_value=store), \
                    mock.patch.object(D, "_local_id", return_value=HERE), \
                    mock.patch.dict(D._state, {"files": {}}), \
                    mock.patch.dict(D._peer, {"export": None}):
                R.save_open_source(store, {"version": 3, "repos": {"me/lib": {"public": True}}, "at": {"me/lib": now}})
                public = D._export_body()[0]
                self.assertEqual(D._export_body()[0], public, "nothing changed: the same export")
                R.save_open_source(store, {"version": 3, "repos": {"me/lib": {"public": False}}, "at": {"me/lib": now}})
                self.assertNotEqual(D._export_body()[0], public, "now private: made again, without it")

    def test_the_dashboard_merges_repositories_from_every_device(self):
        import dashboard as D
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "lib")
            (repo / ".git").mkdir(parents=True)
            (repo / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/me/lib\n', encoding="utf-8")
            (repo / "LICENSE").write_text(MIT_TEXT, encoding="utf-8")
            here = [agg(project="lib", cwd=str(repo), records=prompts("2026-05-01", 3), path="/l/1.jsonl")]
            pc = [agg(project="lib", records=prompts("2026-05-02", 2), path="/p/1.jsonl"),
                  agg(project="tool", records=prompts("2026-05-03", 2), path="/p/2.jsonl")]

            def pc_repos(folders):
                return {}
            copy = R.portable(pc, "pc-pairing", through=TODAY, repos=pc_repos)
            ids = {v: k for k, v in copy["projects"].items()}
            copy["open_source"] = {ids["lib"]: {"slug": "Me/Lib", "license": "MIT"},
                                   ids["tool"]: {"slug": "me/tool", "license": "Apache-2.0"}}
            asked = []
            with mock.patch.object(D, "REPLAY_SOURCES", [DashboardDeviceSources.Source(
                        [{"device": ACCOUNT_PC, "name": "Desk PC", "os": "Windows 11", "synced": 1.0,
                          "status": "ok", "data": copy}])]), \
                    mock.patch.object(D, "_refresh_locked"), mock.patch.object(D, "sync_peers_now"), \
                    mock.patch.object(D, "_replay_files", return_value=(here, HERE)), \
                    mock.patch.object(D, "_devices_meta", return_value=[dict(DEVICES[0])]), \
                    mock.patch.dict(D._state, {"files": {}}), \
                    mock.patch.object(D, "_local_id", return_value=HERE), \
                    mock.patch.object(D, "_replay_open_source_path", return_value=os.path.join(tmp, "os.json")), \
                    mock.patch.object(R, "check_repository", lambda slug: asked.append(slug) or {"public": True}), \
                    mock.patch.object(D._dt, "date", wraps=D._dt.date) as day:
                day.today.return_value = TODAY
                profile = D.build_replay()["profile"]
            self.assertEqual(asked, ["me/lib"], "GitHub is asked only about this device's own checkouts")
            found = {r["slug"].casefold(): r for r in profile["open_source"]["repositories"]}
            self.assertEqual(set(found), {"me/lib", "me/tool"})
            self.assertEqual(found["me/lib"]["slug"], "me/lib", "this device's own spelling, not the copy's")
            self.assertEqual(found["me/lib"]["active_days"], 2, "one repository, worked on from both devices")
            self.assertEqual(found["me/tool"]["license"], "Apache-2.0")
            self.assertEqual(profile["open_source"]["devices"], 2)
            self.assertIn("open_source", profile["chapters"])

    def test_this_devices_own_check_stands_and_an_older_answer_gives_way(self):
        import dashboard as D
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "lib")
            (repo / ".git").mkdir(parents=True)
            (repo / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/me/lib\n', encoding="utf-8")
            (repo / "LICENSE").write_text(MIT_TEXT, encoding="utf-8")
            store = os.path.join(tmp, "os.json")
            pc = [agg(project="old", records=prompts("2026-05-02", 2), path="/p/1.jsonl")]
            copy = R.portable(pc, "pc-pairing", through=TODAY)
            copy["open_source"] = {next(iter(copy["projects"])): {"slug": "me/old", "license": "MIT"}}
            here = [agg(project="lib", cwd=str(repo), records=prompts("2026-05-01", 3), path="/l/1.jsonl")]
            pc.append(agg(project="lib", records=prompts("2026-05-03", 2), path="/p/2.jsonl"))
            copy2 = R.portable(pc, "pc-pairing", through=TODAY)
            ids = {v: k for k, v in copy2["projects"].items()}
            copy2["open_source"] = {ids["old"]: {"slug": "me/old", "license": "MIT"}, ids["lib"]: dict(self.LIB)}
            # An answer kept here from long ago, about a repository with no checkout here now.
            R.save_open_source(store, {"version": 3, "repos": {"me/old": {"public": False}}, "at": {"me/old": 1.0}})
            with mock.patch.object(D, "REPLAY_SOURCES", [DashboardDeviceSources.Source(
                        [{"device": ACCOUNT_PC, "name": "Desk PC", "synced": 1.0, "status": "ok", "data": copy2}])]), \
                    mock.patch.object(D, "_refresh_locked"), mock.patch.object(D, "sync_peers_now"), \
                    mock.patch.object(D, "_replay_files", return_value=(here, HERE)), \
                    mock.patch.dict(D._state, {"files": {}}), \
                    mock.patch.object(D, "_local_id", return_value=HERE), \
                    mock.patch.object(D, "_devices_meta", return_value=[dict(DEVICES[0])]), \
                    mock.patch.object(D, "_replay_open_source_path", return_value=store), \
                    mock.patch.object(R, "check_repository", lambda slug: {"public": False}), \
                    mock.patch.object(D._dt, "date", wraps=D._dt.date) as day:
                day.today.return_value = TODAY
                profile = D.build_replay()["profile"]
            slugs = [r["slug"] for r in profile["open_source"]["repositories"]]
            self.assertEqual(slugs, ["me/old"], "me/lib: this device asked GitHub just now; me/old: an old answer")

    def test_this_devices_copy_asks_github_and_names_public_licensed_checkouts(self):
        import dashboard as D
        with tempfile.TemporaryDirectory() as tmp:
            def checkout(name, licensed=True):
                repo = Path(tmp, name)
                (repo / ".git").mkdir(parents=True)
                (repo / ".git" / "config").write_text(f'[remote "origin"]\n\turl = git@github.com:me/{name}.git\n', encoding="utf-8")
                if licensed:
                    (repo / "LICENSE").write_text(MIT_TEXT, encoding="utf-8")
                return str(repo)
            folders = {"p1": checkout("lib"), "p2": checkout("private"), "p3": checkout("bare", licensed=False)}
            asked, budgets = [], []
            real = R.refresh_open_source

            def refresh(path, slugs, budget=R.CHECK_BUDGET):
                budgets.append(budget)
                return real(path, slugs, budget=budget,
                            check=lambda slug: asked.append(slug) or {"public": slug == "me/lib"})
            with mock.patch.object(D, "_replay_open_source_path", return_value=os.path.join(tmp, "os.json")), \
                    mock.patch.object(R, "refresh_open_source", refresh):
                found = D._replay_public_repos(folders)
            self.assertEqual(found, {"p1": {"slug": "me/lib", "license": "MIT"}})
            self.assertEqual(sorted(asked), ["me/lib", "me/private"], "never a project without a license")
            self.assertEqual(budgets, [D.REPLAY_COPY_CHECK_BUDGET])

    def test_the_peer_export_names_public_repositories_from_kept_answers_only(self):
        import dashboard as D
        with tempfile.TemporaryDirectory() as tmp:
            def checkout(name):
                repo = Path(tmp, name)
                (repo / ".git").mkdir(parents=True)
                (repo / ".git" / "config").write_text(f'[remote "origin"]\n\turl = https://github.com/me/{name}\n', encoding="utf-8")
                (repo / "LICENSE").write_text(MIT_TEXT, encoding="utf-8")
                return str(repo)
            lib, private = checkout("lib"), checkout("private")
            store = os.path.join(tmp, "os.json")
            now = time.time()
            R.save_open_source(store, {"version": 3, "repos": {"me/lib": {"public": True}, "me/private": {"public": False}},
                                       "at": {"me/lib": now - 3600, "me/private": now - 3600}})
            with mock.patch.object(D, "_replay_open_source_path", return_value=store), \
                    mock.patch.object(R, "check_repository", side_effect=AssertionError("an export never asks GitHub")):
                one = agg(project="lib", cwd=lib, records=prompts("2026-05-01", 1))
                two = agg(project="private", cwd=private)
                twins = [agg(project="twin", cwd=checkout("twin-a")), agg(project="twin", cwd=checkout("twin-b"))]
                R.save_open_source(store, {"version": 3, "at": {k: now - 3600 for k in ("me/lib", "me/private", "me/twin-a")},
                                           "repos": {"me/lib": {"public": True}, "me/private": {"public": False},
                                                     "me/twin-a": {"public": True}}})
                lookup = D._peer_repo_lookup(D._replay_shared_public(),
                                             [(str(n), a) for n, a in enumerate([one, two, *twins])])
                exported = D._export_agg(one, lookup)
                self.assertEqual(exported["replay_repo"], {"slug": "me/lib", "license": "MIT"})
                self.assertNotIn("replay_repo", D._export_agg(two, lookup))
                # A store (OpenCode, Hermes, OpenClaw, Cursor) records no folder per session: each is
                # the folder this device has under its project label, when it has exactly one.
                sessions = [{"project": "lib", "records": {}}, {"project": "private", "records": {}},
                            {"project": "twin", "records": {}}, {"project": "elsewhere", "records": {}}]
                store_agg = agg(source="opencode", project="store", sessions=sessions)
                out = D._export_agg(store_agg, lookup)
                self.assertEqual([s.get("replay_repo") for s in out["sessions"]],
                                 [{"slug": "me/lib", "license": "MIT"}, None, None, None])
                self.assertNotIn("replay_repo", out, "per session only")
                self.assertNotIn("replay_repo", sessions[0], "the ledger's own session is unchanged")
                self.assertNotIn(tmp, json.dumps(out), "no folder is exported for it")
            # An answer older than a week isn't vouched for: the repository may be private by now.
            R.save_open_source(store, {"version": 3, "repos": {"me/lib": {"public": True}},
                                       "at": {"me/lib": now - R.SHARE_MAX_AGE - 60}})
            with mock.patch.object(D, "_replay_open_source_path", return_value=store):
                self.assertIsNone(D._peer_repo_lookup(D._replay_shared_public())(lib, "lib"))
            os.remove(store)
            with mock.patch.object(D, "_replay_open_source_path", return_value=store):
                self.assertIsNone(D._peer_repo_lookup(D._replay_shared_public())(lib, "lib"),
                                  "never made a Replay: nothing to name")


class Saving(unittest.TestCase):
    MP4 = b"\0\0\0\x20ftypisom" + b"\0" * 20
    PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 8

    def test_saves_without_replacing(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = R.save_file("AgentTelemetry Replay 2026.mp4", self.MP4, tmp)
            second = R.save_file("AgentTelemetry Replay 2026.mp4", self.MP4, tmp)
            self.assertEqual(os.path.basename(first), "AgentTelemetry Replay 2026.mp4")
            self.assertEqual(os.path.basename(second), "AgentTelemetry Replay 2026 (2).mp4")
            R.save_file("AgentTelemetry Replay 2026 - 03 Your top project.png", self.PNG, tmp)
            # The share images were named "Recaps" until 2.3.8; a page open across the update still saves.
            R.save_file("AgentTelemetry Recaps 2026 - Portrait.png", self.PNG, tmp)

    def test_rejects_other_names_and_wrong_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("evil.mp4", "AgentTelemetry Replay 2026/../x.mp4", "AgentTelemetry Replay 2026.exe",
                         "AgentTelemetry Replay 2026..mp4", "../AgentTelemetry Replay 2026.mp4"):
                with self.assertRaises(ValueError, msg=name):
                    R.save_file(name, self.MP4, tmp)
            with self.assertRaises(ValueError):
                R.save_file("AgentTelemetry Replay 2026.mp4", self.PNG, tmp)
            with self.assertRaises(ValueError):
                R.save_file("AgentTelemetry Replay 2026 - Slides.zip", b"", tmp)
            self.assertEqual(os.listdir(tmp), [])


class CourtesyParser(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="replay-courtesy-")
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "session.jsonl"

    def line(self, n, text, ts="2026-10-10T12:00:00Z"):
        return json.dumps({"uuid": str(uuid.uuid5(uuid.NAMESPACE_OID, str(n))), "type": "user",
                           "timestamp": ts, "cwd": "/Users/me/x", "sessionId": "s1",
                           "message": {"role": "user", "content": text}}) + "\n"

    def test_claude_prompts_count_please_and_thanks_without_keeping_text(self):
        lines = [self.line(1, "Please fix the build"), self.line(2, "thanks, that worked"),
                 self.line(3, "pleased with it? thankful."), self.line(4, "Thank   you! pls ship"),
                 # Not typed by the person: a slash command and relayed agent messages.
                 self.line(5, "/review please"),
                 self.line(6, "[Message from the session Builder. Your reply goes back to it.]\nplease check"),
                 self.line(7, '<cross-session-message from="x">thank you</cross-session-message>'),
                 self.line(8, '["Builder" answered your message. Your next reply goes to you]\nthank you')]
        self.path.write_text("".join(lines), encoding="utf-8")
        agg = P.update_file(None, "claude", str(self.path), None, {})
        day = next(iter(agg["courtesy"]))
        self.assertEqual(agg["courtesy"][day], [4, 1, 1])
        self.assertEqual(agg["courtesy_version"], P._COURTESY_VERSION)
        self.assertNotIn("Please fix", json.dumps(agg["courtesy"]))

    def test_entries_without_the_marker_are_read_again(self):
        self.path.write_text(self.line(1, "please"), encoding="utf-8")
        agg = P.update_file(None, "claude", str(self.path), None, {})
        agg.pop("courtesy_version")
        agg.pop("courtesy")
        again = P.update_file(agg, "claude", str(self.path), None, {})
        self.assertEqual(list(again["courtesy"].values()), [[1, 1, 0]])

    def test_courtesy_counts_travel_to_paired_devices(self):
        import dashboard as D
        self.path.write_text(self.line(1, "please") + self.line(2, "Thank you!"), encoding="utf-8")
        agg = P.update_file(None, "claude", str(self.path), None, {})
        shared = D._export_agg(agg)
        self.assertEqual(list(shared["courtesy"].values()), [[2, 1, 1]])
        self.assertEqual(shared["courtesy"], agg["courtesy"])
        for counts in shared["courtesy"].values():
            self.assertTrue(all(isinstance(n, int) for n in counts), "numbers only, never prompt text")


if __name__ == "__main__":
    unittest.main()
