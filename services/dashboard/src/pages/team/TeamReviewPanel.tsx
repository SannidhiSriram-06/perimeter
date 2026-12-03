import { useEffect, useMemo, useState } from 'react';
import { ApiError } from '../../api/client';
import { currentDraft, type Confidence, type Incident } from '../../api/incidents';
import { saveTeamDraft } from '../../api/team';
import { isFinal } from '../../components/reportState';
import { diff, LIMITS, saveErrorMessage, toForm, validate, type FormState } from '../admin/draftForm';

const CONFIDENCE: Confidence[] = ['low', 'medium', 'high'];

interface TeamReviewPanelProps {
  readonly incident: Incident;
  readonly onSaved: (incident: Incident) => void;
}

interface TextFieldProps {
  readonly label: string;
  readonly value: string;
  readonly onChange: (value: string) => void;
  readonly error?: string;
  readonly hint?: string;
  readonly rows?: number;
}

function TextField({ label, value, onChange, error, hint, rows = 3 }: TextFieldProps) {
  return (
    <div>
      <label>
        {label}
        <textarea rows={rows} value={value} onChange={(e) => onChange(e.target.value)} />
      </label>
      {hint && <small>{hint}</small>}
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  );
}

export default function TeamReviewPanel({ incident, onSaved }: TeamReviewPanelProps) {
  const base = useMemo(() => toForm(currentDraft(incident)), [incident]);
  const [form, setForm] = useState<FormState>(base);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setForm(base);
    setError(null);
  }, [base]);

  const set = <K extends keyof FormState>(key: K) => (value: FormState[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const readOnly = isFinal(incident);
  const errors = validate(form);
  const patch = diff(form, base);
  const changed = Object.keys(patch).length > 0;
  const invalid = Object.keys(errors).length > 0;

  async function handleSave() {
    if (!changed || invalid) return;
    setSaving(true);
    setError(null);
    try {
      const res = await saveTeamDraft(incident.id, patch);
      onSaved(res.incident);
    } catch (err) {
      setError(saveErrorMessage(err instanceof ApiError ? err.status : undefined));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section aria-label="Team incident review" className="stack tight">
      <h3 className="eyebrow">Review and edit draft</h3>
      {incident.reviewed_at ? (
        <p className="muted">
          Last edited by {incident.reviewed_by ?? 'unknown'} at {new Date(incident.reviewed_at).toLocaleString()}
          {incident.finalized_at && ` · finalized ${new Date(incident.finalized_at).toLocaleString()}`}
        </p>
      ) : (
        <p className="muted">Not edited yet.</p>
      )}

      {readOnly ? (
        <output className="dashed line">This incident is final and read-only.</output>
      ) : (
        <div className="stack tight">
          <TextField
            label="Summary"
            value={form.summary}
            onChange={set('summary')}
            error={errors.summary}
            hint={`${form.summary.length}/${LIMITS.hypothesisSummary}`}
          />
          <TextField
            label="Root cause service"
            value={form.rootCause}
            onChange={set('rootCause')}
            rows={1}
          />
          <TextField
            label="Cascade path (one service per line)"
            value={form.cascadePath}
            onChange={set('cascadePath')}
            error={errors.cascadePath}
          />
          <label>
            Confidence
            <select
              value={form.confidence}
              onChange={(e) => set('confidence')(e.target.value as Confidence)}
            >
              {CONFIDENCE.map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
          </label>
          <TextField
            label="Postmortem summary"
            value={form.pmSummary}
            onChange={set('pmSummary')}
            error={errors.pmSummary}
            hint={`${form.pmSummary.length}/${LIMITS.pmSummary}`}
          />
          <TextField
            label="Impact"
            value={form.impact}
            onChange={set('impact')}
            error={errors.impact}
            hint={`${form.impact.length}/${LIMITS.impact}`}
          />
          <TextField
            label="Contributing factors (one per line)"
            value={form.factors}
            onChange={set('factors')}
            error={errors.factors}
          />
          <TextField
            label="Next steps (one per line)"
            value={form.nextSteps}
            onChange={set('nextSteps')}
            error={errors.nextSteps}
          />
          {error && <p className="error" role="alert">{error}</p>}
          <div className="finalize">
            <p>
              <button
                type="button"
                onClick={handleSave}
                disabled={saving || invalid || !changed}
              >
                Save changes
              </button>
            </p>
          </div>
        </div>
      )}
    </section>
  );
}
