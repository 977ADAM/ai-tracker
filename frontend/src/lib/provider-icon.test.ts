import { expect, it } from 'vitest';
import { providerIcon } from './provider-icon';
it('recognizes provider names without guessing from a hosted model', () => {
  expect(providerIcon('DeepSeek · Deepseek-Flash')).toBe('deepseek-color');
  expect(providerIcon('OpenAI · GPT')).toBe('openai');
  expect(providerIcon('Алиса AI в Поиске · Генеративный поиск')).toBe('yandex-alice-search');
  expect(providerIcon('Алиса AI в Чате · Alice AI LLM')).toBe('yandex-alice-chat');
  expect(providerIcon('Custom · deepseek-chat')).toBeNull();
});
