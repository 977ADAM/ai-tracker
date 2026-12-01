// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { createRawSnippet } from 'svelte';
import { afterEach, expect, it, vi } from 'vitest';
import Badge from './Badge.svelte';
import Button from './Button.svelte';
import Card from './Card.svelte';
import ControlsFixture from './ControlsTestFixture.svelte';
import TextInput from './TextInput.svelte';

const content = createRawSnippet(() => ({ render: () => '<span>Действие</span>' }));
afterEach(cleanup);

it('forwards native button attributes and suppresses activation while loading', async () => {
  const onclick = vi.fn();
  const { rerender } = render(Button, {
    children: content,
    onclick,
    variant: 'primary',
    loading: true,
    'aria-label': 'Экспорт',
  });
  const button = screen.getByRole('button', { name: 'Экспорт' }) as HTMLButtonElement;
  expect(button.type).toBe('button');
  expect(button.disabled).toBe(true);
  expect(button.getAttribute('aria-busy')).toBe('true');
  expect(button.dataset.variant).toBe('primary');
  button.click();
  expect(onclick).not.toHaveBeenCalled();
  await rerender({ loading: false });
  expect(button.disabled).toBe(false);
  expect(button.hasAttribute('aria-busy')).toBe(false);
  await fireEvent.click(button);
  expect(onclick).toHaveBeenCalledTimes(1);
  await rerender({ disabled: true });
  expect(button.disabled).toBe(true);
});

it('supports explicit form submission, native labels, and two-way bindings', async () => {
  const onSubmit = vi.fn();
  const onInput = vi.fn();
  render(ControlsFixture, { onSubmit, onInput });
  const input = screen.getByRole('searchbox', { name: 'Поиск' }) as HTMLInputElement;
  const checkbox = screen.getByRole('checkbox', { name: 'Только слабые' }) as HTMLInputElement;
  expect(input.value).toBe('initial');
  await fireEvent.input(input, { target: { value: 'new' } });
  expect(onInput).toHaveBeenCalledTimes(1);
  expect(screen.getByText('new / no')).toBeTruthy();
  await fireEvent.click(checkbox);
  expect(checkbox.checked).toBe(true);
  expect(screen.getByText('new / yes')).toBeTruthy();
  await fireEvent.click(screen.getByRole('button', { name: 'Сбросить' }));
  expect(input.value).toBe('reset');
  expect(onSubmit).not.toHaveBeenCalled();
  await fireEvent.click(screen.getByRole('button', { name: 'Применить' }));
  expect(onSubmit).toHaveBeenCalledTimes(1);
});

it('forwards native input validation and disabled attributes', () => {
  render(TextInput, {
    'aria-label': 'Название',
    'aria-invalid': true,
    required: true,
    disabled: true,
  });
  const input = screen.getByRole('textbox', { name: 'Название' }) as HTMLInputElement;
  expect(input.disabled).toBe(true);
  expect(input.required).toBe(true);
  expect(input.getAttribute('aria-invalid')).toBe('true');
});

it('renders badge text and card content without inventing interactive roles', () => {
  const badge = render(Badge, { children: content, tone: 'warning' });
  expect(badge.container.querySelector('[data-tone="warning"]')?.textContent).toBe('Действие');
  badge.unmount();
  const card = render(Card, { children: content, padding: 'sm', 'data-testid': 'card' });
  expect(card.getByTestId('card').dataset.padding).toBe('sm');
  expect(card.getByText('Действие')).toBeTruthy();
});
