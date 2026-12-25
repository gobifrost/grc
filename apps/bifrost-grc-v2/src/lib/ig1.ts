// Both the app and companion agent consume these workflow results.
export const IG1_READ = "workflows/grc_v2/grc_ig1.py::grc_v2_get_ig1_scores";
export const IG1_RATE = "workflows/grc_v2/grc_ig1.py::grc_v2_set_ig1_maturity";
export const IG1_SETUP = "workflows/grc_v2/grc_ig1.py::grc_v2_set_ig1_profile";

export interface ProfileSummary {
  configured: boolean;
  source: string;
  version: string;
  snapshot: string;
  threshold: number;
  safeguard_count: number;
}

export interface RiskResult {
  score: number;
  index: number;
  expectancy: number;
  impacts: number[];
  below_threshold: boolean;
  band: string;
}

export interface SafeguardScore {
  ref: string;
  assessment_control_id: string | null;
  override_id: string | null;
  effective: { maturity: number | null; maturity_source: string | null; status: string | null } | null;
  reason: string | null;
  result: RiskResult | null;
  maturity_previews: Record<string, RiskResult>;
}

export interface Ig1Report {
  profile: ProfileSummary;
  scores: SafeguardScore[];
}

export function category(row: Pick<SafeguardScore, "result">) {
  if (!row.result) return "unrated";
  return row.result.below_threshold ? "below" : "review";
}
