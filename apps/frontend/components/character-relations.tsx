import { CharacterRelation } from '@/lib/api';

interface CharacterRelationsProps {
  relations: CharacterRelation[];
  onChange: (value: CharacterRelation[]) => void;
}

export function CharacterRelations({ relations, onChange }: CharacterRelationsProps) {
  function updateAt(index: number, patch: Partial<CharacterRelation>) {
    const next = relations.map((item, i) => (i === index ? { ...item, ...patch } : item));
    onChange(next);
  }

  function addRelation() {
    onChange([
      ...relations,
      { character_a: '', character_b: '', relationship: 'older-younger' },
    ]);
  }

  function removeRelation(index: number) {
    onChange(relations.filter((_, i) => i !== index));
  }

  return (
    <div className="card stack">
      <h3>Character Relationship Engine</h3>
      {relations.map((relation, index) => (
        <div key={index} className="grid grid-2">
          <label>
            Character A
            <input
              value={relation.character_a}
              placeholder="Lan"
              onChange={(event) => updateAt(index, { character_a: event.target.value })}
            />
          </label>
          <label>
            Character B
            <input
              value={relation.character_b}
              placeholder="Minh"
              onChange={(event) => updateAt(index, { character_b: event.target.value })}
            />
          </label>
          <label>
            Relationship
            <select
              value={relation.relationship}
              onChange={(event) => updateAt(index, { relationship: event.target.value })}
            >
              <option value="mother-child">Mother - Child</option>
              <option value="older-younger">Older - Younger</option>
              <option value="teacher-student">Teacher - Student</option>
              <option value="grandparent-grandchild">Grandparent - Grandchild</option>
            </select>
          </label>
          <button className="secondary" onClick={() => removeRelation(index)}>
            Remove
          </button>
        </div>
      ))}
      <button className="secondary" onClick={addRelation}>
        Add Relationship Rule
      </button>
    </div>
  );
}
