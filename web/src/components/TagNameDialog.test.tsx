import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import TagNameDialog from './TagNameDialog';

describe('TagNameDialog choice labels', () => {
  it('shows the words for an option and still submits its value', () => {
    render(
      <TagNameDialog
        title="Import tags"
        submitLabel="Import"
        choice={{ label: 'If a tag already exists', options: ['Abort', 'MergeOverwrite'],
                  labels: { Abort: 'Stop at each tag that exists, and make the rest', MergeOverwrite: 'Merge' } }}
        onSubmit={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    const select = screen.getByLabelText('If a tag already exists') as HTMLSelectElement;
    expect([...select.options].map((o) => [o.value, o.textContent])).toEqual([
      ['Abort', 'Stop at each tag that exists, and make the rest'], ['MergeOverwrite', 'Merge'],
    ]);
  });
});
