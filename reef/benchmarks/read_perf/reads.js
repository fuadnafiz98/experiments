import http from 'k6/http';
import crypto from 'k6/crypto';
import exec from 'k6/execution';
import { Trend, Rate } from 'k6/metrics';

const cases = JSON.parse(open(__ENV.WORK + '/requests.json'));
const groups = ['count', 'ann', 'bm25', 'metadata', 'mixed'];
const times = {}, errors = {};
for (const group of groups) {
  times[group] = new Trend('time_' + group, true);
  errors[group] = new Rate('errors_' + group);
}
export const options = {
  scenarios: {
    reads: { executor: 'constant-arrival-rate', rate: 24, timeUnit: '1s',
             duration: __ENV.DURATION + 's', preAllocatedVUs: 16 },
  },
  summaryTrendStats: ['p(50)', 'p(95)', 'p(99)', 'count'],
  thresholds: { errors_mixed: ['rate==0'], dropped_iterations: ['count==0'] },
};

export default function () {
  const i = exec.scenario.iterationInTest;
  // Rotate through every valid request and replay one contract case every fourth cycle.
  const cycle = Math.floor(i / 4);
  const probe = cycle % 4 === 3;
  const contracts = Math.floor(cycle / 4);
  const position = (cycle - contracts) * 4 + i % 4;
  const paths = cases.length / 4;
  const role = Math.floor(position / paths) % 2;
  const c = probe
    ? cases[(contracts * 4 + i % 4) % cases.length]
    : cases[(position % paths) * 4 + role];
  const headers = { 'Content-Type': 'application/json', 'Accept-Encoding': 'identity' };
  if (!probe) headers['X-Benchmark'] = c.kind;
  if (c.key) headers.Authorization = 'Bearer ' + c.key;
  const res = http.request(c.body === null ? 'GET' : 'POST',
    'http://127.0.0.1:' + __ENV.PORT + c.path, c.body, { headers, redirects: 0 });
  const clean = (res.body || '').replace(/("(?:server_total_ms|query_execution_ms)":)[0-9.eE+-]+/g, '$10');
  const [status, type, retry, hash] = c.expected;
  const failed = res.status !== status || res.headers['Content-Type'] !== type ||
    (res.headers['Retry-After'] || '') !== retry || crypto.sha256(clean, 'hex') !== hash;
  if (failed) console.error(c.kind, c.path, c.role, 'expected', status, 'got', res.status);
  for (const group of [c.kind, 'mixed']) {
    errors[group].add(failed);
    if (!probe) times[group].add(res.timings.duration);
  }
}

export function handleSummary(data) {
  const result = {};
  for (const group of groups) {
    result[group] = { ...data.metrics['time_' + group].values,
                      errors: data.metrics['errors_' + group].values.passes };
  }
  result.dropped = data.metrics.dropped_iterations.values.count;
  return { stdout: JSON.stringify(result) + '\n', [__ENV.WORK + '/summary.json']: JSON.stringify(result) };
}
