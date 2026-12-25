import { useEffect, useState } from "react";
import { useWorkflowMutation } from "bifrost";
import { toast } from "sonner";
import { RefreshCw } from "lucide-react";
import { IG1_READ, IG1_RATE, category, type Ig1Report, type SafeguardScore } from "../../lib/ig1";
import type { AssessmentControl } from "../../lib/types";
import "./ig1.css";

const categories = {
  review: { label: "Needs review", color: "var(--cv-danger)" },
  unrated: { label: "Unscored", color: "var(--bf-warning)" },
  below: { label: "Below threshold", color: "var(--cv-success)" },
};
type Category = keyof typeof categories;

export function riskLabel(row: SafeguardScore) {
  if (!row.result) return row.reason || "Unscored";
  return "Risk " + row.result.score + "/9 · " + row.result.band;
}

export function useIg1Review(enabled: boolean, assessmentId: string, customer: string, rows: AssessmentControl[]) {
  const { mutate: read } = useWorkflowMutation<Ig1Report>(IG1_READ);
  const { mutate: write, loading: saving } = useWorkflowMutation(IG1_RATE);
  const [filter, setFilter] = useState<Category | null>(null);
  const [revision, setRevision] = useState(0);
  const [response, setResponse] = useState<{ key: string; report?: Ig1Report; error?: string }>();
  const key = JSON.stringify([assessmentId, customer, revision,
    rows.map(r => [r.id, r.status, r.ig1_maturity, r.updated_at])]);
  const refresh = () => setRevision(n => n + 1);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    read({ assessment_id: assessmentId, customer_organization_id: customer || null })
      .then(report => {
        if (!cancelled) setResponse({ key, report });
      })
      .catch(error => {
        if (!cancelled) setResponse({ key, error: String(error) });
      });
    return () => { cancelled = true; };
  }, [enabled, assessmentId, customer, key, read]);

  async function save(row: SafeguardScore, maturity: number | null) {
    try {
      await write({
        assessment_control_id: row.assessment_control_id,
        customer_organization_id: customer || null,
        maturity, apply: true, confirm_apply: true,
      });
      refresh();
      toast.success("Maturity saved for " + row.ref);
    } catch (error) {
      toast.error(String(error));
    }
  }

  const current = enabled && response?.key === key ? response : undefined;
  const report = current?.report;
  const scores = report?.scores ?? [];
  const byId = new Map(scores.map(row => [row.assessment_control_id, row]));
  const focused = report && filter ? rows.filter(row => {
    const score = byId.get(row.id);
    return score && category(score) === filter;
  }).sort((a, b) => (byId.get(b.id)?.result?.score ?? 0) - (byId.get(a.id)?.result?.score ?? 0)) : null;
  return { report, error: current?.error, byId, filter, setFilter, focused, refresh, customer, save, saving };
}

type Review = ReturnType<typeof useIg1Review>;

export function Ig1Summary({ review }: { review: Review }) {
  const { report, error, filter, setFilter, refresh } = review;
  if (error || (report && !report.profile.configured)) {
    return <div className="ig1-summary">
      <div className="ig1-line">
        <span role="alert">IG1 unscored · {error || "Check the framework scoring profile."}</span>
        <button className="cv-btn cv-btn--secondary cv-btn--sm" onClick={refresh}>Retry</button>
      </div>
    </div>;
  }
  if (!report) return <p className="cv-small" role="status">Checking safeguard risk…</p>;
  const { profile, scores } = report;
  const groups = (Object.keys(categories) as Category[]).map(id => ({
    id, ...categories[id], count: scores.filter(row => category(row) === id).length,
  }));
  const unmatched = scores.filter(row => !row.assessment_control_id);
  return (
    <section className="ig1-summary" aria-label="Safeguard risk">
      <div className="ig1-line">
        <div>
          <strong className="cv-h3">Safeguard risk</strong>
          <p className="ig1-meta">{profile.version} · {profile.snapshot} · Review scores of {profile.threshold} or higher</p>
        </div>
        <button className="cv-btn cv-btn--ghost cv-btn--sm" onClick={refresh} aria-label="Refresh risk scores">
          {scores.length} of 56 configured <RefreshCw size={14} />
        </button>
      </div>
      <div className="ig1-rail" aria-hidden="true">
        {groups.map(group => group.count > 0 && <span key={group.id}
          style={{ flex: group.count, background: group.color }} />)}
      </div>
      <div className="ig1-filters" role="group" aria-label="Filter controls by risk">
        <button className="ig1-filter" aria-pressed={!filter} onClick={() => setFilter(null)}>All controls</button>
        {groups.map(group => (
          <button key={group.id} className="ig1-filter" aria-pressed={filter === group.id}
            onClick={() => setFilter(filter === group.id ? null : group.id)}>
            <span className="ig1-marker" style={{ background: group.color }} />
            <strong>{group.count}</strong>{group.label}
          </button>
        ))}
      </div>
      {unmatched.length > 0 && <p role="status">Check the framework mapping for {unmatched.map(s => s.ref).join(", ")}.</p>}
    </section>
  );
}

