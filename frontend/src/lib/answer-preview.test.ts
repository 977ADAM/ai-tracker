// @vitest-environment jsdom
import { expect, it } from 'vitest';
import {
  answerDisplayText,
  highlightedAnswer,
  safeCitationUrl,
  yandexCitationSources,
} from './answer-preview';

const project = {
  brand: 'Додо Пицца',
  brand_aliases: ['Додо', 'Ёлка', 'A+B'],
  competitors: [{ brand: 'Pizza Hut', site_url: '' }],
};

function render(text: string) {
  const template = document.createElement('template');
  template.innerHTML = highlightedAnswer(text, project);
  return template.content;
}

it('highlights whole names, aliases and competitors without changing Markdown structure', () => {
  const content = render('**Додопицца** и Pizza Hut, Елка, A+B, СуперДодо, `Додо`.');
  expect([...content.querySelectorAll('.answer-match-brand')].map((n) => n.textContent)).toEqual([
    'Додопицца',
    'Елка',
    'A+B',
  ]);
  expect(content.querySelector('.answer-match-competitor')?.textContent).toBe('Pizza Hut');
  expect(content.querySelector('strong mark')).toBeTruthy();
  expect(content.querySelector('code mark')).toBeNull();
});

it('preserves sanitization and never highlights attributes', () => {
  const content = render('<img src=x onerror=alert(1)> <a href="javascript:alert(1)">Додо</a>');
  expect(content.querySelector('[onerror]')).toBeNull();
  expect(content.querySelector('[href]')).toBeNull();
  expect(content.querySelector('a mark')?.textContent).toBe('Додо');
});

it('only enables absolute HTTP(S) citation links', () => {
  expect(safeCitationUrl('https://example.com/a')).toBe('https://example.com/a');
  expect(safeCitationUrl('javascript:alert(1)')).toBeNull();
  expect(safeCitationUrl('//example.com')).toBeNull();
});

it('links GenSearch markers using positions in the full source list', () => {
  const cited = { url: 'https://medsi.ru/article', title: 'Статья' };
  const sources = yandexCitationSources({
    connection_id: 'catalog:yandex-gensearch',
    answer: 'Додо [2]. Код `[2]`.',
    citations: [{ ...cited, order: 1, block_index: 1, cited_text: null }],
    search_results: [{ url: 'https://example.com/', title: null }, cited],
  });
  const template = document.createElement('template');
  template.innerHTML = highlightedAnswer('Додо [2]. Код `[2]`.', project, sources);
  const link = template.content.querySelector('a');
  expect(sources.get(2)?.url).toBe(cited.url);
  expect(link?.getAttribute('href')).toBe(cited.url);
  expect(link?.getAttribute('aria-label')).toBe('Источник [2] — medsi.ru');
  expect(link?.textContent).toBe('medsi.ru');
  expect(template.content.querySelector('.answer-match-brand')?.textContent).toBe('Додо');
  expect(template.content.querySelector('code')?.textContent).toBe('[2]');
});

it('leaves markers as text when the cited URL does not match the listed position', () => {
  const cited = { url: 'https://medsi.ru/article', title: null };
  const row = {
    connection_id: 'catalog:yandex-gensearch',
    answer: 'Текст [1].',
    citations: [{ ...cited, order: 1, block_index: 1, cited_text: null }],
    search_results: [{ url: 'https://example.com/', title: null }, cited],
  };
  expect(yandexCitationSources(row).size).toBe(0);
  expect(
    yandexCitationSources({ ...row, answer: 'Текст [2].', connection_id: 'catalog:mistral' }).size,
  ).toBe(0);
});

it('displays complete GenSearch blocks without their internal separators and IDs', () => {
  const text = 'ID 0\nВступление [1].\n[SEP]\n\nID 2\n**Раздел** [7].\n[SEP]';
  const row = { connection_id: 'catalog:yandex-gensearch', answer: text };
  expect(answerDisplayText(row)).toBe('Вступление [1].\n\n---\n\n**Раздел** [7].');
  expect(answerDisplayText({ ...row, answer: 'Пояснение\nID 2\n[SEP]' })).toBe(
    'Пояснение\nID 2\n[SEP]',
  );
  expect(answerDisplayText({ ...row, connection_id: 'catalog:mistral' })).toBe(text);
});
