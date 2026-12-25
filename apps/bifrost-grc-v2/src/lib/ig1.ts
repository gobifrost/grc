import type { AssessmentControl, Control } from "./types";

export const method = "CIS RAM v2.2 IG1";

type Safeguard = {
  ref: string;
  asset: string;
  impacts: [number, number, number];
};

export interface Profile {
  version: typeof method;
  snapshot: string;
  threshold: number;
  indices: Record<string, number>;
  expectancy: Record<string, number[]>;
  safeguards: Safeguard[];
}

function check(valid: unknown, message: string): asserts valid {
  if (!valid) throw new Error(message);
}

function record(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function integer(value: unknown, max: number): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= max;
}

function own(value: object, key: string) {
  return Object.prototype.hasOwnProperty.call(value, key);
}

// Validate persisted data on every load as well as on import.
export function parseProfile(raw: string): Profile {
  const data = JSON.parse(raw);
  check(record(data) && data.version === method, 'Expected version "' + method + '".');
  const { snapshot, threshold, indices, expectancy, safeguards } = data;
  check(typeof snapshot === "string" && /^\d{4}-\d{2}-\d{2}$/.test(snapshot)
    && Number.isFinite(Date.parse(snapshot)) && new Date(snapshot).toISOString().startsWith(snapshot),
    "Enter a valid snapshot date (YYYY-MM-DD).");
  check(integer(threshold, 9) && threshold >= 2, "Threshold must be an integer from 2 to 9.");
  check(record(indices) && record(expectancy), "Supply indices and expectancy tables.");
  for (const [index, values] of Object.entries(expectancy)) {
    check(Array.isArray(values) && values.length === 5 && values.every(v => integer(v, 3)),
      "Each expectancy row needs five scores from 1 to 3.");
    check(String(Number(index)) === index && Number.isFinite(Number(index)), "Invalid expectancy index.");
  }
  for (const [asset, index] of Object.entries(indices)) {
    check(asset.trim() && typeof index === "number" && Number.isFinite(index)
      && own(expectancy, String(index)), "Each asset needs a numeric index with a matching expectancy row.");
  }
  check(Array.isArray(safeguards) && safeguards.length > 0 && safeguards.length <= 56,
    "Supply 1–56 IG1 safeguards.");
  const refs = new Set<string>();
  for (const item of safeguards) {
    check(record(item) && typeof item.ref === "string" && item.ref.trim() && item.ref === item.ref.trim()
      && !refs.has(item.ref), "Each safeguard needs a unique control reference.");
    refs.add(item.ref);
    check(typeof item.asset === "string" && own(indices, item.asset), "Missing asset index for " + item.ref);
    check(Array.isArray(item.impacts) && item.impacts.length === 3 && item.impacts.every(v => integer(v, 3)),
      "Supply three impacts from 1 to 3 for " + item.ref);
  }
  return { version: method, snapshot, threshold, indices, expectancy, safeguards } as Profile;
}

export function assessmentScores(profile: Profile, controls: Control[], rows: AssessmentControl[]) {
  return profile.safeguards.map(({ ref, asset, impacts }) => {
    const matches = controls.filter(control => control.control_id === ref);
    const control = matches.length === 1 ? matches[0] : undefined;
    const results = control ? rows.filter(row => row.control_id === control.id) : [];
    const row = results.length === 1 ? results[0] : undefined;
    const base = { ref, control, row, reason: undefined, result: undefined };
    if (!row) return { ...base, reason: "Missing or ambiguous control" };
    if (row.status === "not_applicable") return { ...base, reason: "Not applicable" };
    const maturity = row.ig1_maturity;
    if (!integer(maturity, 5)) return { ...base, reason: "Needs maturity" };
    const index = profile.indices[asset];
    const expectancy = profile.expectancy[index][maturity - 1];
    const score = expectancy * Math.max(...impacts);
    const belowThreshold = score < profile.threshold;
    const band = score === 9 ? "Catastrophic" : belowThreshold ? "Below threshold" : "Needs review";
    return { ...base, result: { index, expectancy, impacts, score, belowThreshold, band } };
  });
}
