"""Case-scoped access to the supplied campaign evidence."""

from __future__ import annotations

import csv
import hashlib
import re
import sqlite3
from collections import defaultdict
from collections.abc import Mapping
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any


_CAMPAIGN_ID = re.compile(
    r"(?im)^\s*-\s+\*\*Campaign ID\*\*\s*`([^`\r\n]+)`\s*$"
)

_REPORT_SOURCES = {
    "outcomes": ("outcome_reports", "report_id", "outcome"),
    "secondary": ("secondary_reports", "report_id", "secondary"),
    "comparisons": ("ab_tests", "comparison_id", "comparison"),
    "segments": ("video_segment_metrics", "segment_report_id", "segment"),
}

_TOOL_VIEWS = {
    "get_brief": ("brief",),
    "get_scopes": ("scopes", "limits"),
    "get_performance": ("deliveries", "outcomes", "secondary"),
    "get_comparisons": ("comparisons",),
    "get_peer_evidence": ("scopes", "ads", "deliveries", "outcomes", "secondary", "segments"),
    "get_creative_metadata": ("ads", "segments"),
}


def load_requests(path: str | Path) -> list[dict[str, str]]:
    """Read request records, keeping every CSV value as a string."""
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = reader.fieldnames
        if not columns or len(set(columns)) != len(columns):
            raise ValueError(f"Invalid request CSV header: {path}")
        rows = []
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"Incorrect number of columns in {path} at line {reader.line_num}")
            rows.append(row)
        return rows


def _group_by(rows: list[dict], key: str) -> dict[Any, list[dict]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row[key]].append(row)
    return dict(grouped)


