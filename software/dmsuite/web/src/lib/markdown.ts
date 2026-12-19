// Markdown for codex entries. Raw HTML is off (markdown-it escapes it), linkify is off, and markdown-it's
// own link check refuses javascript:, vbscript:, file: and data: URLs. [[links]] become in-app links only
// when the server says the target is visible to this viewer; otherwise just their label shows.
import MarkdownIt from "markdown-it";

const md = new MarkdownIt({ html: false, linkify: false, typographer: true });

export type CodexLink = { target: string; label: string; resolved: string | null; title?: string };

// a target with no title the viewer may see is shown as words, not a slug: "crossroads_inn" -> "crossroads inn"
export const unslug = (t: string) => t.replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();

export function renderCodex(text: string, links: CodexLink[]): string {
  const byTarget = new Map(links.map((l) => [l.target.toLowerCase(), l]));
  const withLinks = text.replace(/\[\[([^\]|#\n]+)(?:#([^\]|\n]+))?(?:\|([^\]\n]+))?\]\]/g, (_m, target, _anchor, label) => {
    const l = byTarget.get(String(target).trim().toLowerCase());
    // a label the author wrote wins; then the entry's title, when the server gave one (T6.15)
    const shown = String(label ?? l?.title ?? unslug(String(target))).trim().replace(/[[\]]/g, "");
    return l?.resolved ? `[${shown}](#codex:${encodeURIComponent(l.resolved)})` : shown;
  });
  return md.render(withLinks);
}
