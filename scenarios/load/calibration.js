import http from 'k6/http';
import { Trend, Rate } from 'k6/metrics';

const apiLatency = new Trend('api_latency_ms', true);
const webLatency = new Trend('web_latency_ms', true);
const apiErrors = new Rate('api_error_rate');
const webErrors = new Rate('web_error_rate');

export const options = {
    discardResponseBodies: true,

    scenarios: {
        calibration: {
            executor: 'constant-arrival-rate',
            rate: Number(__ENV.RATE),
            timeUnit: '1s',
            duration: '150s',
            preAllocatedVUs: 120,
            maxVUs: 120,
            gracefulStop: '5s',
        },
    },

    summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
};

export default function () {
    const [api, web] = http.batch([
        ['GET', 'http://127.0.0.1:8082/work?ms=50', null,
            { tags: { name: 'api' }, timeout: '3s' }],
        ['GET', 'http://127.0.0.1:8081/', null,
            { tags: { name: 'web' }, timeout: '3s' }],
    ]);

    apiLatency.add(api.timings.duration);
    webLatency.add(web.timings.duration);

    apiErrors.add(api.status !== 200);
    webErrors.add(web.status !== 200);
}
