"""Independent source reconstruction. Do not import the agent's retrieval or analytics."""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import re
import sqlite3


class Archive:
    """Small read-only corpus indexed once, then filtered afresh for each decision."""

    def __init__(self, directory):
        root = Path(directory)
        self.root = root.resolve()
        self.briefs = {}
        for path in (root / "campaign_briefs").glob("*.md"):
            data = path.read_bytes()
            campaign = re.search(rb"campaign_\d+", data).group().decode()
            self.briefs[campaign] = dict(source_id=campaign, path=path.relative_to(root).as_posix(),
                                         sha256=sha256(data).hexdigest(), text=data.decode())

        def read(table):
            uri = (root / (table + ".sqlite")).resolve().as_uri() + "?mode=ro&immutable=1"
            with closing(sqlite3.connect(uri, uri=True)) as db:
                db.row_factory = sqlite3.Row
                return [dict(row) for row in db.execute(f"SELECT * FROM {table}")]

        self.ads = {x["ad_id"]: x for x in read("ads")}
        self.scopes = {x["scope_id"]: x for x in read("case_scopes")}
        self.by_case = defaultdict(list)
        self.peers = defaultdict(list)
        for item in read("delivery_report"):
            case = self.scopes[item["scope_id"]]["case_id"]
            ad = self.ads[item["ad_id"]]
            if case:
                self.by_case[case].append(item)
            elif ad["ad_source"] == "peer":
                self.peers[ad["campaign_id"]].append(item)
        self.reports = defaultdict(list)
        self.limits = defaultdict(list)
        for table, column in (("outcome_reports", "report_id"), ("secondary_reports", "report_id"),
                              ("ab_tests", "comparison_id"), ("video_segment_metrics", "segment_report_id")):
            for item in read(table):
                self.reports[item["delivery_id"]].append((item[column], item))
        for item in read("ad_limits"):
            self.limits[item["scope_id"], item["ad_id"]].append(item)


class Snapshot:
    """Only records available to this request. A signed report can outrank a later dashboard."""

    def __init__(self, archive, request):
        self.root = archive.root
        cid, campaign, cutoff = (request[k] for k in ("case_id", "campaign_id", "as_of"))
        self.request = request
        self.brief = archive.briefs[campaign]
        self.scopes = {k: v for k, v in archive.scopes.items() if v["case_id"] == cid}
        self.ads = {k: v for k, v in archive.ads.items() if v["campaign_id"] == campaign}
        self.records = {cid: request, campaign: self.brief, **self.scopes, **self.ads}
        self.comparisons = defaultdict(list)
        self.by_pair = defaultdict(list)
        self.reports = defaultdict(list)
        self.selected = {}
        self.limits = {}
        self.deliveries = {}
        for d in archive.by_case[cid] + archive.peers[campaign]:
            if d["delivery_date"] > cutoff or d["ad_id"] not in self.ads:
                continue
            did, scope = d["delivery_id"], d["scope_id"]
            pair = scope, d["ad_id"]
            self.by_pair[pair].append(d)
            self.records[scope] = archive.scopes[scope]
            self.records[did] = self.deliveries[did] = d
            for uid, row in archive.reports[did]:
                if row["reported_on"] > cutoff:
                    continue
                if "comparison_id" in row:
                    self.comparisons[uid].append(row)
                    self.records[uid] = self.comparisons[uid]
                else:
                    self.records[uid] = row
                    self.reports[did].append(row)
            for lim in archive.limits[pair]:
                if max(lim["effective_on"], lim["reported_on"]) <= cutoff:
                    self.records[lim["limit_id"]] = lim
                    prev = self.limits.get(pair)
                    if not prev or (lim["effective_on"], lim["reported_on"]) > (prev["effective_on"], prev["reported_on"]):
                        self.limits[pair] = lim
            primary = [x for x in self.reports[did] if x.get("stage") == "outcome"
                       and x["event"] == request["success_event"]]
            if "signed seven-day reconciliation" in request["question"].lower():
                primary = [x for x in primary if "signed seven-day" in (x["measurement_definition"] or "").lower()]
            secondary = [x for x in self.reports[did] if x.get("metric") == request["secondary_metric"]]
            self.selected[did] = {"outcome": self.latest(primary), "secondary": self.latest(secondary),
                                  "limit": self.limits.get(pair)}

    @staticmethod
    def latest(rows):
        return max(rows, key=lambda x: x["reported_on"], default=None)

    def eligible(self, pair):
        scope, ad = pair
        return (pair in self.by_pair and self.scopes.get(scope, {}).get("eligible") == 1
                and self.ads[ad]["ad_source"] == "campaign")
