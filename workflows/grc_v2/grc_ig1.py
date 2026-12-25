"""CIS RAM v2.2 IG1 scoring workflows for shared GRC assessments.

The profile is framework-owned so one operator-reviewed configuration can be
reused by each assessment of that framework.  Assessment-level profiles remain
readable only as a backwards-compatible fallback.
"""

from __future__ import annotations

import json
import math
from datetime import datetime
from typing import Any

from bifrost import UserError, tables, workflow

from functions.grc_auth import (
    require_organization_access,
    require_provider,
    require_row_access,
)
from functions.grc_scope import applies_to_organization


METHOD = "CIS RAM v2.2 IG1"
TABLE_FRAMEWORKS = "grc-frameworks"
TABLE_CONTROLS = "grc-controls"
TABLE_ASSESSMENTS = "grc-assessments"
TABLE_ASSESSMENT_CONTROLS = "grc-assessment-controls"
TABLE_ASSESSMENT_CONTROL_OVERRIDES = "grc-assessment-control-overrides"


def _row(document: Any) -> dict[str, Any] | None:
    if document is None:
        return None
    if isinstance(document, dict):
        data = document.get("data") if isinstance(document.get("data"), dict) else document
        output = dict(data)
        output["id"] = str(document.get("id") or output.get("id") or "")
        return output
    data = getattr(document, "data", None)
    if not isinstance(data, dict):
        return None
    output = dict(data)
    output["id"] = str(getattr(document, "id", None) or output.get("id") or "")
    return output


def _rows(result: Any) -> list[dict[str, Any]]:
    documents = getattr(result, "documents", None)
    if documents is None and isinstance(result, dict):
        documents = result.get("documents") or result.get("rows")
    if documents is None and isinstance(result, list):
        documents = result
    return [item for item in (_row(document) for document in (documents or [])) if item]


async def _get(table: str, row_id: str, *, resource: str) -> dict[str, Any]:
    if not row_id:
        raise UserError(f"{resource} is required")
    row = _row(await tables.get(table, row_id))
    if not row:
        raise UserError(f"{resource} not found")
    return row


async def _query(table: str, where: dict[str, Any]) -> list[dict[str, Any]]:
    return _rows(await tables.query(table, where=where, limit=1000))


