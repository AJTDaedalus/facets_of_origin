// Markdown for codex entries. Raw HTML is off (markdown-it escapes it), linkify is off, and markdown-it's
// own link check refuses javascript:, vbscript:, file: and data: URLs. [[links]] become in-app links only
// when the server says the target is visible to this viewer; otherwise just their label shows.
import MarkdownIt from "markdown-it";

const md = new MarkdownIt({ html: false, linkify: false, typographer: true });

export type CodexLink = { target: string; label: string; resolved: string | null };

export function renderCodex(text: string, links: CodexLink[]): string {
  const byTarget = new Map(links.map((l) => [l.target.toLowerCase(), l]));
  const withLinks = text.replace(/\[\[([^\]|#\n]+)(?:#([^\]|\n]+))?(?:\|([^\]\n]+))?\]\]/g, (_m, target, _anchor, label) => {
    const l = byTarget.get(String(target).trim().toLowerCase());
    const shown = String(label ?? target).trim().replace(/[[\]]/g, "");
    return l?.resolved ? `[${shown}](#codex:${encodeURIComponent(l.resolved)})` : shown;
  });
  return md.render(withLinks);
}
