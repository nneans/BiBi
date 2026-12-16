const uuid = value => typeof value === 'string' && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value);
const statuses = new Set(['pending', 'confirmed', 'rejected', 'applied']);
const aspects = new Set([
  'taste', 'freshness', 'quality', 'delivery', 'packaging', 'price', 'quantity', 'texture',
  'cooking_convenience', 'cooking_result', 'ingredient_composition', 'description_match', 'overall_satisfaction',
]);
const quantitySubreasons = new Set(['size', 'weight', 'count']);

function fields(value, required, optional = []) {
  return value && typeof value === 'object' && !Array.isArray(value) &&
    required.every(key => Object.hasOwn(value, key)) &&
    Object.keys(value).every(key => required.includes(key) || optional.includes(key));
}

function evidenceIsValid(decision, evidence) {
  if (!Array.isArray(evidence) || evidence.length > 25) return false;
  if (decision === 'dismiss') return evidence.length === 0;
  if (decision !== 'correct' || !evidence.length) return false;
  return evidence.every(item => fields(item, ['aspect', 'quote'], ['subreason']) && aspects.has(item.aspect) &&
    typeof item.quote === 'string' && item.quote.trim().length > 0 && item.quote.length <= 500 && !item.quote.includes('\u0000') &&
    (!Object.hasOwn(item, 'subreason') || (item.aspect === 'quantity' && quantitySubreasons.has(item.subreason)))) &&
    new Set(evidence.map(({aspect, quote, subreason}) => JSON.stringify([aspect, quote, subreason]))).size === evidence.length;
}

export async function reviewCorrectionsRoute(request, env, url, {rpc, bodyJSON, failure, json}, actor) {
  const route = url.pathname;
  if (request.method === 'GET' && route === '/api/review-corrections/list') {
    const state = url.searchParams.get('state') ?? 'pending';
    const cursor = url.searchParams.get('cursor');
    if (!statuses.has(state) || (cursor !== null && !uuid(cursor))) failure(400, '검수 상태 또는 페이지 정보를 확인해 주세요.');
    return json(await rpc(env, 'bibi_review_list', {p_state: state, p_cursor: cursor ?? null, p_limit: 25}));
  }
  if (request.method !== 'POST' || !['/api/review-corrections/submit', '/api/review-corrections/decide'].includes(route)) {
    return json({error: '지원하지 않는 검수 요청입니다.'}, 404);
  }
  if (request.headers.get('origin') !== url.origin) failure(403, '이 대시보드에서 직접 요청해 주세요.');
  if (route === '/api/review-corrections/decide') {
    const body = await bodyJSON(request);
    if (!fields(body, ['id', 'approved']) || !uuid(body.id) || typeof body.approved !== 'boolean') {
      failure(400, '검수 요청 ID와 승인 여부를 확인해 주세요.');
    }
    return json(await rpc(env, 'bibi_review_decide', {p_id: body.id, p_actor: actor, p_approved: body.approved}));
  }
  const body = await bodyJSON(request);
  if (!fields(body, ['id', 'review_key', 'decision', 'evidence']) || !uuid(body.id) ||
      typeof body.review_key !== 'string' || !body.review_key || body.review_key.length > 200000 ||
      body.review_key.includes('\u0000') || !evidenceIsValid(body.decision, body.evidence)) {
    failure(400, '공유 리뷰와 불만 사유 근거를 확인해 주세요.');
  }
  return json(await rpc(env, 'bibi_review_submit', {
    p_id: body.id, p_actor: actor, p_review_key: body.review_key, p_decision: body.decision, p_evidence: body.evidence,
  }));
}

export async function reviewCorrectionsWorkerRoute(request, env, url, {rpc, bodyJSON, failure, json}) {
  if (request.method !== 'POST') {
    return json({error: '지원하지 않는 검수 분석 요청입니다.'}, 404);
  }
  const body = await bodyJSON(request);
  if (url.pathname === '/api/analysis/worker/training-examples') {
    if (!fields(body, [], ['cursor', 'snapshot'])) failure(400, '학습 자료 페이지 정보를 확인해 주세요.');
    const {cursor, snapshot} = body;
    if (cursor !== undefined || snapshot !== undefined) {
      if (!uuid(cursor) || !fields(snapshot, ['revision', 'generation', 'processed_revision']) ||
          !Object.values(snapshot).every(Number.isSafeInteger) || snapshot.revision < 0 || snapshot.generation < 0 ||
          snapshot.processed_revision < -1 || snapshot.processed_revision > snapshot.revision) {
        failure(400, '학습 자료 페이지 정보를 확인해 주세요.');
      }
    }
    return json(await rpc(env, 'bibi_ai_training_examples', {
      p_cursor: cursor ?? null, p_revision: snapshot?.revision ?? null, p_generation: snapshot?.generation ?? null,
      p_processed_revision: snapshot?.processed_revision ?? null, p_limit: 25,
    }));
  }
  if (url.pathname !== '/api/analysis/worker/corrections') return json({error: '지원하지 않는 검수 분석 요청입니다.'}, 404);
  if (!fields(body, ['run_id'], ['cursor']) || !uuid(body.run_id) || (body.cursor != null && !uuid(body.cursor))) {
    failure(400, '검수 분석 작업 ID와 페이지 정보를 확인해 주세요.');
  }
  return json(await rpc(env, 'bibi_ai_corrections', {p_run_id: body.run_id, p_cursor: body.cursor ?? null, p_limit: 100}));
}
