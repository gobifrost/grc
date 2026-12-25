import { useState } from "react";
import { useWorkflowMutation } from "bifrost";
import { FileUp, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { IG1_SETUP, type ProfileSummary } from "../../lib/ig1";
import type { Framework } from "../../lib/types";
import BifrostDialogFrame from "../shared/BifrostDialogFrame";
import "../assessment-filler/ig1.css";

interface Props {
  framework: Framework;
  onChange: () => void;
}

export default function Ig1Setup({ framework, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const [candidate, setCandidate] = useState<{ raw: string | null; profile: ProfileSummary }>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { mutate } = useWorkflowMutation<{ profile: ProfileSummary }>(IG1_SETUP);

  function close() {
    setOpen(false);
    setError("");
    setCandidate(undefined);
  }

  async function inspect(file: File | null) {
    setBusy(true);
    setCandidate(undefined);
    setError("");
    try {
      const raw = file ? await file.text() : null;
      if (file && !raw?.trim()) throw new Error("The selected profile is empty.");
      const { profile } = await mutate({ framework_id: framework.id, profile_json: raw });
      setCandidate({ raw, profile });
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!candidate) return;
    setBusy(true);
    try {
      await mutate({ framework_id: framework.id, profile_json: candidate.raw, apply: true, confirm_apply: true });
      toast.success(candidate.raw ? "Framework scoring enabled" : "Framework scoring removed");
      close();
      onChange();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  return <>
    <button type="button" className="cv-btn cv-btn--secondary cv-btn--sm" onClick={() => setOpen(true)}>
      <ShieldCheck size={15} /> {framework.ig1_profile ? "IG1 scoring enabled" : "Set up IG1 scoring"}
    </button>
    {open && <BifrostDialogFrame onDismiss={close} dismissDisabled={busy} labelledBy="ig1-setup">
      <div className="cv-dialog__header">
        <h2 id="ig1-setup" className="cv-dialog__title">CIS RAM v2.2 IG1</h2>
      </div>
      <div className="cv-dialog__body ig1-setup">
        <p>Use one scoring profile for every assessment linked to <strong>{framework.name}</strong>. Existing maturity ratings carry over.</p>
        <label className="ig1-file">
          <FileUp size={20} />
          {busy ? "Checking profile…" : "Choose a scoring profile (.json)"}
          <input className="sr-only" type="file" accept=".json,application/json" disabled={busy}
            onChange={event => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) void inspect(file);
            }} />
        </label>
        <details>
          <summary className="cursor-pointer">What goes in the file?</summary>
          <p className="mt-2">Use your authorized method data. Include version “CIS RAM v2.2 IG1”, snapshot (YYYY-MM-DD), threshold, indices by asset class and expectancy by index for levels 1–5. Each entry in safeguards needs a matching control ref, asset and impacts in mission, operations, obligations order.</p>
        </details>
        {error && <p role="alert" style={{ color: "var(--cv-danger)" }}>{error}</p>}
        {candidate && <div className="ig1-preview" role="status">
          {candidate.raw ? <>
            <strong>{candidate.profile.safeguard_count} of 56 safeguards · {candidate.profile.snapshot}</strong>
            <p>Review scores of {candidate.profile.threshold} or higher. Applying this file recalculates risk across linked assessments.</p>
          </> : "Remove scoring for this framework? Assessments with a local profile will use it again."}
        </div>}
        {framework.ig1_profile && !candidate && <button className="cv-btn cv-btn--ghost cv-btn--sm"
          disabled={busy} onClick={() => inspect(null)}>Remove framework profile</button>}
      </div>
      <div className="cv-dialog__footer">
        <button className="cv-btn cv-btn--secondary" disabled={busy} onClick={close}>Cancel</button>
        <button className="cv-btn cv-btn--primary" disabled={busy || !candidate} onClick={apply}>
          {candidate?.raw === null ? "Remove profile" : "Apply profile"}
        </button>
      </div>
    </BifrostDialogFrame>}
  </>;
}
