import { markdownHtml } from './markdown';
import type { ProjectInput } from './project-types';

export type BrandContext = Pick<ProjectInput, 'brand' | 'brand_aliases' | 'competitors'>;
type Tone = 'brand' | 'competitor';

/** Visual hints only: authoritative matching and metrics remain on the server. */
export function highlightedAnswer(text: string, project: BrandContext): string {
  const template = document.createElement('template');
  template.innerHTML = markdownHtml(text);
  const names: { name: string; tone: Tone }[] = [
    ...[project.brand, ...(project.brand_aliases ?? [])].map((name) => ({
      name,
      tone: 'brand' as const,
    })),
    ...project.competitors.map(({ brand: name }) => ({ name, tone: 'competitor' as const })),
  ];
  const patterns = names
    .map(({ name, tone }) => ({ name: name.replace(/\s/gu, ''), tone }))
    .filter(({ name }) => name.length > 0)
    .sort((a, b) => b.name.length - a.name.length)
    .map(({ name, tone }) => ({
      tone,
      pattern: new RegExp(
        `(?<![\\p{L}\\p{N}_])${Array.from(name, (ch) =>
          /[её]/iu.test(ch) ? '[её]' : ch.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'),
        ).join('\\s*')}(?![\\p{L}\\p{N}_])`,
        'giu',
      ),
    }));
  if (!patterns.length) return template.innerHTML;
  const walker = document.createTreeWalker(template.content, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  while (walker.nextNode()) nodes.push(walker.currentNode as Text);
  for (const node of nodes) {
    if (node.parentElement?.closest('pre, code, textarea, style, script, svg, math')) continue;
    const value = node.data;
    const matches = patterns.flatMap(({ pattern, tone }) =>
      Array.from(value.matchAll(pattern), (match) => ({
        start: match.index,
        end: match.index + match[0].length,
        tone,
      })),
    );
    matches.sort((a, b) => a.start - b.start || b.end - a.end);
    if (!matches.length) continue;
    const fragment = document.createDocumentFragment();
    let offset = 0;
    for (const { start, end, tone } of matches) {
      if (start < offset) continue;
      fragment.append(document.createTextNode(value.slice(offset, start)));
      const mark = document.createElement('mark');
      mark.className = `answer-match-${tone}`;
      mark.textContent = value.slice(start, end);
      fragment.append(mark);
      offset = end;
    }
    fragment.append(document.createTextNode(value.slice(offset)));
    node.replaceWith(fragment);
  }
  return template.innerHTML;
}

/** Citations are external, untrusted provider data. */
export function safeCitationUrl(value: string): string | null {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null;
  } catch {
    return null;
  }
}
