interface CacheEntry<T> {
  data: T;
  ts: number;
}

const MAX_ENTRIES = 120;
const store = new Map<string, CacheEntry<unknown>>();

export function getCached<T>(key: string, maxAgeMs = 30_000): T | null {
  const entry = store.get(key);
  if (!entry) return null;
  if (Date.now() - entry.ts > maxAgeMs) {
    store.delete(key);
    return null;
  }
  return entry.data as T;
}

export function setCached<T>(key: string, data: T): void {
  if (store.size >= MAX_ENTRIES && !store.has(key)) {
    const oldest = store.keys().next().value;
    if (oldest !== undefined) store.delete(oldest);
  }
  store.set(key, { data, ts: Date.now() });
}

export function invalidatePrefix(prefix: string): void {
  for (const key of store.keys()) {
    if (key.startsWith(prefix)) {
      store.delete(key);
    }
  }
}

export function clearSwrCache(): void {
  store.clear();
}
