import { describe, expect, it } from 'vitest';
import { exactNumber, fitsLong, parseJson, stringifyJson } from './exactJson';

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

describe('a typed number', () => {
  it.each([
    '9007199254740993', '+9007199254740993', ' 9007199254740993 ', '9007199254740993.0', '9007199254740993.',
    '9.007199254740993e15', '90071992547409930e-1', '0x20000000000001',
  ])('is exact where a double rounds it, however it is written: %s', (text) => {
    expect(exactNumber(text)).toBe(9007199254740993n);
  });

  it('is one kind of number for one value', () => {
    expect(exactNumber('1e16')).toBe(10000000000000000n);
    expect(exactNumber('10000000000000000')).toBe(10000000000000000n);
    expect(exactNumber('-9.223372036854775808E+18')).toBe(-9223372036854775808n);
    expect(exactNumber('9007199254740991')).toBe(9007199254740991);
  });

  it('is a plain number when it is not whole, or none', () => {
    expect(exactNumber('4.5')).toBe(4.5);
    expect(exactNumber('90071992547409930.5')).toBeTypeOf('number');
    expect(exactNumber('1e999')).toBe(Infinity);
    expect(exactNumber('abc')).toBeNaN();
  });

  it('fits the gateway\'s 64 bits or does not', () => {
    for (const n of [0, 4.5, 2n ** 63n - 1n, -(2n ** 63n)]) expect(fitsLong(n)).toBe(true);
    for (const n of [2n ** 63n, -(2n ** 63n) - 1n, 1e30]) expect(fitsLong(n)).toBe(false);
  });
});
