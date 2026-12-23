import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ActivityBar, { type ActivityBarProps } from './ActivityBar';

function renderBar(overrides: Partial<ActivityBarProps> = {}) {
  const props: ActivityBarProps = {
    active: 'scripts',
    expanded: true,
    onSelect: vi.fn(),
    activeTool: null,
    onSelectTool: vi.fn(),
    ...overrides,
  };
  render(<ActivityBar {...props} />);
  return props;
}

describe('ActivityBar lower group', () => {
  it('has only the two tool buttons; Problems, Terminal and Tests live in the panel', () => {
    renderBar();
    const labels = screen.getAllByRole('button').map((b) => b.getAttribute('aria-label'));
    expect(labels).toEqual([
      'Scripting', 'Search', 'Web Dev', 'Named Queries', 'Tags', 'Script Console', 'Query',
    ]);
  });

  it('opens a tool tab for Script Console and Query', () => {
    const props = renderBar();
    fireEvent.click(screen.getByRole('button', { name: 'Script Console' }));
    fireEvent.click(screen.getByRole('button', { name: 'Query' }));
    expect(props.onSelectTool).toHaveBeenNthCalledWith(1, 'console');
    expect(props.onSelectTool).toHaveBeenNthCalledWith(2, 'query');
  });

  it('gives Query a different icon from Named Queries', () => {
    renderBar();
    const glyph = (name: string) => screen.getByRole('button', { name }).innerHTML;
    expect(glyph('Query')).not.toBe(glyph('Named Queries'));
  });

  it('shows a tool as pressed only while its tab is the active one', () => {
    renderBar({ activeTool: 'query' });
    expect(screen.getByRole('button', { name: 'Query' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: 'Script Console' })).toHaveAttribute('aria-pressed', 'false');
  });
});
