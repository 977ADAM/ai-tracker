import { markdownHtml } from './markdown';
import type { ModelRow, ProjectInput } from './project-types';

export type BrandContext = Pick<ProjectInput, 'brand' | 'brand_aliases' | 'competitors'>;
type Tone = 'brand' | 'competitor';
type CitationSource = { url: string; domain: string };
const citationMarker = /\[(\d+)\]/g;
const yandexSearchConnection = 'catalog:yandex-gensearch';

export function answerDisplayText(row: Pick<ModelRow, 'connection_id' | 'answer'>): string {
  const text = row.answer ?? '';
  if (row.connection_id !== yandexSearchConnection) return text;
  const blocks = text.trim().split(/^\[SEP\][ \t]*\r?$/m);
  if (blocks.length < 2 || blocks.pop() !== '') return text;

  const blockHeader = /^ID \d+\r?\n/;
  const sections = blocks.map((block) => block.trim());
  if (sections.some((section) => !blockHeader.test(section))) return text;
  return sections.map((section) => section.replace(blockHeader, '')).join('\n\n---\n\n');
}

export function yandexCitationSources(
  row: Pick<ModelRow, 'connection_id' | 'answer' | 'citations' | 'search_results'>,
): Map<number, CitationSource> {
  const sources = new Map<number, CitationSource>();
  if (row.connection_id !== yandexSearchConnection || !row.answer || !row.search_results)
    return sources;

  const citedUrls = new Set(row.citations.map((citation) => citation.url));
  const numbers = new Set(
    Array.from(row.answer.matchAll(citationMarker), (match) => Number(match[1])),
  );
  if (numbers.size !== citedUrls.size) return sources;

  for (const number of numbers) {
    const result = row.search_results[number - 1];
    if (!result || !citedUrls.delete(result.url)) return new Map();
    const url = safeCitationUrl(result.url);
    if (!url) return new Map();
    sources.set(number, { url, domain: new URL(url).hostname.replace(/^www\./, '') });
  }
  return sources;
}

function linkCitations(root: DocumentFragment, sources: ReadonlyMap<number, CitationSource>) {
  if (!sources.size) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  while (walker.nextNode()) nodes.push(walker.currentNode as Text);
  for (const node of nodes) {
    if (node.parentElement?.closest('a, pre, code, textarea, style, script, svg, math')) continue;
    const fragment = document.createDocumentFragment();
    let offset = 0;
    for (const match of node.data.matchAll(citationMarker)) {
      const source = sources.get(Number(match[1]));
      if (!source) continue;
      fragment.append(node.data.slice(offset, match.index));
      const link = document.createElement('a');
      link.className = 'answer-citation';
      link.href = source.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.title = `Источник ${match[0]}`;
      link.setAttribute('aria-label', `Источник ${match[0]} — ${source.domain}`);
      link.textContent = source.domain;
      fragment.append(link);
      offset = match.index + match[0].length;
    }
    if (offset > 0) {
      fragment.append(node.data.slice(offset));
      node.replaceWith(fragment);
    }
  }
}

/** Visual hints only: authoritative matching and metrics remain on the server. */
export function highlightedAnswer(
  text: string,
  project: BrandContext,
  sources: ReadonlyMap<number, CitationSource> = new Map(),
): string {
  const template = document.createElement('template');
  template.innerHTML = markdownHtml(text);
  linkCitations(template.content, sources);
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
    if (
      node.parentElement?.closest('.answer-citation, pre, code, textarea, style, script, svg, math')
    )
      continue;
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
