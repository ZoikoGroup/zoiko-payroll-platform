import { useEffect, useRef, useState } from "react";

export const SEARCH_DEBOUNCE_MS = 300;

const tidy = (text) => String(text ?? "").replace(/\s+/g, " ").trim();

// State for a search box: [what is typed, setter, what to search for]. The
// third value follows the first once typing pauses, so lists are filtered and
// the server is asked once per pause, not once per key. `onSearch` runs at the
// same moment (e.g. back to page 1).
export function useSearchInput(initial = "", onSearch) {
  const [input, setInput] = useState(initial);
  const [search, setSearch] = useState(() => tidy(initial));
  const onSearchRef = useRef(onSearch);
  useEffect(() => { onSearchRef.current = onSearch; });
  useEffect(() => {
    const next = tidy(input);
    if (next === search) return undefined;
    const id = setTimeout(() => {
      setSearch(next);
      onSearchRef.current?.();
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(id);
  }, [input, search]);
  return [input, setInput, search];
}
