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
