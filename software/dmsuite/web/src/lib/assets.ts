// Images from /api/campaigns/{id}/assets/{hash}. They need the login token, so they're fetched and shown
// from object URLs. A hash names fixed content, so each is fetched once per page load.
import { token } from "./api";

const cache = new Map<string, Promise<string>>();

export function assetUrl(campaign: number, hash: string): Promise<string> {
  const key = `${campaign}/${hash}`;
  let p = cache.get(key);
  if (!p) {
    p = fetch(`/api/campaigns/${campaign}/assets/${hash}`, { headers: { Authorization: `Bearer ${token() ?? ""}` } })
      .then(async (res) => {
        if (!res.ok) throw new Error(`image ${res.status}`);
        return URL.createObjectURL(await res.blob());
      });
    p.catch(() => cache.delete(key));
    cache.set(key, p);
  }
  return p;
}

// A GM's map thumbnail (T5.2), as an object URL the caller revokes when it's replaced. MapLibrary asks
// once per file and render, so there's no cache here (review M1, M2).
export async function thumbUrl(campaign: number, path: string): Promise<string> {
  const res = await fetch(`/api/campaigns/${campaign}/map-library/thumb?path=${encodeURIComponent(path)}`,
                          { headers: { Authorization: `Bearer ${token() ?? ""}` } });
  if (!res.ok) throw new Error(`thumbnail ${res.status}`);
  return URL.createObjectURL(await res.blob());
}
