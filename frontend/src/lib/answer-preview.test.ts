// @vitest-environment jsdom
import { expect, it } from 'vitest';
import { highlightedAnswer, safeCitationUrl } from './answer-preview';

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
