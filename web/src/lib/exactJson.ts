/**
 * JSON that keeps every digit of a whole number.
 *
 * `JSON.parse` puts numbers in a double, so an Int8 tag's 9007199254740993 is
 * read as 9007199254740992, and writing the configuration back changes the
 * value nobody touched. Here a whole number a double may not hold is a `bigint`
 * instead. `JSON.stringify` throws on one, so a place that forgets this module
 * fails rather than rounds.
 */

/** Marks a number inside the JSON text. Random, so no string of the user's is taken for one. */
const MARK = `whole-number-${Math.random().toString(36).slice(2)}:`;
const MARKED = new RegExp(`"${MARK}(-?\\d+)"`, 'g');

/** A JSON string, or a number. */
const TOKEN = /"[^"\\]*(?:\\.[^"\\]*)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;

const isBigWhole = (text: string) => /^-?\d+$/.test(text) && !Number.isSafeInteger(Number(text));

/**
 * The number some text writes, a `bigint` for every whole number a double may not hold exactly, however it is
 * written: `+9007199254740993`, `9007199254740993.0` and `1e16` too.
 */
export function exactNumber(text: string): number | bigint {
  const n = Number(text);
  if (!Number.isInteger(n) || Number.isSafeInteger(n)) return n;
  const decimal = /^([+-]?)(\d*)\.?(\d*)(?:e([+-]?\d+))?$/i.exec(text.trim());
  // `0x…`, `0o…` and `0b…`, which `BigInt` reads as `Number` does.
  if (!decimal) return BigInt(text);
  const [, sign, whole, fraction, exponent = '0'] = decimal;
  const digits = whole + fraction;
  const zeros = Number(exponent) - fraction.length;
  if (zeros >= 0) return BigInt(sign + digits + '0'.repeat(zeros));
  return /[^0]/.test(digits.slice(zeros)) ? n : BigInt(sign + digits.slice(0, zeros));
}

/** Whether a whole number fits the 64 bits the gateway keeps an Int8 and a Long in. */
export const fitsLong = (n: number | bigint) => n >= -(2n ** 63n) && n < 2n ** 63n;

/** `JSON.parse`, with whole numbers beyond the safe range as `bigint`. */
export function parseJson(text: string): unknown {
  const plain: unknown = JSON.parse(text);
  if (!/\d{16}/.test(text)) return plain;
  return JSON.parse(
    text.replace(TOKEN, (token) => (isBigWhole(token) ? `"${MARK}${token}"` : token)),
    (_key, value: unknown) => (
      typeof value === 'string' && value.startsWith(MARK) ? BigInt(value.slice(MARK.length)) : value)
  );
}

/** `JSON.stringify`, writing a `bigint` as the number it is. `change` sees each value first, as a replacer does. */
export function stringifyJson(value: unknown, indent?: number, change: (value: unknown) => unknown = (v) => v): string {
  const text = JSON.stringify(value, (_key, v: unknown) => {
    const changed = change(v);
    return typeof changed === 'bigint' ? `${MARK}${changed}` : changed;
  }, indent) as string | undefined;
  // `undefined` has no JSON; `JSON.stringify` is typed as if it did.
  return text?.replace(MARKED, '$1') as string;
}
