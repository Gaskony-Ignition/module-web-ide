import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { EditorView } from '@codemirror/view';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { TagPropertyDescriptor } from '../api/tags';
import { fetchTagModel } from '../api/tags';
import { parseJson, stringifyJson } from '../lib/exactJson';
import { newTagDoc, type OpenDoc } from '../workspace/documents';
import TagPropertyForm from './TagPropertyForm';

vi.mock('../api/tags', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/tags')>()),
  fetchTagModel: vi.fn(),
}));

const mockModel = vi.mocked(fetchTagModel);

function prop(name: string, type: string, category: string, extra: Partial<TagPropertyDescriptor> = {}): TagPropertyDescriptor {
  return { name, type, default: null, allowedValues: null, category, label: null, ...extra };
}

const MEMORY_MODEL: TagPropertyDescriptor[] = [
  prop('name', 'String', 'core'),
  prop('enabled', 'Boolean', 'core', { default: true }),
  prop('tagGroup', 'String', 'core', { default: 'Default', allowedValues: ['Default', 'Fast'] }),
  prop('valueSource', 'String', 'value', { default: 'memory', allowedValues: ['opc', 'memory', 'expr', 'db', 'reference', 'derived'] }),
  prop('dataType', 'DataType', 'value', { default: 'Int4', allowedValues: ['Int4', 'Float8', 'String', 'Boolean'] }),
  prop('value', 'QualifiedValue', 'value'),
  prop('engUnit', 'String', 'numeric', { default: '', allowedValues: ['kPa', 'degC'] }),
  prop('deadband', 'Double', 'numeric', { default: 0 }),
  prop('tooltip', 'String', 'meta', { default: '' }),
  prop('documentation', 'String', 'meta', { default: '' }),
  prop('readOnly', 'Boolean', 'security', { default: false }),
  prop('eventScripts', 'TagEventScripts', 'scripting'),
  prop('alarms', 'AlarmConfiguration', 'alarms'),
  prop('historyEnabled', 'Boolean', 'history', { default: false }),
  prop('alm_extp_res', 'String', 'other'),
];

const OPC_MODEL: TagPropertyDescriptor[] = [
  ...MEMORY_MODEL.filter((p) => p.name !== 'value'),
  prop('opcServer', 'String', 'value', { allowedValues: ['Ignition OPC UA Server'] }),
  prop('opcItemPath', 'String', 'value', { default: '' }),
];

function doc(local: object, inherited: Record<string, unknown> = {}, tagType = 'AtomicTag'): OpenDoc {
  return newTagDoc({
    path: '[default]Line/Motor',
    local: JSON.stringify(local),
    resolved: JSON.stringify({ ...inherited, ...local }),
    signature: 's1',
    tagType,
    inherited,
  });
}

/** Renders the form and re-renders with every text it reports, as the workspace does. */
function harness(start: OpenDoc, readOnly = false) {
  let current = start;
  const onChange = vi.fn((text: string) => {
    current = { ...current, text };
    view.rerender(<TagPropertyForm doc={current} onChange={onChange} readOnly={readOnly} csrfToken="t" />);
  });
  const view = render(<TagPropertyForm doc={current} onChange={onChange} readOnly={readOnly} csrfToken="t" />);
  return { onChange, last: () => JSON.parse(current.text) as Record<string, unknown>, lastText: () => current.text, view };
}

beforeEach(() => {
  mockModel.mockReset();
  mockModel.mockImplementation(async (_path, json) => (
    (JSON.parse(json) as { valueSource?: string }).valueSource === 'opc' ? OPC_MODEL : MEMORY_MODEL
  ));
});

