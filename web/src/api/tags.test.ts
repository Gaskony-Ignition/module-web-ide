import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  exportTags, fetchTagEdit, moveTags, parseTagInput, qualityCode, renameTag, saveTagConfig, tagInputError, tagPath, tagProblems,
  writeTag,
} from './tags';
import { ApiError } from './scripts';

afterEach(() => vi.unstubAllGlobals());

function stubFetch(status: number, body: unknown) {
  const fn = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal('fetch', fn);
  return fn;
}

describe('parseTagInput', () => {
  it('reads booleans, accepting 1/0', () => {
    expect(parseTagInput('true', 'Boolean')).toBe(true);
    expect(parseTagInput('0', 'Boolean')).toBe(false);
    expect(parseTagInput('yes', 'Boolean')).toBeUndefined();
  });

  it('refuses text for a numeric tag instead of sending a string', () => {
    expect(parseTagInput('42', 'Int4')).toBe(42);
    expect(parseTagInput('4.5', 'Float8')).toBe(4.5);
    expect(parseTagInput('abc', 'Int4')).toBeUndefined();
    expect(parseTagInput('', 'Float4')).toBeUndefined();
  });

  it('keeps every digit of an Int8', () => {
    expect(parseTagInput(' 9007199254740993 ', 'Int8')).toBe(9007199254740993n);
    expect(parseTagInput('+9007199254740993.0', 'Int8')).toBe(9007199254740993n);
  });

  it('refuses a whole number too long for an Int8, and says what fits', () => {
    expect(parseTagInput('9223372036854775807', 'Int8')).toBe(9223372036854775807n);
    expect(parseTagInput('9223372036854775808', 'Int8')).toBeUndefined();
    expect(parseTagInput('-9223372036854775809', 'Int8')).toBeUndefined();
    expect(tagInputError('Int8')).toContain('-9223372036854775808 to 9223372036854775807');
    expect(tagInputError('Float8')).toBe('Not a valid Float8 value');
  });

  it.each([
    ['Int1', '-128', '127', '128', '-129'],
    ['Int2', '-32768', '32767', '70000', '-32769'],
    ['Int4', '-2147483648', '2147483647', '3000000000', '-2147483649'],
  ])('refuses what an %s would wrap to another number, and says what fits', (type, min, max, over, under) => {
    expect(parseTagInput(min, type)).toBe(Number(min));
    expect(parseTagInput(max, type)).toBe(Number(max));
    expect(parseTagInput(over, type)).toBeUndefined();
    expect(parseTagInput(under, type)).toBeUndefined();
    expect(tagInputError(type)).toContain(`whole numbers from ${min} to ${max}`);
  });

  it.each(['Int1', 'Int2', 'Int4', 'Int8'])('refuses a fraction for an %s, which would keep only its whole part', (type) => {
    expect(parseTagInput('4.7', type)).toBeUndefined();
    expect(parseTagInput('90071992547409930.5', type)).toBeUndefined();
    expect(parseTagInput('4.0', type)).toBe(4);
  });

  it('gives a float a plain number, as the gateway\'s 1.0E21 is read', () => {
    expect(parseTagInput('1000000000000000000000', 'Float8')).toBe(1e21);
    expect(parseTagInput('9007199254740993', 'Float4')).toBe(9007199254740992);
  });

  it('passes a string tag through untouched, spaces included', () => {
    expect(parseTagInput(' hello ', 'String')).toBe(' hello ');
  });
});

describe('tagPath', () => {
  it('brackets the provider', () => {
    expect(tagPath('default', 'A/B')).toBe('[default]A/B');
  });
});

describe('qualityCode', () => {
  it('drops the diagnostic text so a bad quality fits on its row', () => {
    expect(qualityCode('Bad_NodeIdUnknown("CreateMonitoredItems failed")')).toBe('Bad_NodeIdUnknown');
    expect(qualityCode('Good')).toBe('Good');
    expect(qualityCode("'Pump (old)' was there already")).toBe("'Pump (old)' was there already");
  });
});

describe('tagProblems', () => {
  it('leaves out every result that starts with Good, and counts what it does not show', () => {
    const skipped = Array.from({ length: 40 }, (_each, i) => `Good("Ignored: Tag already present. path=i${i}")`);
    expect(tagProblems([...skipped, 'Good', "40000 was not kept: 'a/m' is Int2"])).toBe("40000 was not kept: 'a/m' is Int2");
    expect(tagProblems(['a', 'Good', 'b', 'c', 'd', 'e'])).toBe('a. b. c (and 2 more)');
    expect(tagProblems(['Good', 'Bad_Failure("x")', "Aborted: 'i'"], ', ', qualityCode)).toBe("Bad_Failure, Aborted: 'i'");
  });
});

describe('tag editing clients', () => {
  it('writes an Int8 value, and reads an inherited one, digit for digit', async () => {
    const fn = vi.fn(async (_url: string, _init?: RequestInit) => new Response('{"inherited":{"value":9007199254740993}}'));
    vi.stubGlobal('fetch', fn);
    await writeTag('[default]T', 9007199254740993n, 'tok');
    expect(fn.mock.calls[0][1]?.body).toBe('{"path":"[default]T","value":9007199254740993}');
    expect((await fetchTagEdit('[default]T')).inherited).toEqual({ value: 9007199254740993n });
  });

  it('reads a tag for editing by its full path', async () => {
    const fetchMock = stubFetch(200, { local: '{}', resolved: '{}', signature: 's1', tagType: 'AtomicTag' });
    const info = await fetchTagEdit('[default]A/B');
    expect(info.signature).toBe('s1');
    expect(String(fetchMock.mock.calls[0][0])).toContain('/api/tags/edit?path=%5Bdefault%5DA%2FB');
  });

  it('saves with the signature and the CSRF header', async () => {
    const fetchMock = stubFetch(200, { ok: true, results: ['Good'], signature: 's2' });
    const result = await saveTagConfig('[default]T', '{"name":"T"}', 's1', 'tok');
    expect(result.signature).toBe('s2');
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({ path: '[default]T', json: '{"name":"T"}', signature: 's1' });
    expect((init.headers as Record<string, string>)['X-CSRF-Token']).toBe('tok');
  });

  it('turns a stale-signature save into a conflict', async () => {
    stubFetch(409, { error: 'changed', signature: 's9' });
    const error = await saveTagConfig('[default]T', '{}', 's1', 'tok').catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).isConflict).toBe(true);
  });

  it('sends rename and move bodies in the contract shape', async () => {
    const fetchMock = stubFetch(200, { ok: true, results: ['Good'] });
    await renameTag('[default]A', 'B', 't');
    await moveTags(['[default]A'], '[default]F', true, 'Rename', 't');
    const bodies = fetchMock.mock.calls.map((call) => JSON.parse(String((call[1] as RequestInit).body)));
    expect(bodies[0]).toEqual({ path: '[default]A', newName: 'B' });
    expect(bodies[1]).toEqual({ paths: ['[default]A'], destination: '[default]F', copy: true, collision: 'Rename' });
  });

  it('exports several paths as repeated query parameters', async () => {
    const fetchMock = stubFetch(200, { json: '{"tags":[]}' });
    expect(await exportTags(['[default]A', '[default]B'])).toBe('{"tags":[]}');
    expect(String(fetchMock.mock.calls[0][0]))
      .toContain('/api/tags/export?path=%5Bdefault%5DA&path=%5Bdefault%5DB');
  });
});
