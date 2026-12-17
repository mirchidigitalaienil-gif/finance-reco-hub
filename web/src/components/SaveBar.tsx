import { Input, Button } from "./ui";

/** Sticky bar shown while a versioned setting has unsaved edits. */
export function SaveBar({ nextVersion, note, onNote, onDiscard, onSave, saving }: {
  nextVersion: number;
  note: string;
  onNote: (note: string) => void;
  onDiscard: () => void;
  onSave: () => void;
  saving: boolean;
}) {
  return (
    <div className="sticky bottom-4 z-10 flex flex-wrap items-center gap-3 rounded-xl border border-amber-300 bg-white p-3 shadow-lg">
      <span className="flex items-center gap-2 text-sm font-medium text-amber-800">
        <span className="h-2 w-2 rounded-full bg-amber-500" /> Unsaved changes
      </span>
      <Input placeholder="Why are you changing this? (kept in the history)" value={note} onChange={(e) => onNote(e.target.value)} className="min-w-0 flex-1 basis-64" />
      <Button variant="ghost" onClick={onDiscard} disabled={saving}>
        Discard
      </Button>
      <Button onClick={onSave} loading={saving}>
        Save as version {nextVersion}
      </Button>
    </div>
  );
}