describe('TagPropertyForm', () => {
  it('asks the model about the configuration and renders its sections in Designer order', async () => {
    harness(doc({ name: 'Motor', tagType: 'AtomicTag', valueSource: 'memory' }));
    await screen.findByRole('button', { name: /Basic/ });
    expect(mockModel).toHaveBeenCalledWith('[default]Line/Motor', expect.stringContaining('"valueSource":"memory"'), 't');
    const titles = screen.getAllByRole('button', { expanded: true }).map((b) => b.textContent?.replace(/^[▾▸]/, ''));
    expect(titles).toEqual(['Basic', 'Value', 'Numeric', 'Metadata', 'Security', 'Scripting', 'Alarms', 'History']);
    expect(screen.getByLabelText('Value Source')).toHaveValue('memory');
    expect(screen.getByLabelText('Name')).toHaveAttribute('readonly');
    // Platform bookkeeping never shows.
    expect(screen.queryByText('alm_extp_res')).toBeNull();
  });

  it('collapses a section from its heading button', async () => {
    harness(doc({ name: 'Motor' }));
    const basic = await screen.findByRole('button', { name: /Basic/ });
    fireEvent.click(basic);
    expect(basic).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByLabelText('Enabled')).not.toBeVisible();
  });

  it('shows an override with a reset, and an inherited value dimmed without one', async () => {
    harness(doc({ name: 'M', tooltip: 'mine' }, { tooltip: 'theirs', documentation: 'from the UDT' }));
    const tooltip = await screen.findByLabelText('Tooltip');
    expect(tooltip).toHaveValue('mine');
    expect(tooltip.closest('.tag-form-row')).toHaveClass('is-overridden');
    expect(screen.getByRole('button', { name: 'Reset Tooltip to inherited/default' })).toBeTruthy();

    const docs = screen.getByLabelText('Documentation');
    expect(docs).toHaveValue('from the UDT');
    expect(docs.closest('.tag-form-row')).toHaveClass('is-inherited');
    expect(screen.queryByRole('button', { name: 'Reset Documentation to inherited/default' })).toBeNull();
    // Neither inherited nor local: the model default.
    expect(screen.getByLabelText('Enabled')).toBeChecked();
  });

  it('editing an inherited field adds the key at the end, keeping the others in place', async () => {
    const h = harness(doc({ name: 'M', tagType: 'AtomicTag', valueSource: 'memory' }));
    fireEvent.change(await screen.findByLabelText('Tooltip'), { target: { value: 'hello' } });
    expect(Object.keys(h.last())).toEqual(['name', 'tagType', 'valueSource', 'tooltip']);
    expect(h.last().tooltip).toBe('hello');
    expect(h.lastText()).toContain('\n  "tooltip": "hello"');
    expect(screen.getByRole('button', { name: 'Reset Tooltip to inherited/default' })).toBeTruthy();
  });

  describe('an Int8 beyond what a double holds', () => {
    const BIG = '9007199254740993';
    const value = () => screen.getByRole('textbox', { name: 'Value' });
    const int8 = (local: string, inherited: Record<string, unknown> = {}) => newTagDoc({
      path: '[default]N', local, resolved: local, signature: 's1', tagType: 'AtomicTag', inherited,
    });

    it('is shown, sent to the model and written back digit for digit when another property is edited', async () => {
      const local = `{"name":"N","dataType":"Int8","value":${BIG},"alarms":[{"name":"A","setpointA":-${BIG}}]}`;
      const h = harness(int8(local));
      const tooltip = await screen.findByLabelText('Tooltip');
      expect(value()).toHaveValue(BIG);
      expect(screen.getByLabelText('Setpoint')).toHaveValue(`-${BIG}`);
      expect(mockModel.mock.calls[0][1]).toContain(`"value":${BIG}`);
      fireEvent.change(tooltip, { target: { value: 'hello' } });
      expect(h.lastText().replace(/\s/g, '')).toBe(local.replace(/}$/, ',"tooltip":"hello"}'));
    });

    it('is kept as typed, as a value and as a number', async () => {
      mockModel.mockResolvedValue([...MEMORY_MODEL, prop('historyMaxAge', 'Long', 'history')]);
      const h = harness(int8('{"name":"N","dataType":"Int8","value":1}'));
      fireEvent.change(await screen.findByLabelText('Max Time Between Samples'), { target: { value: BIG } });
      fireEvent.change(value(), { target: { value: BIG } });
      expect(value()).toHaveValue(BIG);
      expect(h.lastText()).toContain(`"value": ${BIG}`);
      expect(h.lastText()).toContain(`"historyMaxAge": ${BIG}`);
    });

    it('is refused beyond 64 bits, saying what fits, and the text keeps the value it had', async () => {
      mockModel.mockResolvedValue([...MEMORY_MODEL, prop('historyMaxAge', 'Long', 'history')]);
      const h = harness(int8('{"name":"N","dataType":"Int8","value":1}'));
      const age = await screen.findByLabelText('Max Time Between Samples');
      fireEvent.change(age, { target: { value: '9223372036854775808' } });
      expect(age).toHaveAttribute('aria-invalid', 'true');
      expect(screen.getByRole('alert')).toHaveTextContent(
        'Not a valid Long value: it holds whole numbers from -9223372036854775808 to 9223372036854775807');
      fireEvent.change(value(), { target: { value: '18446744073709551617' } });
      expect(value()).toHaveAttribute('aria-invalid', 'true');
      const alerts = screen.getAllByRole('alert');
      expect(alerts).toHaveLength(2);
      for (const alert of alerts) expect(alert).toHaveTextContent('-9223372036854775808 to 9223372036854775807');
      expect(h.onChange).not.toHaveBeenCalled();
    });

    it('typed in a Float8 or a Double is the number the gateway writes back', async () => {
      const h = harness(int8('{"name":"N","dataType":"Float8","value":1}'));
      fireEvent.change(await screen.findByLabelText('Deadband'), { target: { value: '1000000000000000000000' } });
      fireEvent.change(value(), { target: { value: '1000000000000000000000' } });
      const theirs = '{"name":"N","dataType":"Float8","value":1.0E21,"deadband":1.0E21}';
      expect(h.lastText()).toBe(stringifyJson(parseJson(theirs), 2));
    });

    it('stays in the inherited parameters when one beside it is edited', async () => {
      mockModel.mockResolvedValue([prop('parameters', 'Object', 'parameters')]);
      const h = harness(int8('{"name":"N"}', {
        parameters: { big: { dataType: 'Long', value: BigInt(BIG) }, other: { dataType: 'Long', value: 1 } },
      }));
      fireEvent.change(await screen.findByLabelText('other value'), { target: { value: '2' } });
      expect(h.lastText()).toContain(`"value": ${BIG}`);
    });

    it('leaves a double being typed as it is typed', async () => {
      harness(int8('{"name":"N","dataType":"Float8","value":1}'));
      await screen.findByLabelText('Tooltip');
      fireEvent.change(value(), { target: { value: '1e16' } });
      expect(value()).toHaveValue('1e16');
    });
  });

  it.each([
    ['Short', '-32768', '32767', '32768', '-32769'],
    ['Integer', '-2147483648', '2147483647', '3000000000', '-2147483649'],
  ])('refuses what a property of type %s would wrap, and a fraction, saying what fits', async (type, min, max, over, under) => {
    mockModel.mockResolvedValue([...MEMORY_MODEL, prop('scanLimit', type, 'numeric')]);
    const h = harness(doc({ name: 'M' }));
    const field = await screen.findByLabelText('scanLimit');
    for (const fits of [min, max]) {
      fireEvent.change(field, { target: { value: fits } });
      expect(h.last().scanLimit).toBe(Number(fits));
    }
    for (const refused of [over, under, '4.7']) {
      fireEvent.change(field, { target: { value: refused } });
      expect(field).toHaveAttribute('aria-invalid', 'true');
      expect(screen.getByRole('alert')).toHaveTextContent(`Not a valid ${type} value: it holds whole numbers from ${min} to ${max}`);
      expect(h.last().scanLimit).toBe(Number(max));
    }
  });

  it('Reset empties a number with no default, whatever refused text it held', async () => {
    mockModel.mockResolvedValue([...MEMORY_MODEL, prop('scanLimit', 'Integer', 'numeric', { default: undefined })]);
    harness(doc({ name: 'M', scanLimit: 5 }));
    const field = await screen.findByLabelText('scanLimit');
    fireEvent.change(field, { target: { value: '3000000000' } });
    expect(screen.getByRole('alert')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Reset scanLimit to inherited/default' }));
    expect(screen.getByLabelText('scanLimit')).toHaveValue('');
    expect(screen.getByLabelText('scanLimit')).not.toHaveAttribute('aria-invalid');
    expect(screen.queryByRole('alert')).toBeNull();
  });

  describe('Reset of an override equal to what it overrides shows that, not the refused text', () => {
    const resetOf = (name: string) => fireEvent.click(screen.getByRole('button', { name: `Reset ${name} to inherited/default` }));

    it.each([
      ['Value', { value: 5 }, '5', 'abc'],
      ['Deadband', { deadband: 5 }, '5', 'abc'],
      ['extraJson', { extraJson: { a: 1 } }, '{ "a": 1 }', '{"a": '],
    ])('%s', async (label, held, shown, refused) => {
      mockModel.mockResolvedValue([...MEMORY_MODEL, prop('extraJson', 'Object', 'meta')]);
      const h = harness(doc({ name: 'M', dataType: 'Int4', ...held }, held));
      await screen.findByLabelText('Tooltip');
      const field = () => screen.getByRole('textbox', { name: label });
      fireEvent.change(field(), { target: { value: refused } });
      expect(field()).toHaveAttribute('aria-invalid', 'true');
      resetOf(label);
      expect(h.last()).toEqual({ name: 'M', dataType: 'Int4' });
      expect(field()).toHaveValue(shown);
      expect(field()).not.toHaveAttribute('aria-invalid');
      expect(screen.queryByRole('alert')).toBeNull();
    });

    it('a UDT parameter', async () => {
      const parameters = { P: { dataType: 'Integer', value: 5 } };
      mockModel.mockResolvedValue([prop('parameters', 'BoundPropertySet', 'parameters', { label: 'Parameters' })]);
      harness(doc({ name: 'M', parameters }, { parameters }, 'UdtInstance'));
      fireEvent.change(await screen.findByLabelText('P value'), { target: { value: 'abc' } });
      resetOf('Parameters');
      expect(screen.getByLabelText('P value')).toHaveValue('5');
      expect(screen.queryByRole('alert')).toBeNull();
    });

    it.each(['Setpoint', 'Alarms'])('an alarm, by the Reset of %s', async (which) => {
      const alarms = [{ name: 'A', mode: 'AboveValue', setpointA: 0 }];
      harness(doc({ name: 'M', alarms }, { alarms }));
      const setpoint = () => screen.getByLabelText('Setpoint');
      await screen.findByLabelText('Tooltip');
      fireEvent.change(setpoint(), { target: { value: 'abc' } });
      expect(setpoint()).toHaveAttribute('aria-invalid', 'true');
      resetOf(which);
      expect(setpoint()).toHaveValue('0');
      expect(setpoint()).not.toHaveAttribute('aria-invalid');
    });
  });

  it.each(['4.7', '3000000000'])('takes %s as the value where the data type is bound to a UDT parameter', async (typed) => {
    const h = harness(doc({ name: 'M', dataType: { bindType: 'parameter', binding: '{type}' }, value: 1 }));
    await screen.findByLabelText('Tooltip');
    fireEvent.change(screen.getByRole('textbox', { name: 'Value' }), { target: { value: typed } });
    expect(screen.queryByRole('alert')).toBeNull();
    expect(String(h.last().value)).toBe(typed);
  });

  it('reset removes the key from the local JSON', async () => {
    const h = harness(doc({ name: 'M', tooltip: 'mine', enabled: false }, { tooltip: 'theirs' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Reset Tooltip to inherited/default' }));
    expect(h.last()).toEqual({ name: 'M', enabled: false });
    expect(screen.getByLabelText('Tooltip')).toHaveValue('theirs');
  });

  it('types widgets: checkbox, select, number, engineering units with suggestions, typed value', async () => {
    const h = harness(doc({ name: 'M', dataType: 'Float8', value: 1.5 }));
    expect(await screen.findByLabelText('Read Only')).toHaveAttribute('type', 'checkbox');
    expect(screen.getByLabelText('Data Type').tagName).toBe('SELECT');
    const units = screen.getByLabelText('Engineering Units');
    expect(units).toHaveAttribute('list');
    fireEvent.change(units, { target: { value: 'bar' } });
    expect(h.last().engUnit).toBe('bar');

    const deadband = screen.getByLabelText('Deadband');
    fireEvent.change(deadband, { target: { value: '1e' } });
    expect(deadband).toHaveAttribute('aria-invalid', 'true');
    expect(h.last().deadband).toBeUndefined();
    fireEvent.change(deadband, { target: { value: '0.5' } });
    expect(h.last().deadband).toBe(0.5);

    const value = screen.getByLabelText('Value', { selector: 'input' });
    fireEvent.change(value, { target: { value: 'abc' } });
    expect(h.last().value).toBe(1.5);
    fireEvent.change(value, { target: { value: '7.25' } });
    expect(h.last().value).toBe(7.25);
  });

  it('re-asks the model when the value source changes, and shows the new fields', async () => {
    const h = harness(doc({ name: 'M', valueSource: 'memory' }));
    fireEvent.change(await screen.findByLabelText('Value Source'), { target: { value: 'opc' } });
    expect(h.last().valueSource).toBe('opc');
    expect(await screen.findByLabelText('OPC Item Path')).toBeTruthy();
    expect(mockModel).toHaveBeenCalledTimes(2);
    expect(mockModel.mock.calls[1][1]).toContain('"valueSource":"opc"');
  });

  it('does not re-ask the model for an edit that cannot change what applies', async () => {
    harness(doc({ name: 'M', valueSource: 'memory' }));
    fireEvent.change(await screen.findByLabelText('Tooltip'), { target: { value: 'x' } });
    await act(async () => { await new Promise((r) => setTimeout(r, 400)); });
    expect(mockModel).toHaveBeenCalledTimes(1);
  });

  it('lists a stale local key the model no longer describes under Other, resettable', async () => {
    const h = harness(doc({ name: 'M', valueSource: 'memory', opcItemPath: 'ns=1;s=x' }));
    expect(await screen.findByRole('button', { name: /Other/ })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Reset OPC Item Path to inherited/default' }));
    expect(h.last()).toEqual({ name: 'M', valueSource: 'memory' });
  });

  it('adds, edits, duplicates and deletes alarms', async () => {
    const h = harness(doc({ name: 'M' }));
    await screen.findByRole('button', { name: /Alarms/ });
    fireEvent.click(screen.getByRole('button', { name: 'Add alarm' }));
    expect(h.last().alarms).toEqual([{ name: 'New Alarm', mode: 'AboveValue', setpointA: 0 }]);

    const editor = screen.getByRole('group', { name: 'Alarm New Alarm' });
    fireEvent.change(within(editor).getByLabelText('Setpoint'), { target: { value: '80' } });
    fireEvent.change(within(editor).getByLabelText('Priority'), { target: { value: 'High' } });
    expect(h.last().alarms).toEqual([{ name: 'New Alarm', mode: 'AboveValue', setpointA: 80, priority: 'High' }]);

    // Between shows the second setpoint; Bit shows only the bit fields.
    fireEvent.change(within(editor).getByLabelText('Mode'), { target: { value: 'BetweenValues' } });
    expect(within(screen.getByRole('group', { name: 'Alarm New Alarm' })).getByLabelText('High Setpoint')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Mode'), { target: { value: 'Bit' } });
    expect(screen.queryByLabelText('Setpoint')).toBeNull();
    expect(screen.getByLabelText('Bit Position')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Duplicate' }));
    const alarms = h.last().alarms as { name: string }[];
    expect(alarms.map((a) => a.name)).toEqual(['New Alarm', 'New Alarm copy']);
    expect(screen.getByRole('button', { name: /New Alarm copy/ })).toHaveAttribute('aria-current', 'true');

    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect((h.last().alarms as { name: string }[]).map((a) => a.name)).toEqual(['New Alarm']);
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(h.last().alarms).toEqual([]);
  });

  it('copies inherited alarms into the local JSON on the first edit, and Reset drops them', async () => {
    const inheritedAlarms = [{ name: 'Hi', mode: 'AboveValue', setpointA: 10 }];
    const h = harness(doc({ name: 'M' }, { alarms: inheritedAlarms }));
    expect(await screen.findByText('Above Setpoint · Low')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Setpoint'), { target: { value: '12' } });
    expect(h.last().alarms).toEqual([{ name: 'Hi', mode: 'AboveValue', setpointA: 12 }]);
    fireEvent.click(screen.getByRole('button', { name: 'Reset Alarms to inherited/default' }));
    expect(h.last()).toEqual({ name: 'M' });
  });

  it('edits, adds and removes event scripts', async () => {
    const h = harness(doc({ name: 'M', eventScripts: [{ eventid: 'valueChanged', script: '\tprint 1' }] }));
    await screen.findByText('Value Changed');
    const host = document.querySelector('.tag-form-code .cm-editor') as HTMLElement;
    const view = EditorView.findFromDOM(host);
    if (!view) throw new Error('no script editor');
    view.dispatch({ changes: { from: view.state.doc.length, insert: '\n\tprint 2' } });
    expect(h.last().eventScripts).toEqual([{ eventid: 'valueChanged', script: '\tprint 1\n\tprint 2' }]);

    fireEvent.change(screen.getByLabelText('Add event script'), { target: { value: 'alarmActive' } });
    expect((h.last().eventScripts as { eventid: string }[]).map((s) => s.eventid)).toEqual(['valueChanged', 'alarmActive']);

    fireEvent.click(screen.getByRole('button', { name: 'Remove Value Changed script' }));
    expect(h.last().eventScripts).toEqual([{ eventid: 'alarmActive', script: '\tpass' }]);
  });

  it('edits UDT parameters', async () => {
    mockModel.mockImplementation(async () => [prop('name', 'String', 'core'), prop('parameters', 'BoundPropertySet', 'parameters')]);
    const h = harness(doc({ name: 'T', tagType: 'UdtType', parameters: { P1: { dataType: 'String', value: 'abc' } } }, {}, 'UdtType'));
    fireEvent.change(await screen.findByLabelText('P1 value'), { target: { value: 'xyz' } });
    expect(h.last().parameters).toEqual({ P1: { dataType: 'String', value: 'xyz' } });
    fireEvent.change(screen.getByLabelText('New parameter'), { target: { value: 'Rate' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add parameter' }));
    expect(Object.keys(h.last().parameters as object)).toEqual(['P1', 'Rate']);
    fireEvent.click(screen.getByRole('button', { name: 'Remove parameter P1' }));
    expect(h.last().parameters).toEqual({ Rate: { dataType: 'String', value: '' } });
  });

  describe('the data type of a UDT parameter', () => {
    const udt = (parameters: Record<string, unknown>) => {
      mockModel.mockResolvedValue([prop('parameters', 'BoundPropertySet', 'parameters')]);
      return harness(doc({ name: 'T', tagType: 'UdtType', parameters }, {}, 'UdtType'));
    };
    const options = () => within(screen.getByLabelText('P data type')).getAllByRole('option').map((o) => o.textContent);

    it('is offered from what the gateway has', async () => {
      udt({ P: { dataType: 'Integer', value: 1 } });
      await screen.findByLabelText('P data type');
      expect(options()).toEqual(['String', 'Integer', 'Float']);
      expect(screen.queryByText(/treats this as Integer/)).toBeNull();
    });

    it.each(['Double', 'Long', 'Boolean'])('%s, which the gateway does not have, is shown as stored with what becomes of it', async (type) => {
      const h = udt({ P: { dataType: type, value: 1 } });
      const select = await screen.findByLabelText('P data type');
      expect(select).toHaveValue(type);
      expect(options()).toEqual([type, 'String', 'Integer', 'Float']);
      expect(screen.getByText(`The gateway has no ${type} type and treats this as Integer.`)).toBeTruthy();
      expect(h.onChange).not.toHaveBeenCalled();
      // Kept as an Integer, so a fraction is refused here too.
      fireEvent.change(screen.getByLabelText('P value'), { target: { value: '4.7' } });
      expect(screen.getByRole('alert')).toHaveTextContent('it holds whole numbers');

      fireEvent.change(select, { target: { value: 'Float' } });
      expect(screen.queryByText(/treats this as Integer/)).toBeNull();
      fireEvent.change(screen.getByLabelText('P value'), { target: { value: '4.7' } });
      expect(h.last().parameters).toEqual({ P: { dataType: 'Float', value: 4.7 } });
    });

    it('is read whatever its case, as the gateway does', async () => {
      const h = udt({ P: { dataType: 'float', value: 1 } });
      fireEvent.change(await screen.findByLabelText('P value'), { target: { value: '4.7' } });
      expect(h.last().parameters).toEqual({ P: { dataType: 'float', value: 4.7 } });
      expect(screen.queryByText(/treats this as Integer/)).toBeNull();
    });

    it.each(['Integer', 'Float'])('changed to %s leaves empty text out, and any other value in', async (type) => {
      const h = udt({ P: { dataType: 'String', value: '' }, Q: { dataType: 'String', value: '42' } });
      fireEvent.change(await screen.findByLabelText('P data type'), { target: { value: type } });
      fireEvent.change(screen.getByLabelText('Q data type'), { target: { value: type } });
      expect(h.last().parameters).toEqual({ P: { dataType: type }, Q: { dataType: type, value: '42' } });
      expect(screen.getByLabelText('P value')).toHaveValue('');
    });
  });

  it('points to the JSON tab when the buffer does not parse', () => {
    const broken = { ...doc({ name: 'M' }), text: '{"name": ' };
    render(<TagPropertyForm doc={broken} onChange={vi.fn()} readOnly={false} csrfToken="t" />);
    expect(screen.getByText(/JSON tab/)).toBeTruthy();
    expect(mockModel).not.toHaveBeenCalled();
  });

  it('falls back to the configuration’s own keys when the model cannot be read', async () => {
    mockModel.mockRejectedValue(new Error('403 Forbidden'));
    harness(doc({ name: 'M', tooltip: 'x', enabled: true }));
    expect(await screen.findByRole('alert')).toHaveTextContent('403 Forbidden');
    expect(screen.getByLabelText('Tooltip')).toHaveValue('x');
  });

  it('disables everything when read-only', async () => {
    harness(doc({ name: 'M', tooltip: 'x', alarms: [{ name: 'A', mode: 'Bit' }] }), true);
    await screen.findByLabelText('Tooltip');
    expect(screen.getByLabelText('Tooltip')).toBeDisabled();
    expect(within(screen.getByRole('region', { name: 'Basic' })).getByLabelText('Enabled')).toBeDisabled();
    expect(within(screen.getByRole('group', { name: 'Alarm A' })).getByLabelText('Bit Position')).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Add alarm' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Reset Tooltip to inherited/default' })).toBeDisabled();
    // Section headings stay usable, so a reader can still fold the form.
    expect(screen.getByRole('button', { name: /Basic/ })).toBeEnabled();
  });

  it('re-asks the model only after a pause when several triggers change together', async () => {
    const h = harness(doc({ name: 'M', valueSource: 'memory' }));
    await screen.findByLabelText('Value Source');
    fireEvent.change(screen.getByLabelText('Value Source'), { target: { value: 'expr' } });
    fireEvent.change(screen.getByLabelText('Value Source'), { target: { value: 'opc' } });
    await waitFor(() => expect(mockModel).toHaveBeenCalledTimes(2));
    expect(mockModel.mock.calls[1][1]).toContain('"valueSource":"opc"');
    expect(h.last().valueSource).toBe('opc');
  });
});
