import { useEffect, useState } from "react";
import { get } from "./api";

export interface Loaded<T> {
  data?: T;
  error?: Error;
}

/**
 * Loads `path`, and loads it again when `revision` changes. The previous data
 * stays up while new data is on its way.
 */
export function useLoaded<T>(path: string, revision = 0): Loaded<T> {
  const [loaded, setLoaded] = useState<Loaded<T>>({});

  useEffect(() => {
    const controller = new AbortController();
    get<T>(path, controller.signal).then(
      (data) => setLoaded({ data }),
      (error: Error) => !controller.signal.aborted && setLoaded({ error }),
    );
    return () => controller.abort();
  }, [path, revision]);

  return loaded;
}