interface RatingProps {
  row: SafeguardScore;
  scope: string;
  canEdit: boolean;
  review: Review;
}

export function Ig1Rating({ row, scope, canEdit, review }: RatingProps) {
  const [draft, setDraft] = useState<number | null | undefined>();
  if (!row.effective) return <p className="ig1-meta">{row.reason}</p>;
  const inherited = review.customer && row.effective.maturity_source === "assessment_control";
  const selected = draft === undefined ? row.effective.maturity : draft;
  const preview = selected ? row.maturity_previews?.[selected] : null;
  const target = row.result && !row.result.below_threshold
    ? [1, 2, 3, 4, 5].find(level => level > (row.effective?.maturity ?? 0) && row.maturity_previews[level]?.below_threshold)
    : undefined;
  const editable = canEdit && (!review.customer || !!row.override_id);
  const changed = draft !== undefined && draft !== row.effective.maturity;
  return (
    <section className="ig1-rating" aria-label={row.ref + " risk"}>
      <div className="ig1-line">
        <strong>Safeguard maturity</strong>
        <span className="ig1-meta">{scope}{inherited && " · Inherited"} · {row.effective.maturity ? "Maturity " + row.effective.maturity + "/5" : "Unrated"}</span>
      </div>
      {Object.keys(row.maturity_previews ?? {}).length > 0 && <>
        <div className="ig1-options ig1-levels" role="group" aria-label="Preview maturity">
          <span className="mr-2">Preview maturity</span>
          {[1, 2, 3, 4, 5].map(level => (
            <button key={level} className="cv-btn cv-btn--secondary cv-btn--sm" aria-pressed={selected === level}
              disabled={review.saving} onClick={() => setDraft(level)}>{level}</button>
          ))}
          {editable && !inherited && row.effective.maturity && <button className="cv-btn cv-btn--ghost cv-btn--sm"
            disabled={review.saving} onClick={() => setDraft(null)}>{review.customer ? "Use baseline" : "Clear rating"}</button>}
        </div>
        {!changed && target && <p className="ig1-meta">
          At maturity {target}, projected risk falls to {row.maturity_previews[target].score}/9, below the review threshold.
        </p>}
        {changed && <div className="ig1-line ig1-preview">
          <span role="status">{preview ? "Projected risk " + preview.score + "/9 · " + preview.band : review.customer ? "Restore the baseline rating?" : "Clear this maturity rating?"}</span>
          <div className="ig1-options">
            <button className="cv-btn cv-btn--ghost cv-btn--sm" disabled={review.saving} onClick={() => setDraft(undefined)}>Cancel</button>
            {editable && <button className="cv-btn cv-btn--primary cv-btn--sm" disabled={review.saving}
              onClick={() => review.save(row, draft)}>Save rating · {scope}</button>}
          </div>
        </div>}
        {canEdit && !editable && <p className="ig1-meta">This customer inherits the baseline. A separate rating requires a customer status override.</p>}
      </>}
      {row.result && <details>
        <summary>How this score was calculated</summary>
        <p>Index {row.result.index} and maturity {row.effective.maturity} give an expectancy of {row.result.expectancy}.
          {" "}The highest impact across mission, operations and obligations ({row.result.impacts.join(", ")})
          {" "}is {Math.max(...row.result.impacts)}. {row.result.expectancy} × {Math.max(...row.result.impacts)} = {row.result.score}.</p>
      </details>}
    </section>
  );
}