class EvidenceStore:
    """Index the supplied SQLite files once and expose copies of visible evidence."""

    def __init__(self, dataset_dir: str | Path):
        self.dataset_dir = Path(dataset_dir).resolve()
        self._briefs = self._load_briefs()
        scope_rows = self._read_table("case_scopes")
        ad_rows = self._read_table("ads")
        deliveries = self._read_table("delivery_report")
        self._scopes = {row["scope_id"]: row for row in scope_rows}
        self._case_scopes = _group_by(scope_rows, "case_id")
        self._ads = {row["ad_id"]: row for row in ad_rows}
        self._campaign_ads = _group_by(ad_rows, "campaign_id")
        self._scope_deliveries = _group_by(deliveries, "scope_id")
        self._ad_deliveries = _group_by(deliveries, "ad_id")
        self._scope_limits = _group_by(self._read_table("ad_limits"), "scope_id")
        self._reports = {
            name: _group_by(self._read_table(table), "delivery_id")
            for name, (table, _, _) in _REPORT_SOURCES.items()
        }

    def _read_table(self, table: str) -> list[dict]:
        path = self.dataset_dir / f"{table}.sqlite"
        uri = f"{path.as_uri()}?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            return [dict(row) for row in connection.execute(f'SELECT * FROM "{table}"')]

    def _load_briefs(self) -> dict[str, dict]:
        briefs = {}
        for path in sorted((self.dataset_dir / "campaign_briefs").glob("*.md")):
            raw = path.read_bytes()
            body = raw.decode("utf-8-sig")
            matches = _CAMPAIGN_ID.findall(body)
            if len(matches) != 1:
                raise ValueError(f"Expected one campaign ID in {path}")
            campaign_id = matches[0]
            if campaign_id in briefs:
                raise ValueError(f"More than one brief for {campaign_id}")
            briefs[campaign_id] = {
                "source_id": campaign_id,
                "path": path.relative_to(self.dataset_dir).as_posix(),
                "text": body,
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        return briefs

    def _client_deliveries(self, scopes: list[dict], campaign_id: str) -> list[dict]:
        deliveries = []
        for scope in scopes:
            for delivery in self._scope_deliveries.get(scope["scope_id"], ()):
                ad = self._ads[delivery["ad_id"]]
                if ad["campaign_id"] == campaign_id and ad["ad_source"] == "campaign":
                    deliveries.append(delivery)
        return deliveries

    def _peer_deliveries(self, campaign_id: str) -> list[dict]:
        return [
            delivery
            for ad in self._campaign_ads.get(campaign_id, ())
            if ad["ad_source"] == "peer"
            for delivery in self._ad_deliveries.get(ad["ad_id"], ())
            if self._scopes[delivery["scope_id"]]["case_id"] is None
        ]

    def bundle(self, request: Mapping[str, str], include_peer: bool = False) -> dict:
        """Retrieve evidence available to the given case by its decision cutoff."""
        case_id = request["case_id"]
        campaign_id = request["campaign_id"]
        cutoff = request["as_of"]
        if not case_id:
            raise ValueError("A nonempty case_id is required")
        if date.fromisoformat(cutoff).isoformat() != cutoff:
            raise ValueError("as_of must use YYYY-MM-DD format")

        client_scopes = self._case_scopes.get(case_id, [])
        delivery_rows = self._client_deliveries(client_scopes, campaign_id)
        if include_peer:
            delivery_rows.extend(self._peer_deliveries(campaign_id))

        result = {"request": dict(request), "brief": dict(self._briefs[campaign_id])}
        audit = {
            "case_id": case_id,
            "campaign_id": campaign_id,
            "as_of": cutoff,
            "include_peer": include_peer,
            "tables": {},
            "excluded_records": [],
            "ineligible_scope_ids": [row["scope_id"] for row in client_scopes if row["eligible"] == 0],
        }

        def retrieve(name, rows, source_key, filters, date_fields=()):
            included = []
            excluded = 0
            for row in rows:
                after_cutoff = next((field for field in date_fields if row[field] > cutoff), None)
                if after_cutoff:
                    audit["excluded_records"].append({
                        "table": name,
                        "source_id": row[source_key],
                        "reason": f"{after_cutoff}_after_cutoff",
                    })
                    excluded += 1
                else:
                    included.append(dict(row))
            result[name] = included
            audit["tables"][name] = {
                "included": len(included),
                "excluded": excluded,
                "filters": list(filters),
            }
            return included

        deliveries = retrieve(
            "deliveries", delivery_rows, "delivery_id",
            ["case scopes and matching campaign ads", "delivery_date <= as_of"]
            + (["same-campaign peer ads in peer scopes"] if include_peer else []),
            ("delivery_date",),
        )
        peer_scope_ids = dict.fromkeys(
            row["scope_id"] for row in deliveries if self._scopes[row["scope_id"]]["case_id"] is None
        )
        retrieve(
            "scopes", [*client_scopes, *(self._scopes[key] for key in peer_scope_ids)], "scope_id",
            ["case_id = request.case_id, including ineligible scopes"]
            + (["peer scope of visible peer delivery"] if include_peer else []),
        )
        ad_ids = dict.fromkeys(row["ad_id"] for row in deliveries)
        retrieve(
            "ads", (self._ads[key] for key in ad_ids), "ad_id",
            ["campaign_id = request.campaign_id", "ad_id referenced by visible delivery"],
        )

        visible_client_pairs = {
            (row["scope_id"], row["ad_id"])
            for row in deliveries if self._ads[row["ad_id"]]["ad_source"] == "campaign"
        }
        limit_rows = (
            row for scope in client_scopes
            for row in self._scope_limits.get(scope["scope_id"], ())
            if (row["scope_id"], row["ad_id"]) in visible_client_pairs
        )
        retrieve(
            "limits", limit_rows, "limit_id",
            ["scope_id and ad_id of visible client delivery", "reported_on <= as_of", "effective_on <= as_of"],
            ("reported_on", "effective_on"),
        )

        delivery_ids = [row["delivery_id"] for row in deliveries]
        for name, (_, id_field, _) in _REPORT_SOURCES.items():
            retrieve(
                name,
                (row for key in delivery_ids for row in self._reports[name].get(key, ())),
                id_field,
                ["delivery_id of visible delivery", "reported_on <= as_of"],
                ("reported_on",),
            )

        registry = {
            case_id: {"kind": "request", "record": result["request"]},
            campaign_id: {"kind": "brief", "record": result["brief"]},
        }
        for name, id_field, kind in (
            ("scopes", "scope_id", "scope"),
            ("ads", "ad_id", "ad"),
            ("deliveries", "delivery_id", "delivery"),
            ("limits", "limit_id", "limit"),
            *((name, id_field, kind) for name, (_, id_field, kind) in _REPORT_SOURCES.items() if name != "comparisons"),
        ):
            registry.update((row[id_field], {"kind": kind, "record": row}) for row in result[name])
        registry.update(
            (key, {"kind": "comparison", "record": rows})
            for key, rows in _group_by(result["comparisons"], "comparison_id").items()
        )
        result["source_registry"] = registry
        result["retrieval_audit"] = audit
        return result

    def tool(self, name: str, arguments: Mapping[str, Any], request: Mapping[str, str]) -> dict:
        """Expose fixed views without allowing arguments to change the case or cutoff."""
        if name not in _TOOL_VIEWS:
            raise ValueError(f"Unknown evidence tool: {name}")
        allowed = {"ad_id"} if name == "get_creative_metadata" else set()
        if set(arguments) - allowed:
            raise ValueError(f"Unsupported arguments for {name}")
        peer_only = name == "get_peer_evidence"
        bundle = self.bundle(request, include_peer=peer_only)
        result = {key: bundle[key] for key in _TOOL_VIEWS[name]}
        if peer_only:
            result["ads"] = [row for row in result["ads"] if row["ad_source"] == "peer"]
            result["scopes"] = [row for row in result["scopes"] if row["case_id"] is None]
            scopes = {row["scope_id"] for row in result["scopes"]}
            result["deliveries"] = [row for row in result["deliveries"] if row["scope_id"] in scopes]
            delivery_ids = {row["delivery_id"] for row in result["deliveries"]}
            for table in ("outcomes", "secondary", "segments"):
                result[table] = [row for row in result[table] if row["delivery_id"] in delivery_ids]
        elif "ad_id" in arguments:
            ad_id = arguments["ad_id"]
            result["ads"] = [row for row in result["ads"] if row["ad_id"] == ad_id]
            if not result["ads"]:
                raise ValueError("Creative is outside the visible case evidence")
            delivery_ids = {row["delivery_id"] for row in bundle["deliveries"] if row["ad_id"] == ad_id}
            result["segments"] = [row for row in result["segments"] if row["delivery_id"] in delivery_ids]
        return result