def _integer(value: Any, maximum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= maximum


def _number_key(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("not a finite number")
    if isinstance(value, int) or value.is_integer():
        return str(int(value))
    return str(value)


def _check(valid: bool, message: str) -> None:
    if not valid:
        raise UserError(message)


def parse_ig1_profile(raw: str) -> dict[str, Any]:
    """Validate the persisted profile with the same scoring contract as the app."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise UserError(f"Invalid IG1 profile JSON: {exc}") from exc
    _check(isinstance(data, dict), f'Expected version "{METHOD}".')
    _check(data.get("version") == METHOD, f'Expected version "{METHOD}".')

    snapshot = data.get("snapshot")
    _check(isinstance(snapshot, str), "Enter a valid snapshot date (YYYY-MM-DD).")
    try:
        parsed_snapshot = datetime.strptime(snapshot, "%Y-%m-%d")
    except ValueError as exc:
        raise UserError("Enter a valid snapshot date (YYYY-MM-DD).") from exc
    _check(parsed_snapshot.strftime("%Y-%m-%d") == snapshot, "Enter a valid snapshot date (YYYY-MM-DD).")

    threshold = data.get("threshold")
    _check(_integer(threshold, 9) and threshold >= 2, "Threshold must be an integer from 2 to 9.")
    indices = data.get("indices")
    expectancy = data.get("expectancy")
    _check(isinstance(indices, dict) and isinstance(expectancy, dict), "Supply indices and expectancy tables.")

    normalized_expectancy: dict[str, list[int]] = {}
    for index, values in expectancy.items():
        _check(isinstance(index, str), "Invalid expectancy index.")
        try:
            normalized_index = _number_key(float(index))
        except (TypeError, ValueError):
            raise UserError("Invalid expectancy index.") from None
        _check(normalized_index == index, "Invalid expectancy index.")
        _check(
            isinstance(values, list) and len(values) == 5 and all(_integer(value, 3) for value in values),
            "Each expectancy row needs five scores from 1 to 3.",
        )
        normalized_expectancy[index] = list(values)

    validated_indices: dict[str, int | float] = {}
    for asset, index in indices.items():
        _check(isinstance(asset, str) and bool(asset.strip()), "Each asset needs a numeric index with a matching expectancy row.")
        try:
            index_key = _number_key(index)
        except ValueError:
            raise UserError("Each asset needs a numeric index with a matching expectancy row.") from None
        _check(index_key in normalized_expectancy, "Each asset needs a numeric index with a matching expectancy row.")
        validated_indices[asset] = index

    safeguards = data.get("safeguards")
    _check(isinstance(safeguards, list) and 0 < len(safeguards) <= 56, "Supply 1–56 IG1 safeguards.")
    refs: set[str] = set()
    normalized_safeguards: list[dict[str, Any]] = []
    for item in safeguards:
        _check(isinstance(item, dict), "Each safeguard needs a unique control reference.")
        ref = item.get("ref")
        _check(isinstance(ref, str) and bool(ref.strip()) and ref == ref.strip() and ref not in refs, "Each safeguard needs a unique control reference.")
        refs.add(ref)
        asset = item.get("asset")
        _check(isinstance(asset, str) and asset in validated_indices, f"Missing asset index for {ref}")
        impacts = item.get("impacts")
        _check(
            isinstance(impacts, list) and len(impacts) == 3 and all(_integer(value, 3) for value in impacts),
            f"Supply three impacts from 1 to 3 for {ref}",
        )
        normalized_safeguards.append({"ref": ref, "asset": asset, "impacts": list(impacts)})

    return {
        "version": METHOD,
        "snapshot": snapshot,
        "threshold": threshold,
        "indices": validated_indices,
        "expectancy": normalized_expectancy,
        "safeguards": normalized_safeguards,
    }


def _profile_summary(profile: dict[str, Any], source: str | None) -> dict[str, Any]:
    if not profile:
        return {"configured": False, "source": None}
    return {
        "configured": True,
        "source": source,
        "version": profile["version"],
        "snapshot": profile["snapshot"],
        "threshold": profile["threshold"],
        "safeguard_count": len(profile["safeguards"]),
    }


def _score(profile: dict[str, Any], safeguard: dict[str, Any], maturity: int) -> dict[str, Any]:
    index = profile["indices"][safeguard["asset"]]
    expectancy = profile["expectancy"][_number_key(index)][maturity - 1]
    impacts = list(safeguard["impacts"])
    score = expectancy * max(impacts)
    below_threshold = score < profile["threshold"]
    band = "Catastrophic" if score == 9 else "Below threshold" if below_threshold else "Needs review"
    return {
        "index": index,
        "expectancy": expectancy,
        "impacts": impacts,
        "score": score,
        "formula": f"{expectancy} × max({', '.join(str(item) for item in impacts)})",
        "below_threshold": below_threshold,
        "band": band,
    }


def _valid_maturity(value: Any) -> int | None:
    return value if _integer(value, 5) else None


def _require_write_confirmation(apply: bool, confirm_apply: bool, action: str) -> None:
    if type(apply) is not bool or type(confirm_apply) is not bool:
        raise UserError("Confirmation flags must be booleans.")
    if apply and not confirm_apply:
        raise UserError(f"confirm_apply=true is required before {action}.")


def _validate_framework_parent(assessment: dict[str, Any], framework: dict[str, Any]) -> str:
    owner = str(assessment.get("organization_id") or "").strip()
    if not owner:
        raise UserError("assessment has no organization_id")
    framework_owner = framework.get("organization_id")
    if framework_owner not in (None, "", owner):
        raise UserError("framework owner does not match its assessment owner")
    if str(assessment.get("framework_id") or "") != str(framework.get("id") or ""):
        raise UserError("assessment framework does not match the requested framework")
    return owner


def _authorize_assessment_customer(assessment: dict[str, Any], customer_organization_id: str) -> str:
    customer = require_organization_access(customer_organization_id, resource="IG1 assessment")
    require_row_access(assessment, resource="assessment")
    if not applies_to_organization(assessment, customer):
        raise UserError("customer organization is outside this assessment's scope")
    return customer


async def _assessment_context(assessment_id: str, customer_organization_id: str | None) -> tuple[dict[str, Any], dict[str, Any], str, list[dict[str, Any]]]:
    assessment = await _get(TABLE_ASSESSMENTS, assessment_id, resource="assessment")
    if customer_organization_id is None:
        require_provider("Provider access is required to read an assessment baseline.")
        require_row_access(assessment, resource="assessment")
    else:
        _authorize_assessment_customer(assessment, customer_organization_id)
    framework = await _get(TABLE_FRAMEWORKS, str(assessment.get("framework_id") or ""), resource="framework")
    owner = _validate_framework_parent(assessment, framework)
    controls = await _query(TABLE_CONTROLS, {"framework_id": framework["id"]})
    for control in controls:
        if control.get("organization_id") not in (None, "", owner):
            raise UserError("control owner does not match its assessment owner")
    return assessment, framework, owner, controls


def _public_control(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    return {key: row.get(key) for key in ("id", "control_id", "title")}


def _public_assessment_control(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    return {key: row.get(key) for key in ("id", "status", "ig1_maturity")}


def _configured_profile(assessment: dict[str, Any], framework: dict[str, Any]) -> dict[str, Any]:
    raw = framework.get("ig1_profile")
    if raw in (None, ""):
        raw = assessment.get("ig1_profile")
    if raw in (None, ""):
        raise UserError("No IG1 profile is configured for this assessment.")
    return parse_ig1_profile(str(raw))


def _validate_profile_controls(profile: dict[str, Any], controls: list[dict[str, Any]]) -> None:
    counts: dict[str, int] = {}
    for control in controls:
        ref = control.get("control_id")
        if isinstance(ref, str):
            counts[ref] = counts.get(ref, 0) + 1
    missing = [item["ref"] for item in profile["safeguards"] if counts.get(item["ref"], 0) != 1]
    if missing:
        raise UserError(f"Missing or ambiguous framework controls: {', '.join(missing)}.")


@workflow(
    name="grc_v2_get_ig1_scores",
    description="Read explained CIS RAM v2.2 IG1 assessment scores with what-if maturity previews.",
    category="grc",
    is_tool=True,
)
async def grc_v2_get_ig1_scores(
    assessment_id: str,
    customer_organization_id: str | None = None,
    what_if_maturities: dict[str, int | None] | None = None,
) -> dict[str, Any]:
    """Return scores without changing profile or maturity data."""
    assessment, framework, owner, controls = await _assessment_context(assessment_id, customer_organization_id)
    customer = customer_organization_id.strip() if customer_organization_id else None
    framework_raw = framework.get("ig1_profile")
    assessment_raw = assessment.get("ig1_profile")
    source = "framework" if framework_raw not in (None, "") else "assessment" if assessment_raw not in (None, "") else None
    raw_profile = framework_raw if source == "framework" else assessment_raw if source == "assessment" else None
    if raw_profile is None:
        return {
            "assessment_id": assessment["id"],
            "framework_id": framework["id"],
            "customer_organization_id": customer,
            "profile": _profile_summary({}, None),
            "scores": [],
        }
    profile = parse_ig1_profile(str(raw_profile))
    if what_if_maturities is not None and not isinstance(what_if_maturities, dict):
        raise UserError("what_if_maturities must map safeguard references to maturity values.")
    known_safeguards = {item["ref"] for item in profile["safeguards"]}
    for ref, maturity in (what_if_maturities or {}).items():
        if not isinstance(ref, str) or ref not in known_safeguards:
            raise UserError(f"unknown safeguard reference: {ref}")
        if maturity is not None and not _integer(maturity, 5):
            raise UserError("IG1 maturity must be an integer from 1 to 5 or null.")

    assessment_controls = await _query(TABLE_ASSESSMENT_CONTROLS, {"assessment_id": assessment["id"]})
    overrides = await _query(
        TABLE_ASSESSMENT_CONTROL_OVERRIDES,
        {"assessment_id": assessment["id"], "customer_organization_id": customer},
    ) if customer is not None else []
    for child in assessment_controls:
        if child.get("organization_id") != owner:
            raise UserError("assessment control owner does not match its assessment owner")
    for override in overrides:
        if override.get("organization_id") != owner:
            raise UserError("assessment control override owner does not match its assessment owner")
        if str(override.get("customer_organization_id") or "") != customer:
            raise UserError("assessment control override customer organization mismatch")

    score_rows: list[dict[str, Any]] = []
    for safeguard in profile["safeguards"]:
        matches = [control for control in controls if control.get("control_id") == safeguard["ref"]]
        control = matches[0] if len(matches) == 1 else None
        children = [row for row in assessment_controls if control and row.get("control_id") == control.get("id")]
        child = children[0] if len(children) == 1 else None
        child_overrides = [row for row in overrides if control and row.get("control_id") == control.get("id")]
        override = child_overrides[0] if len(child_overrides) == 1 else None
        result: dict[str, Any] = {
            "ref": safeguard["ref"],
            "asset": safeguard["asset"],
            "impacts": list(safeguard["impacts"]),
            "control_id": control.get("id") if control else None,
            "control": _public_control(control),
            "assessment_control_id": child.get("id") if child else None,
            "assessment_control": _public_assessment_control(child),
            "override_id": override.get("id") if override else None,
            "override": _public_assessment_control(override),
            "effective": None,
            "reason": None,
            "result": None,
            "what_if_result": None,
            "maturity_previews": {},
        }
        if not control or not child or len(child_overrides) > 1:
            result["reason"] = "Missing or ambiguous control"
            score_rows.append(result)
            continue
        effective_status = override.get("status") if override else child.get("status")
        raw_override_maturity = override.get("ig1_maturity") if override else None
        if override and raw_override_maturity is not None and not _integer(raw_override_maturity, 5):
            result["effective"] = {"status": effective_status, "maturity": None, "maturity_source": "override"}
            result["reason"] = "Invalid override maturity"
            score_rows.append(result)
            continue
        override_maturity = _valid_maturity(raw_override_maturity) if override else None
        baseline_maturity = _valid_maturity(child.get("ig1_maturity"))
        maturity = override_maturity if override_maturity is not None else baseline_maturity
        maturity_source = "override" if override_maturity is not None else "assessment_control" if baseline_maturity is not None else None
        result["effective"] = {"status": effective_status, "maturity": maturity, "maturity_source": maturity_source}
        if effective_status == "not_applicable":
            result["reason"] = "Not applicable"
            score_rows.append(result)
            continue
        previews = {str(value): _score(profile, safeguard, value) for value in range(1, 6)}
        result["maturity_previews"] = previews
        if maturity is None:
            result["reason"] = "Needs maturity"
        else:
            result["result"] = previews[str(maturity)]
        if safeguard["ref"] in (what_if_maturities or {}):
            what_if = (what_if_maturities or {})[safeguard["ref"]]
            result["what_if_result"] = previews[str(what_if)] if what_if is not None else None
        score_rows.append(result)

    return {
        "assessment_id": assessment["id"],
        "framework_id": framework["id"],
        "customer_organization_id": customer,
        "profile": _profile_summary(profile, source),
        "scores": score_rows,
    }


@workflow(
    name="grc_v2_set_ig1_profile",
    description="Validate and confirm-gate a reusable framework CIS RAM v2.2 IG1 profile.",
    category="grc",
    is_tool=True,
)
async def grc_v2_set_ig1_profile(
    framework_id: str,
    profile_json: str | None,
    apply: bool = False,
    confirm_apply: bool = False,
) -> dict[str, Any]:
    _require_write_confirmation(apply, confirm_apply, "setting an IG1 profile")
    require_provider("Provider access is required to set a shared IG1 profile.")
    framework = await _get(TABLE_FRAMEWORKS, framework_id, resource="framework")
    if framework.get("organization_id") not in (None, ""):
        require_row_access(framework, resource="framework")
    profile = None
    canonical_profile = None
    action = "clear_profile" if profile_json is None else "set_profile"
    if profile_json is not None:
        if not isinstance(profile_json, str):
            raise UserError("profile_json must be a JSON string or null.")
        profile = parse_ig1_profile(profile_json)
        controls = await _query(TABLE_CONTROLS, {"framework_id": framework["id"]})
        framework_owner = framework.get("organization_id")
        for control in controls:
            if control.get("organization_id") not in (None, "", framework_owner):
                raise UserError("control owner does not match its framework owner")
        _validate_profile_controls(profile, controls)
        canonical_profile = json.dumps(profile, separators=(",", ":"), ensure_ascii=False)
    result = {
        "mode": "applied" if apply else "dry_run",
        "action": action,
        "framework_id": framework["id"],
        "existing_profile_configured": framework.get("ig1_profile") not in (None, ""),
        "profile": _profile_summary(profile or {}, "framework" if profile else None),
        "patch": {"ig1_profile": canonical_profile},
    }
    if not apply:
        return result
    updated = _row(await tables.update(TABLE_FRAMEWORKS, framework["id"], result["patch"]))
    if not updated or updated.get("ig1_profile") != canonical_profile:
        raise UserError("Could not verify the saved framework profile.")
    return result


@workflow(
    name="grc_v2_set_ig1_maturity",
    description="Confirm-gated IG1 maturity update for a baseline assessment control or existing customer override.",
    category="grc",
    is_tool=True,
)
async def grc_v2_set_ig1_maturity(
    assessment_control_id: str,
    maturity: int | None,
    customer_organization_id: str | None = None,
    apply: bool = False,
    confirm_apply: bool = False,
) -> dict[str, Any]:
    _require_write_confirmation(apply, confirm_apply, "setting an IG1 maturity")
    if maturity is not None and not _integer(maturity, 5):
        raise UserError("IG1 maturity must be an integer from 1 to 5 or null.")
    child = await _get(TABLE_ASSESSMENT_CONTROLS, assessment_control_id, resource="assessment control")
    assessment = await _get(TABLE_ASSESSMENTS, str(child.get("assessment_id") or ""), resource="assessment")
    owner = require_row_access(assessment, resource="assessment")
    if child.get("organization_id") != owner:
        raise UserError("assessment control owner does not match its assessment owner")
    framework = await _get(TABLE_FRAMEWORKS, str(assessment.get("framework_id") or ""), resource="framework")
    _validate_framework_parent(assessment, framework)
    control = await _get(TABLE_CONTROLS, str(child.get("control_id") or ""), resource="control")
    if str(control.get("framework_id") or "") != framework["id"]:
        raise UserError("assessment control does not belong to its assessment framework")
    if control.get("organization_id") not in (None, "", owner):
        raise UserError("control owner does not match its assessment owner")
    profile = _configured_profile(assessment, framework)
    if control.get("control_id") not in {item["ref"] for item in profile["safeguards"]}:
        raise UserError("assessment control is not configured as an IG1 safeguard")

    target = child
    target_kind = "assessment_control"
    customer = None
    if customer_organization_id is None:
        require_provider("Provider access is required to set baseline IG1 maturity.")
        require_row_access(child, resource="assessment control")
    else:
        customer = _authorize_assessment_customer(assessment, customer_organization_id)
        matches = await _query(
            TABLE_ASSESSMENT_CONTROL_OVERRIDES,
            {
                "assessment_id": assessment["id"],
                "control_id": child["control_id"],
                "customer_organization_id": customer,
            },
        )
        if not matches:
            raise UserError("Create a customer override before setting its IG1 maturity.")
        if len(matches) != 1:
            raise UserError("Multiple customer overrides match this assessment control.")
        target = matches[0]
        if target.get("organization_id") != owner:
            raise UserError("assessment control override owner does not match its assessment owner")
        target_kind = "assessment_control_override"

    result = {
        "mode": "applied" if apply else "dry_run",
        "action": "set_maturity",
        "assessment_id": assessment["id"],
        "assessment_control_id": child["id"],
        "customer_organization_id": customer,
        "target": target_kind,
        "target_id": target["id"],
        "existing": _public_assessment_control(target),
        "patch": {"ig1_maturity": maturity},
    }
    if not apply:
        return result
    updated = _row(await tables.update(
        TABLE_ASSESSMENT_CONTROL_OVERRIDES if target_kind == "assessment_control_override" else TABLE_ASSESSMENT_CONTROLS,
        target["id"],
        result["patch"],
    ))
    if not updated or updated.get("ig1_maturity") != maturity:
        raise UserError("Could not verify the saved maturity rating.")
    result["row"] = _public_assessment_control(updated)
    return result
