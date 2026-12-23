import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import NewScriptDialog from './NewScriptDialog';

function open(typeId: string, typeLabel: string) {
  const props = { onCreate: vi.fn(), onCancel: vi.fn() };
  render(<NewScriptDialog existingNames={[]} typeId={typeId as never} typeLabel={typeLabel} {...props} />);
  return props;
}

describe('NewScriptDialog', () => {
  it('names a Web Dev entry an endpoint and says what the name is and which handler it starts with', () => {
    open('resources', 'Web Dev');
    expect(screen.getByRole('dialog', { name: 'New web dev endpoint' })).toBeInTheDocument();
    expect(screen.getByText(/address under/).textContent).toContain('/system/webdev/');
    expect(screen.getByText(/address under/).textContent).toContain('doGet');
  });

  it('keeps the script wording for an event script', () => {
    open('timer', 'Timer');
    expect(screen.getByRole('dialog', { name: 'New timer script' })).toBeInTheDocument();
  });

  it('closes on Escape and returns focus to the name field when it opens', () => {
    const props = open('script-python', 'Library');
    expect(document.activeElement).toBe(screen.getByLabelText('Name'));
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
    expect(props.onCancel).toHaveBeenCalledTimes(1);
  });
});
