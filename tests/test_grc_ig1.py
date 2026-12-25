"""Synthetic-only contract tests for CIS RAM v2.2 IG1 workflows."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from functions import grc_auth  # noqa: E402
from workflows.grc_v2 import grc_ig1 as ig1  # noqa: E402

PROFILE = json.dumps({
    "version": "CIS RAM v2.2 IG1", "snapshot": "2024-02-29", "threshold": 6,
    "indices": {"synthetic-asset": 42}, "expectancy": {"42": [3, 2, 2, 1, 1]},
    "safeguards": [{"ref": "SYN-1", "asset": "synthetic-asset", "impacts": [1, 3, 2]}],
})


class FakeTables:
    """Minimal local double. It never reaches a live Bifrost table."""
    def __init__(self):
        self.rows = {
            "grc-frameworks": [{"id": "framework", "data": {"name": "Synthetic", "ig1_profile": PROFILE}}],
            "grc-assessments": [{"id": "assessment", "data": {
                "organization_id": "provider", "framework_id": "framework",
                "applied_organizations": ["customer-a", "customer-b"], "ig1_profile": PROFILE,
            }}],
            "grc-controls": [{"id": "control", "data": {"framework_id": "framework", "control_id": "SYN-1"}}],
            "grc-assessment-controls": [{"id": "assessment-control", "data": {
                "organization_id": "provider", "assessment_id": "assessment", "control_id": "control",
                "status": "partially_compliant", "ig1_maturity": 2,
            }}],
            "grc-assessment-control-overrides": [{"id": "override-a", "data": {
                "organization_id": "provider", "assessment_id": "assessment", "control_id": "control",
                "customer_organization_id": "customer-a", "status": "compliant", "ig1_maturity": 1,
            }}],
        }
        self.updates = []

    async def get(self, table, row_id):
        for row in self.rows.get(table, []):
            if row["id"] == row_id:
                return SimpleNamespace(id=row["id"], data=dict(row["data"]))
        return None

    async def query(self, table, where=None, limit=1000, offset=0, **_kwargs):
        where = where or {}
        rows = [SimpleNamespace(id=row["id"], data=dict(row["data"])) for row in self.rows.get(table, [])
                if all(row["data"].get(key) == value for key, value in where.items())]
        return SimpleNamespace(documents=rows[offset:offset + limit])

    async def update(self, table, row_id, payload):
        self.updates.append((table, row_id, dict(payload)))
        for row in self.rows.get(table, []):
            if row["id"] == row_id:
                row["data"].update(payload)
                return SimpleNamespace(id=row_id, data=dict(row["data"]))
        raise AssertionError(f"missing row {table}:{row_id}")


def install(monkeypatch, tables=None):
    context = SimpleNamespace(org_id="provider", user=SimpleNamespace(id="assessor"),
                              organization=SimpleNamespace(is_provider=True), is_platform_admin=False)
    monkeypatch.setattr(grc_auth, "context", context)
    tables = tables or FakeTables()
    monkeypatch.setattr(ig1, "tables", tables)
    return tables


def test_read_uses_framework_profile_customer_override_strict_threshold_and_read_only_what_if(monkeypatch):
    tables = install(monkeypatch)
    result = asyncio.run(ig1.grc_v2_get_ig1_scores("assessment", "customer-a", {"SYN-1": 2}))

    assert result["profile"] == {"configured": True, "source": "framework", "version": "CIS RAM v2.2 IG1",
                                 "snapshot": "2024-02-29", "threshold": 6, "safeguard_count": 1}
    score = result["scores"][0]
    assert score["control_id"] == "control" and score["assessment_control_id"] == "assessment-control"
    assert score["override_id"] == "override-a"
    assert score["effective"] == {"status": "compliant", "maturity": 1, "maturity_source": "override"}
    assert score["result"] == {"index": 42, "expectancy": 3, "impacts": [1, 3, 2], "score": 9,
                               "formula": "3 × max(1, 3, 2)", "below_threshold": False, "band": "Catastrophic"}
    # What-if 2 produces score 6, equal to—not below—the threshold.
    assert score["what_if_result"]["score"] == 6
    assert score["what_if_result"]["below_threshold"] is False
    assert score["maturity_previews"]["1"]["score"] == 9
    assert score["maturity_previews"]["5"]["score"] == 3
    assert tables.updates == []


def test_read_without_a_customer_uses_baseline_maturity(monkeypatch):
    install(monkeypatch)

    result = asyncio.run(ig1.grc_v2_get_ig1_scores("assessment"))

    assert result["customer_organization_id"] is None
    assert result["scores"][0]["override"] is None
    assert result["scores"][0]["effective"] == {
        "status": "partially_compliant", "maturity": 2, "maturity_source": "assessment_control",
    }
    assert result["scores"][0]["result"]["score"] == 6


def test_read_enforces_scope_and_surfaces_absent_or_incomplete_data(monkeypatch):
    tables = install(monkeypatch)
    with pytest.raises(ig1.UserError, match="outside.*scope"):
        asyncio.run(ig1.grc_v2_get_ig1_scores("assessment", "other-customer"))

    # Framework source wins over this legacy assessment fallback.
    tables.rows["grc-frameworks"][0]["data"].pop("ig1_profile")
    fallback = asyncio.run(ig1.grc_v2_get_ig1_scores("assessment", "customer-b"))
    assert fallback["profile"]["source"] == "assessment"
    tables.rows["grc-assessments"][0]["data"].pop("ig1_profile")
    absent = asyncio.run(ig1.grc_v2_get_ig1_scores("assessment", "customer-b"))
    assert absent["profile"] == {"configured": False, "source": None}
    assert absent["scores"] == []

    tables.rows["grc-frameworks"][0]["data"]["ig1_profile"] = PROFILE
    tables.rows["grc-assessment-controls"][0]["data"]["ig1_maturity"] = None
    missing_maturity = asyncio.run(ig1.grc_v2_get_ig1_scores("assessment", "customer-b"))
    assert missing_maturity["scores"][0]["reason"] == "Needs maturity"
    assert missing_maturity["scores"][0]["result"] is None
    tables.rows["grc-controls"].append({"id": "duplicate", "data": {"framework_id": "framework", "control_id": "SYN-1"}})
    ambiguous = asyncio.run(ig1.grc_v2_get_ig1_scores("assessment", "customer-b"))
    assert ambiguous["scores"][0]["reason"] == "Missing or ambiguous control"


@pytest.mark.parametrize("invalid", [0, 6, 1.5, "3", True])
def test_read_rejects_invalid_what_if_maturity(monkeypatch, invalid):
    install(monkeypatch)
    with pytest.raises(ig1.UserError, match="IG1 maturity must be an integer from 1 to 5 or null"):
        asyncio.run(ig1.grc_v2_get_ig1_scores("assessment", "customer-a", {"SYN-1": invalid}))


def test_read_accepts_null_what_if_and_refuses_unknown_safeguards(monkeypatch):
    tables = install(monkeypatch)
    empty = asyncio.run(ig1.grc_v2_get_ig1_scores("assessment", "customer-a", {"SYN-1": None}))
    assert empty["scores"][0]["what_if_result"] is None
    with pytest.raises(ig1.UserError, match="unknown safeguard|SYN-1"):
        asyncio.run(ig1.grc_v2_get_ig1_scores("assessment", "customer-a", {"OTHER": 3}))
    assert tables.updates == []


def test_profile_write_is_dry_run_then_confirmed_and_validated(monkeypatch):
    tables = install(monkeypatch)
    dry_run = asyncio.run(ig1.grc_v2_set_ig1_profile("framework", PROFILE))
    assert dry_run["mode"] == "dry_run" and dry_run["patch"]["ig1_profile"]
    assert tables.updates == []
    with pytest.raises(ig1.UserError, match="confirm_apply=true is required"):
        asyncio.run(ig1.grc_v2_set_ig1_profile("framework", PROFILE, apply=True))
    with pytest.raises(ig1.UserError, match="Threshold must be an integer from 2 to 9"):
        asyncio.run(ig1.grc_v2_set_ig1_profile("framework", PROFILE.replace('"threshold": 6', '"threshold": 1')))
    assert tables.updates == []
    applied = asyncio.run(ig1.grc_v2_set_ig1_profile("framework", PROFILE, apply=True, confirm_apply=True))
    assert applied["mode"] == "applied"
    assert tables.updates[0][:2] == ("grc-frameworks", "framework")
    assert json.loads(tables.updates[0][2]["ig1_profile"])["threshold"] == 6
    round_trip = asyncio.run(ig1.grc_v2_get_ig1_scores("assessment"))
    assert round_trip["profile"] == {"configured": True, "source": "framework", "version": "CIS RAM v2.2 IG1",
                                     "snapshot": "2024-02-29", "threshold": 6, "safeguard_count": 1}


@pytest.mark.parametrize("needle, replacement, error", [
    ('"indices": {"synthetic-asset": 42}', '"indices": {"synthetic-asset": 99}', "matching expectancy row"),
    ('"42": [3, 2, 2, 1, 1]', '"42": [3, 2]', "five scores"),
])
def test_profile_write_rejects_malformed_index_or_matrix_without_writing(monkeypatch, needle, replacement, error):
    tables = install(monkeypatch)
    malformed = PROFILE.replace(needle, replacement)
    with pytest.raises(ig1.UserError, match=error):
        asyncio.run(ig1.grc_v2_set_ig1_profile("framework", malformed))
    assert tables.updates == []


@pytest.mark.parametrize("invalid", [0, 6, 1.5, "3", True])
def test_maturity_write_requires_confirmed_exact_integer(monkeypatch, invalid):
    tables = install(monkeypatch)
    with pytest.raises(ig1.UserError, match="IG1 maturity must be an integer from 1 to 5 or null"):
        asyncio.run(ig1.grc_v2_set_ig1_maturity("assessment-control", invalid))
    assert tables.updates == []
    assert asyncio.run(ig1.grc_v2_set_ig1_maturity("assessment-control", 3))["mode"] == "dry_run"
    with pytest.raises(ig1.UserError, match="confirm_apply=true is required"):
        asyncio.run(ig1.grc_v2_set_ig1_maturity("assessment-control", 3, apply=True))
    applied = asyncio.run(ig1.grc_v2_set_ig1_maturity("assessment-control", 3, apply=True, confirm_apply=True))
    assert applied["mode"] == "applied"
    assert tables.updates == [("grc-assessment-controls", "assessment-control", {"ig1_maturity": 3})]


def test_customer_maturity_never_creates_or_copies_an_override(monkeypatch):
    tables = install(monkeypatch)
    with pytest.raises(ig1.UserError, match="Create a customer override before setting its IG1 maturity"):
        asyncio.run(ig1.grc_v2_set_ig1_maturity("assessment-control", 4, "customer-b", apply=True, confirm_apply=True))
    assert tables.updates == []
    applied = asyncio.run(ig1.grc_v2_set_ig1_maturity("assessment-control", None, "customer-a", apply=True, confirm_apply=True))
    assert applied["mode"] == "applied"
    assert tables.updates == [("grc-assessment-control-overrides", "override-a", {"ig1_maturity": None})]


def test_maturity_writer_refuses_an_unconfigured_safeguard(monkeypatch):
    tables = install(monkeypatch)
    tables.rows["grc-controls"].append({"id": "other-control", "data": {"framework_id": "framework", "control_id": "OTHER"}})
    tables.rows["grc-assessment-controls"].append({"id": "other-assessment-control", "data": {
        "organization_id": "provider", "assessment_id": "assessment", "control_id": "other-control", "ig1_maturity": 2,
    }})

    with pytest.raises(ig1.UserError, match="not configured|safeguard"):
        asyncio.run(ig1.grc_v2_set_ig1_maturity("other-assessment-control", 4, apply=True, confirm_apply=True))
    assert tables.updates == []


def test_provider_assessment_is_not_exposed_by_customer_applicability(monkeypatch):
    tables = install(monkeypatch)
    monkeypatch.setattr(grc_auth, "context", SimpleNamespace(
        org_id="customer-a", organization=SimpleNamespace(is_provider=False), is_platform_admin=False,
    ))
    with pytest.raises(ig1.UserError):
        asyncio.run(ig1.grc_v2_get_ig1_scores("assessment", "customer-a"))
    with pytest.raises(ig1.UserError):
        asyncio.run(ig1.grc_v2_set_ig1_maturity("assessment-control", 5, "customer-a", apply=True, confirm_apply=True))
    assert tables.updates == []


def test_full_synthetic_profile_scores_each_safeguard_once(monkeypatch):
    tables = install(monkeypatch)
    profile = json.loads(PROFILE)
    profile["safeguards"] = [
        dict(profile["safeguards"][0], ref=f"SYN-{n}") for n in range(1, 57)
    ]
    for n in range(2, 57):
        tables.rows["grc-controls"].append({
            "id": f"c{n}", "data": {"framework_id": "framework", "control_id": f"SYN-{n}"},
        })
        tables.rows["grc-assessment-controls"].append({
            "id": f"ac{n}", "data": {
                "assessment_id": "assessment", "organization_id": "provider", "control_id": f"c{n}",
                "status": "not_applicable" if n == 56 else "compliant", "ig1_maturity": 5,
            },
        })
    asyncio.run(ig1.grc_v2_set_ig1_profile("framework", json.dumps(profile), apply=True, confirm_apply=True))
    scores = asyncio.run(ig1.grc_v2_get_ig1_scores("assessment"))["scores"]
    assert len(scores) == len({row["assessment_control_id"] for row in scores}) == 56
    assert scores[0]["result"]["score"] == 6
    assert all(row["result"]["score"] == 3 for row in scores[1:-1])
    assert scores[-1]["result"] is None and scores[-1]["reason"] == "Not applicable"
