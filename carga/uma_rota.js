// Mede a capacidade do contêiner com a meta do spec §12. Não é o teste da etapa 9.
// Com COOKIE, passa pelo caminho de produção: sessão assinada e cache de autorização.
import http from 'k6/http';
import { check, sleep } from 'k6';

export const options = {
  stages: [
    { duration: '1m', target: 200 },
    { duration: '3m', target: 200 },
    { duration: '30s', target: 0 },
  ],
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<800'],
  },
};

const cabecalhos = __ENV.COOKIE ? { Cookie: __ENV.COOKIE } : {};

export default function () {
  const resposta = http.get(`${__ENV.ALVO}/api/eu`, { headers: cabecalhos });
  check(resposta, {
    'status 200': (r) => r.status === 200,
    'status 503': (r) => r.status === 503,
    'sem resposta': (r) => r.status === 0,
  });
  sleep(3);
}
