import { useCallback, useEffect, useState } from "react";
import { AuthError, subscribe } from "./api";

export type Loadable<T> = { data: T | null; error: string | null; authError: boolean; reload: () => void };

/** Load once, then reload whenever the backend reports an event (SSE). */
export function useData<T>(load: () => Promise<T>, deps: unknown[]): Loadable<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [authError, setAuthError] = useState(false);

  const reload = useCallback(() => {
    load()
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((e: unknown) => {
        if (e instanceof AuthError) setAuthError(true);
        else setError(e instanceof Error ? e.message : String(e));
      });
  }, deps);

  useEffect(() => {
    reload();
    return subscribe(reload);
  }, [reload]);

  return { data, error, authError, reload };
}
