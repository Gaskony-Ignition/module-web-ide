import { describe, expect, it } from 'vitest';
import { emptySettings } from '../api/namedQueries';
import { compare, mergeAttrs, mergeDoc, settingsDirty, type AttrState } from './merge';
import type { OpenDoc } from './documents';

/** Base text `base`, base settings from an empty query. */
function tab(overrides: Partial<OpenDoc> = {}): OpenDoc {
  const settings = emptySettings();
  return {
    uri: 'P::q::sql', kind: 'named-query', project: 'P', path: 'q', scriptKey: 'sql',
    typeLabel: 'Named Query', label: 'q', origin: 'local', etag: 's1', overridden: false,
    baseText: 'base', text: 'base', baseSettings: settings, settings,
    ...overrides,
  };
}

const gatewayCopy = (text: string, settings: object = {}) => {
  const theirs = { ...emptySettings(), ...settings };
  return { text, etag: 's9', query: { settings: theirs, baseSettings: theirs } };
};

const attrs = (base: AttrState['base'], attributes: AttrState['attributes']): AttrState =>
  ({ editable: ['hintScope', 'enabled'], base, attributes });

const read = (attributes: AttrState['base']) => ({ editable: ['hintScope', 'enabled'], attributes });

describe('text', () => {
  it.each([
    ['base', 'theirs', 'theirs', { taken: ['text'], kept: [], undecided: false }],
    ['mine', 'base', 'mine', { taken: [], kept: ['text'], undecided: false }],
    ['same', 'same', 'same', { taken: [], kept: [], undecided: false }],
  ])('mine %s, theirs %s: %s, with nothing to ask', (mine, theirs, merged, expected) => {
    const doc = tab({ text: mine });
    expect(compare(doc, undefined, gatewayCopy(theirs))).toMatchObject(expected);
    for (const side of ['mine', 'theirs'] as const) {
      expect(mergeDoc(doc, gatewayCopy(theirs), side)).toMatchObject({ text: merged, baseText: theirs, etag: 's9' });
    }
  });

  it('is a question only when both moved to different text', () => {
    const doc = tab({ text: 'mine' });
    expect(compare(doc, undefined, gatewayCopy('theirs'))).toMatchObject({ textConflict: true, undecided: true });
    expect(mergeDoc(doc, gatewayCopy('theirs'), 'mine').text).toBe('mine');
    expect(mergeDoc(doc, gatewayCopy('theirs'), 'theirs').text).toBe('theirs');
  });

  it('asks about an unsaved buffer when the user asked for the gateway copy', () => {
    const doc = tab({ text: 'mine' });
    expect(compare(doc, undefined, gatewayCopy('base'), true).textConflict).toBe(true);
    expect(mergeDoc(doc, gatewayCopy('base'), 'theirs', true).text).toBe('base');
  });
});

it('a tag value changed only in digits a double rounds away is still a change', () => {
  const at = (value: string) => `{"value":${value},"name":"N"}`;
  const doc = tab({ kind: 'tag', settings: undefined, baseText: at('9007199254740993'), text: at('9007199254740993') });
  expect(compare(doc, undefined, { text: at('9007199254740992'), etag: 's9' })).toMatchObject({ taken: ['text'] });
  expect(compare(doc, undefined, { text: '{"name": "N", "value": 9007199254740993}', etag: 's9' }).taken).toEqual([]);
});

describe('settings, one by one', () => {
  it('merges a query setting changed here with another changed there', () => {
    const doc = tab({ settings: { ...emptySettings(), description: 'mine' } });
    const current = gatewayCopy('base', { cacheEnabled: true });
    expect(compare(doc, undefined, current)).toEqual({
      textConflict: false, settings: [], taken: ['cacheEnabled'], kept: ['description'], undecided: false,
    });
    expect(mergeDoc(doc, current, 'theirs').settings).toMatchObject({ description: 'mine', cacheEnabled: true });
  });

  it('asks about the one setting both changed, and lets the side chosen settle only that', () => {
    const state = attrs({ hintScope: 'A', enabled: true }, { hintScope: 'G', enabled: true });
    const theirs = read({ hintScope: 'Z', enabled: false });
    expect(compare(tab({ settings: undefined }), state, { text: 'base', etag: 's9', attrs: theirs }))
      .toMatchObject({
        settings: [{ name: 'hintScope', mine: '"G"', theirs: '"Z"' }], taken: ['enabled'], undecided: true,
      });
    expect(mergeAttrs(state, theirs, 'mine').attributes).toEqual({ hintScope: 'G', enabled: false });
    expect(mergeAttrs(state, theirs, 'theirs').attributes).toEqual({ hintScope: 'Z', enabled: false });
  });

  it('takes a setting that only the gateway has gained, and leaves nothing to write', () => {
    const merged = mergeAttrs(attrs({}, {}), read({ enabled: false }), 'mine');
    expect(merged.attributes).toEqual({ enabled: false });
    expect(settingsDirty(merged)).toBe(false);
  });

  it('drops a setting the gateway no longer has when it was not changed here', () => {
    expect(mergeAttrs(attrs({ enabled: true }, { enabled: true }), read({}), 'mine').attributes).toEqual({});
  });

  it('does not count another key order as a change', () => {
    expect(settingsDirty(attrs({ hintScope: 'A', enabled: true }, { enabled: true, hintScope: 'A' }))).toBe(false);
  });
});
