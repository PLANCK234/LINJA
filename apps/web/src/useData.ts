import { useCallback, useEffect, useState } from "react";
import { AuthError, subscribe } from "./api";

export type Loadable<T> = { data: T | null; error: string | null; authError: boolean; reload: () => void };

// The last result of every request, for this page's lifetime (DESIGN §7 丝滑): a page seen
// before shows at once with what it showed last, and refreshes in the background.
const cache = new Map<string, unknown>();

/** Same request, same key: the loader's source plus its dependencies. Two components
 * asking the same thing share an entry, which is exactly right. */
function keyOf(load: () => unknown, deps: unknown[]): string {
  try {
    return `${String(load)}|${JSON.stringify(deps)}`;
  } catch {
    return ""; // deps that cannot be serialised: no cache
  }
}

/** Load once, then reload whenever the backend reports an event (SSE). */
export function useData<T>(load: () => Promise<T>, deps: unknown[]): Loadable<T> {
  const key = keyOf(load, deps);
  const [data, setData] = useState<T | null>(() => (key ? ((cache.get(key) as T | undefined) ?? null) : null));
  const [error, setError] = useState<string | null>(null);
  const [authError, setAuthError] = useState(false);

  const reload = useCallback(() => {
    load()
      .then((d) => {
        if (key) cache.set(key, d);
        setData(d);
        setError(null);
      })
      .catch((e: unknown) => {
        if (e instanceof AuthError) setAuthError(true);
        else setError(e instanceof Error ? e.message : String(e));
      });
  }, deps);

  // Another key (e.g. another assignment) starts from what was last seen for it, not from
  // the previous one's data.
  useEffect(() => {
    if (key) setData((cache.get(key) as T | undefined) ?? null);
  }, [key]);

  useEffect(() => {
    reload();
    return subscribe(reload);
  }, [reload]);

  return { data, error, authError, reload };
}
