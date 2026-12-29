import { describe, expect, it } from 'vitest';
import { exactNumber, parseJson, stringifyJson } from './exactJson';

describe('JSON with whole numbers a double rounds', () => {
  it.each([
    '9007199254740993', '-9223372036854775808', '18446744073709551615', '1000000000000000000000',
    '{"value":9007199254740993,"tags":[{"value":[-9007199254740993,1,2.5]}]}',
    '{"9007199254740993":"9007199254740993","s":"a \\"9007199254740993\\\\","n":9007199254740993}',
  ])('is written back as it was read: %s', (text) => {
    expect(stringifyJson(parseJson(text))).toBe(text);
  });

  it('keeps every other value as JSON.parse gives it', () => {
    const text = '{"a":9007199254740991,"b":1.0E16,"c":0.12345678901234567,"d":null,"e":[true,"x"],"f":-0,"g":1767225600000}';
    expect(parseJson(text)).toEqual(JSON.parse(text));
  });

  it('refuses what JSON.parse refuses', () => {
    expect(() => parseJson('{"a": 9007199254740993')).toThrow(SyntaxError);
    expect(() => parseJson('{a: 9007199254740993}')).toThrow(SyntaxError);
  });

  it('indents as asked, and lets the caller change a value first', () => {
    expect(stringifyJson({ a: 9007199254740993n }, 2)).toBe('{\n  "a": 9007199254740993\n}');
    expect(stringifyJson({ a: 1 }, undefined, (v) => (v === 1 ? 9007199254740993n : v))).toBe('{"a":9007199254740993}');
    expect(stringifyJson(undefined)).toBeUndefined();
  });
});

it('a typed number is a bigint only where a double may round it', () => {
  expect(exactNumber('9007199254740993')).toBe(9007199254740993n);
  expect(exactNumber('9007199254740991')).toBe(9007199254740991);
  expect(exactNumber('1e16')).toBe(1e16);
  expect(exactNumber('4.5')).toBe(4.5);
});
