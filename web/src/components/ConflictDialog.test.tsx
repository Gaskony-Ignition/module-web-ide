import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ConflictDialog, { type ConflictDialogProps } from './ConflictDialog';

Element.prototype.scrollIntoView = () => {};    // jsdom has none

const show =(overrides: Partial<ConflictDialogProps>) => render(
  <ConflictDialog label="m" textConflict={false} mine={'a\n'} theirs={'b\n'}
                  onReloadTheirs={vi.fn()} onKeepMine={vi.fn()} onCancel={vi.fn()} {...overrides} />
);

describe('ConflictDialog says what is in question', () => {
  it('shows the text side by side only when both sides changed it', () => {
    show({ settings: [{ name: 'hintScope', mine: '"G"', theirs: '"Z"' }], taken: ['text'] });

    // The two texts differ, and that is not the question: theirs is simply taken.
    expect(screen.queryByLabelText('Differences')).toBeNull();
    expect(screen.getByText(/you both changed one setting/)).toBeInTheDocument();
    expect(screen.getByRole('listitem')).toHaveTextContent('hintScope: yours "G", on the gateway "Z"');
  });

  it('names apart what will be taken and what will be kept', () => {
    show({ textConflict: true, taken: ['enabled'], kept: ['hintScope'] });

    expect(screen.getByLabelText('Differences')).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('will be taken: enabled.');
    expect(screen.getByRole('note')).toHaveTextContent('will be kept: hintScope.');
  });

  it('says nothing about the rest when there is no rest', () => {
    show({ textConflict: true });
    expect(screen.queryByRole('note')).toBeNull();
  });
});
