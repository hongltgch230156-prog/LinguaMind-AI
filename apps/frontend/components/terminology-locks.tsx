import { TerminologyLock } from '@/lib/api';

interface TerminologyLocksProps {
  locks: TerminologyLock[];
  onChange: (value: TerminologyLock[]) => void;
}

export function TerminologyLocks({ locks, onChange }: TerminologyLocksProps) {
  function updateAt(index: number, patch: Partial<TerminologyLock>) {
    const next = locks.map((item, i) => (i === index ? { ...item, ...patch } : item));
    onChange(next);
  }

  function addLock() {
    onChange([...locks, { term: '', translation: '', locked: true }]);
  }

  function removeLock(index: number) {
    onChange(locks.filter((_, i) => i !== index));
  }

  return (
    <div className="card stack">
      <h3>Terminology Consistency</h3>
      {locks.map((lock, index) => (
        <div key={index} className="grid grid-2">
          <label>
            Term
            <input
              value={lock.term}
              placeholder="Embedding"
              onChange={(event) => updateAt(index, { term: event.target.value })}
            />
          </label>
          <label>
            Locked Translation
            <input
              value={lock.translation}
              placeholder="Biểu diễn nhúng"
              onChange={(event) => updateAt(index, { translation: event.target.value })}
            />
          </label>
          <button className="secondary" onClick={() => removeLock(index)}>
            Remove
          </button>
        </div>
      ))}
      <button className="secondary" onClick={addLock}>
        Add Term Lock
      </button>
    </div>
  );
}
