/** Reduce only the displayed trace. Every retained point keeps its conversion time. */
export function peakEnvelope(
  clock: readonly number[], values: readonly (number | null)[],
  pixelWidth: number, [min, max]: readonly [number, number],
): [number[], (number | null)[]] {
  const n = Math.min(clock.length, values.length);
  if (n === 0) return [[], []];
  if (!(max > min) || !Number.isFinite(min + max)) return [clock.slice(0,n), values.slice(0,n)];
  const columns = Math.max(1, Math.floor(pixelWidth));
  const boundary = (value: number, inclusive: boolean) => {
    let left = 0, right = n;
    while (left < right) {
      const i = (left + right) >>> 1;
      if (clock[i] < value || (inclusive && clock[i] === value)) left = i + 1;
      else right = i;
    }
    return left;
  };
  const first = Math.max(0, boundary(min, false) - 1);
  const end = Math.min(n, boundary(max, true) + 1);
  if (end - first <= columns * 3) return [clock.slice(first, end), values.slice(first, end)];

  const t: number[] = [], y: (number | null)[] = [];
  let previous = -1;
  const keep = (i: number) => {
    if (i <= previous) return;
    t.push(clock[i]);
    const value = values[i];
    y.push(value !== null && Number.isFinite(value) ? value : null);
    previous = i;
  };
  let low = -1, high = -1, gap = -1, bucket = -1;
  const flush = () => {
    // Min and max are ordered by original sample index, never by amplitude.
    for (const i of [low, high, gap].sort((a, b) => a - b)) keep(i);
    low = high = gap = -1;
  };
  keep(first);
  const columnOffset = columns / (max - min);
  for (let i = first + 1; i < end - 1; i++) {
    const next = Math.min(columns - 1, Math.max(0, Math.floor((clock[i] - min) * columnOffset)));
    if (next !== bucket) { flush(); bucket = next; }
    const value = values[i];
    if (value === null || !Number.isFinite(value)) {
      if (gap < 0) gap = i;
    } else {
      if (low < 0 || value < values[low]!) low = i;
      if (high < 0 || value > values[high]!) high = i;
    }
  }
  flush();
  keep(end - 1);
  return [t, y];
}
