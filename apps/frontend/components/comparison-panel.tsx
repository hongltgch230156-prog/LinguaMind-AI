interface ComparisonPanelProps {
  baseline: string;
  linguamind: string;
}

export function ComparisonPanel({ baseline, linguamind }: ComparisonPanelProps) {
  return (
    <div className="card stack">
      <h3>Translation Comparison</h3>
      <div className="grid grid-2">
        <div>
          <label>Baseline Translation</label>
          <textarea readOnly value={baseline} />
        </div>
        <div>
          <label>LinguaMind Translation</label>
          <textarea readOnly value={linguamind} />
        </div>
      </div>
    </div>
  );
}
