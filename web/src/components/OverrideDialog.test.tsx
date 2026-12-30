import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import OverrideDialog from './OverrideDialog';

const item = (name: string, owner = 'Base') => ({ path: `p/${name}`, name, owner });

it('names the one resource, this project and the parent, and does nothing on Cancel or Escape', () => {
  const onOverride = vi.fn();
  const onCancel = vi.fn();
  render(<OverrideDialog project="Site" items={[item('util.helpers')]} onOverride={onOverride} onCancel={onCancel} />);

  expect(screen.getByRole('alertdialog', { name: 'Override util.helpers in Site?' })).toHaveTextContent('inherited from Base');
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Escape' });
  expect(onCancel).toHaveBeenCalledTimes(2);
  expect(onOverride).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Override in Site' }));
  expect(onOverride).toHaveBeenCalledOnce();
});

it('lists every one of several, and each parent once', () => {
  render(<OverrideDialog project="Site" items={[item('A/One'), item('A/Two'), item('A/Three', 'Core')]}
                         onOverride={() => {}} onCancel={() => {}} />);

  expect(screen.getByRole('alertdialog', { name: 'Override 3 inherited resources in Site?' })).toBeInTheDocument();
  expect(screen.getAllByRole('listitem').map((each) => each.textContent)).toEqual(['A/One', 'A/Two', 'A/Three']);
  expect(screen.getAllByText('Base, Core')).toHaveLength(1);
});
