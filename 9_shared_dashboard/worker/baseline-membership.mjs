// The build optionally injects the privately generated index into the Worker only.
const baselineIndexAsset = /*PRIVATE_BASELINE_INDEX*/null;
const baselineMagic = 'BIBIIDX1';
const baselineHeaderBytes = 44;
let baselineIndexPromise;

export function decodeBaselineIndex(bytes) {
  if (bytes.length < baselineHeaderBytes ||
      new TextDecoder().decode(bytes.subarray(0, baselineMagic.length)) !== baselineMagic) {
    throw new Error('Invalid baseline membership index');
  }
  const count = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(8, true);
  if (!count || count > bytes.length - baselineHeaderBytes) {
    throw new Error('Invalid baseline membership row count');
  }
  // Canonical source IDs are exactly representable; the encoder rejects larger baseline IDs.
  const ids = new Float64Array(count);
  let previous = 0;
  let offset = baselineHeaderBytes;
  for (let i = 0; i < count; i++) {
    let delta = 0, factor = 1, byte;
    do {
      if (offset >= bytes.length || !Number.isSafeInteger(factor)) throw new Error('Invalid baseline ID delta');
      byte = bytes[offset++];
      delta += (byte & 127) * factor;
      factor *= 128;
    } while (byte & 128);
    previous += delta;
    if (!delta || !Number.isSafeInteger(previous)) throw new Error('Invalid baseline ID order');
    ids[i] = previous;
  }
  if (offset !== bytes.length) throw new Error('Trailing bytes in baseline membership index');
  return {
    count,
    aggregateHash: Array.from(bytes.subarray(12, baselineHeaderBytes), byte => byte.toString(16).padStart(2, '0')).join(''),
    has(id) {
      const number = Number(id);
      // Valid upload IDs outside the baseline's safe range cannot be members of this index.
      if (!Number.isSafeInteger(number)) return false;
      let left = 0, right = ids.length;
      while (left < right) {
        const middle = Math.floor((left + right) / 2);
        if (ids[middle] < number) left = middle + 1;
        else right = middle;
      }
      return ids[left] === number;
    },
  };
}

export async function baselineMembershipVersion() {
  return await loadBaselineIndex() ? baselineIndexAsset.version : null;
}

async function loadBaselineIndex() {
  if (!baselineIndexAsset) return null;
  baselineIndexPromise ??= (async () => {
    const encoded = Uint8Array.from(atob(baselineIndexAsset.body), char => char.charCodeAt(0));
    const data = new Blob([encoded]).stream().pipeThrough(new DecompressionStream('gzip'));
    return decodeBaselineIndex(new Uint8Array(await new Response(data).arrayBuffer()));
  })().catch(() => null);
  return baselineIndexPromise;
}

function baselineReviewId(key, row) {
  const fromKey = key.startsWith('#') ? key.slice(1) : '';
  const fromRecord = typeof row.review_id === 'string' ? row.review_id : '';
  if (fromKey && fromRecord && fromKey !== fromRecord) return null;
  const id = fromRecord || fromKey;
  return /^[1-9][0-9]{0,19}$/.test(id) && BigInt(id) <= 18446744073709551615n ? id : null;
}

export async function withBaselineMembership(page, providedIndex) {
  const index = providedIndex === undefined ? await loadBaselineIndex() : providedIndex;
  const version = index ? baselineIndexAsset?.version || null : null;
  if (!Array.isArray(page.rows)) return { ...page, baseline_index: version };
  const rows = page.rows.map(([key, record]) => {
    const { baseline_member: _untrusted, ...row } = record;
    const id = index && baselineReviewId(key, row);
    return [key, id ? { ...row, baseline_member: index.has(id) } : row];
  });
  return { ...page, rows, baseline_index: version };
}
