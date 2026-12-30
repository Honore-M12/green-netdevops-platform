import http from 'k6/http';
import { Gauge } from 'k6/metrics';

const start = new Gauge('profile_start_ms');
const mode = __ENV.PROFILE;
const LOW = 4;
const PEAK = 45;
const common = {
    timeUnit: '1s',
    preAllocatedVUs: 120,
    maxVUs: 120,
    gracefulStop: '5s',
};
const profiles = {
    warmup: {
        ...common, executor: 'constant-arrival-rate', rate: LOW, duration: '10m',
    },
    reference: {
        ...common, executor: 'ramping-arrival-rate', startRate: LOW,
        stages: [
            { duration: '5m', target: PEAK },
            { duration: '5m', target: PEAK },
            { duration: '5m', target: LOW },
            { duration: '10m', target: LOW },
            { duration: '5m', target: PEAK },
        ],
    },
    sudden: {
        ...common, executor: 'ramping-arrival-rate', startRate: LOW,
        stages: [
            { duration: '12m', target: LOW },
            { duration: '1s', target: PEAK },
            { duration: '299s', target: PEAK },
        ],
    },
};
if (!profiles[mode]) throw new Error('Invalid PROFILE');
export const options = {
    discardResponseBodies: true,
    scenarios: { traffic: profiles[mode] },
    summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
};
export function setup() {
    start.add(Date.now());
}
export default function () {
    http.batch([
        ['GET', 'http://127.0.0.1:8082/work?ms=50', null,
            { tags: { name: 'api' }, timeout: '3s', redirects: 0 }],
        ['GET', 'http://127.0.0.1:8081/', null,
            { tags: { name: 'web' }, timeout: '3s', redirects: 0 }],
    ]);
}
