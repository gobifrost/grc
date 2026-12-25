import { useState } from "react";
import { toast } from "sonner";
import { TABLE_ASSESSMENTS, TABLE_ASSESSMENT_CONTROLS } from "../../lib/grc-tables";
import { useGovernedTables } from "../../lib/governed-tables";
import { assessmentScores, method, parseProfile } from "../../lib/ig1";
import type { Assessment, AssessmentControl, Control } from "../../lib/types";

interface Props {
  assessment: Assessment;
  controls: Control[];
  rows: AssessmentControl[];
  canEdit: boolean;
  onProfile: (profile: string | null) => void;
}

export default function Ig1Scores({ assessment, controls, rows, canEdit, onProfile }: Props) {
  const tables = useGovernedTables();
  const [busy, setBusy] = useState(false);
  const [attentionOnly, setAttentionOnly] = useState(true);
  const [input, setInput] = useState(assessment.ig1_profile ?? "");
  let profile;
  let error;
  try {
    if (assessment.ig1_profile) profile = parseProfile(assessment.ig1_profile);
  } catch (e) {
    error = String(e);
  }
  const scores = profile ? assessmentScores(profile, controls, rows) : [];
  const unscored = scores.filter(s => !s.result).length;
  const flagged = scores.filter(s => s.result && !s.result.belowThreshold).length;

  async function saveProfile(remove: boolean) {
    setBusy(true);
    try {
      let raw = null;
      if (!remove) {
        const parsed = parseProfile(input);
        const matches = assessmentScores(parsed, controls, rows);
        const missing = matches.filter(s => !s.row);
        if (missing.length) throw new Error("Missing or ambiguous assessment controls: " + missing.map(s => s.ref).join(", "));
        raw = JSON.stringify(parsed);
      }
      const saved = await tables.update(TABLE_ASSESSMENTS, assessment.id, { ig1_profile: raw });
      if (!saved) throw new Error("Could not save the scoring profile.");
      onProfile(raw);
      setInput(raw ?? "");
    } catch (e) {
      toast.error(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function rate(id: string, value: string) {
    setBusy(true);
    try {
      const saved = await tables.update(TABLE_ASSESSMENT_CONTROLS, id, {
        ig1_maturity: value ? Number(value) : null,
      });
      if (!saved) throw new Error("Could not save maturity.");
    } catch (e) {
      toast.error(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="cv-card grid gap-3">
      <h3>{method} · Assessment defaults</h3>
      <p>Customer overrides are excluded. Scores indicate whether review is needed. Only a person can accept risk.</p>
      {!profile && <p role="status">Unscored · {error ?? "Method data not loaded"}</p>}
      {canEdit && (
        <details open={!profile}>
          <summary className="cursor-pointer">Configure scoring</summary>
          <p className="my-2">Load or paste an operator-supplied JSON profile. Use exact framework control references.
            Replacing or removing a profile retains maturity ratings.</p>
          <pre className="overflow-x-auto text-xs mb-2">{`version = "${method}"
snapshot = YYYY-MM-DD
threshold = first score requiring review (2–9)
indices = { asset class: numeric index }
expectancy = { index: [scores for maturity 1 through 5] }
safeguards = [{ ref, asset, impacts: [mission, operations, obligations] }]`}</pre>
          <input type="file" accept=".json,application/json" aria-label="Load IG1 profile JSON"
            className="block my-2" disabled={busy} onChange={async event => {
              const file = event.target.files?.[0];
              if (!file) return;
              setBusy(true);
              try {
                setInput(await file.text());
              } catch {
                toast.error("Could not read the profile file.");
              } finally {
                setBusy(false);
              }
            }} />
          <textarea aria-label="IG1 profile JSON" className="w-full border rounded p-2 font-mono text-sm"
            rows={6} value={input} disabled={busy} onChange={e => setInput(e.target.value)} />
          <button className="cv-btn cv-btn--primary cv-btn--sm" disabled={busy || !input.trim()}
            onClick={() => saveProfile(false)}>Validate and apply</button>
          {assessment.ig1_profile && <button className="cv-btn cv-btn--ghost cv-btn--sm"
            disabled={busy} onClick={() => saveProfile(true)}>Remove profile</button>}
        </details>
      )}
      {profile && <>
        <p>Snapshot {profile.snapshot} · {scores.length} of 56 safeguards configured · {flagged} at or above {profile.threshold} · {unscored} unscored</p>
        <label><input type="checkbox" checked={attentionOnly}
          onChange={e => setAttentionOnly(e.target.checked)} /> Show only unscored and flagged safeguards</label>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead><tr><th>Safeguard</th><th>Assessment</th><th>Maturity</th><th>Risk</th></tr></thead>
            <tbody>
              {scores.filter(s => !attentionOnly || !s.result?.belowThreshold).map(({ ref, row, control, result, reason }) => (
                <tr key={ref} className="border-t">
                  <td className="py-3 pr-3">{ref} {control?.title}</td>
                  <td className="pr-3">{row?.status?.replace(/_/g, " ") ?? "—"}</td>
                  <td className="pr-3">
                    {row && row.status !== "not_applicable" && (
                      <select aria-label={ref + " maturity"} disabled={!canEdit || busy}
                        value={result ? row.ig1_maturity! : ""} onChange={e => rate(row.id, e.target.value)}>
                        <option value="">Unrated</option>
                        {[1, 2, 3, 4, 5].map(n => <option key={n}>{n}</option>)}
                      </select>
                    )}
                  </td>
                  <td>{result ? (
                    <details>
                      <summary className="cursor-pointer">{result.score} · {result.band}</summary>
                      Index {result.index} gives expectancy {result.expectancy}. {result.expectancy} × max({result.impacts.join(", ")}) = {result.score}
                    </details>
                  ) : <>Unscored · {reason}</>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {attentionOnly && !flagged && !unscored && <p>All configured scores are below threshold.</p>}
        </div>
      </>}
    </section>
  );
}
