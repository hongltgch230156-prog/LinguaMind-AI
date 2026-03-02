import { DomainMode } from '@/lib/api';

interface DomainControlsProps {
  mode: DomainMode;
  onModeChange: (value: DomainMode) => void;
}

export function DomainControls({ mode, onModeChange }: DomainControlsProps) {
  return (
    <div className="card stack">
      <h3>Advanced Controls</h3>
      <label>
        Translation Mode
        <select value={mode} onChange={(event) => onModeChange(event.target.value as DomainMode)}>
          <option value="auto">Auto Detect</option>
          <option value="academic">Academic</option>
          <option value="fiction">Fiction</option>
          <option value="technical">Technical</option>
          <option value="journalism">Journalism</option>
          <option value="general">General</option>
        </select>
      </label>
      <p className="small">Auto mode uses Domain Detection Engine. Manual mode overrides pipeline strategy.</p>
    </div>
  );
}
