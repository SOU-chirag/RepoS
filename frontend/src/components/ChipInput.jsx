/** Add a typed value to a list of chips (case-insensitive de-duplication, max length). */
export function addChip(values, raw, max, onLimit) {
  const v = raw.trim().replace(/,+$/, "").trim();
  if (!v) return values;
  if (values.length >= max) { onLimit && onLimit(`You can add at most ${max} items`); return values; }
  if (values.some((x) => x.toLowerCase() === v.toLowerCase())) return values;
  return [...values, v];
}

/** Controlled chip input: Enter / comma / blur adds a chip, Backspace on empty input removes the last one. */
export default function ChipInput({ boxId, inputId, listId, placeholder, values, draft, max, onValues, onDraft, onLimit, options }) {
  const commit = () => { onValues(addChip(values, draft, max, onLimit)); onDraft(""); };
  return (
    <>
      <div className="chips" id={boxId} onClick={(e) => e.currentTarget.querySelector("input").focus()}>
        {values.map((value, index) => (
          <span className="chip" key={value}>
            {value}
            <button type="button" aria-label={"Remove " + value} onClick={() => onValues(values.filter((_, i) => i !== index))}>×</button>
          </span>
        ))}
        <input
          id={inputId} type="text" list={listId} placeholder={placeholder} autoComplete="off" value={draft}
          onChange={(e) => onDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === ",") { e.preventDefault(); commit(); }
            else if (e.key === "Backspace" && !draft && values.length) onValues(values.slice(0, -1));
          }}
          onBlur={() => draft && commit()}
        />
      </div>
      <datalist id={listId}>{options.map((o) => <option key={o} value={o} />)}</datalist>
    </>
  );
}
