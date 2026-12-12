import http from 'k6/http';
import { check, sleep } from 'k6';

const baseUrl = (__ENV.BASE_URL || 'http://localhost:8000').replace(/\/+$/, '');
const vus = Number(__ENV.VUS || '10');
if (!Number.isInteger(vus) || vus < 1) {
  throw new Error('VUS must be a positive integer');
}

export const options = {
  scenarios: {
    reads: {
      executor: 'constant-vus',
      vus,
      duration: __ENV.DURATION || '30s',
      gracefulStop: '5s',
    },
  },
  discardResponseBodies: true,
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)'],
  thresholds: {
    http_req_failed: ['rate==0'],
    checks: ['rate==1'],
  },
};

export default function () {
  const products = http.get(`${baseUrl}/products`, {
    timeout: '10s', tags: { name: 'GET /products' },
  });
  check(products, { 'GET /products returns 200': (response) => response.status === 200 });

  const version = http.get(`${baseUrl}/version`, {
    timeout: '10s', tags: { name: 'GET /version' },
  });
  check(version, { 'GET /version returns 200': (response) => response.status === 200 });
  sleep(1);
}
