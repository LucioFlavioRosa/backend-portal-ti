// Etapa 9: 200 pessoas nas telas reais (spec §12), uma requisição a cada 3 s por pessoa.
// ESCRITA = fração das visitas que abre a ficha e salva; é ela que obriga a remontar a base.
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

// Conflito de versão é resposta certa quando duas pessoas salvam o mesmo ativo.
http.setResponseCallback(http.expectedStatuses(200, 409));

const TELAS = [
  ['inicio', '/api/inicio', 5],
  ['ativos', '/api/ativos', 4],
  ['capabilities', '/api/capabilities', 3],
  ['negocio', '/api/tech-for-business', 2],
  ['onde', '/api/tech-for-tech/onde-roda', 1],
  ['risco', '/api/tech-for-tech/risco', 1],
  ['plataformas', '/api/tech-for-tech/plataformas', 1],
  ['padroes', '/api/tech-for-tech/padroes', 1],
  ['avaliacao', '/api/avaliacao', 1],
  ['busca', '/api/busca?q=sistema&limite=8', 3],
];
const ROLETA = TELAS.flatMap(([nome, rota, peso]) => Array(peso).fill([nome, rota]));
const ESCRITA = Number(__ENV.ESCRITA || 0);
const cabecalhos = { Cookie: __ENV.COOKIE };

function ativoQualquer() {
  const n = String(Math.floor(Math.random() * 300) + 1).padStart(12, '0');
  return `00000000-0000-4000-d000-${n}`;
}

function conferir(r) {
  check(r, {
    'status 200': (x) => x.status === 200,
    'status 409': (x) => x.status === 409,
    'status 503': (x) => x.status === 503,
    'sem resposta': (x) => x.status === 0,
  });
}

function editarUmaFicha() {
  const id = ativoQualquer();
  const ficha = http.get(`${__ENV.ALVO}/api/ativos/${id}`, {
    headers: cabecalhos,
    tags: { tela: 'ficha' },
  });
  conferir(ficha);
  sleep(3);
  if (ficha.status !== 200) return;
  const corpo = JSON.stringify({ versao: ficha.json('versao'), cmdb_codigo: `CI${__VU}${__ITER}` });
  const salvou = http.patch(`${__ENV.ALVO}/api/ativos/${id}/paisagem`, corpo, {
    headers: { ...cabecalhos, 'Content-Type': 'application/json', 'X-CSRF-Token': __ENV.CSRF },
    tags: { tela: 'salvar' },
  });
  conferir(salvou);
}

export default function () {
  if (Math.random() < ESCRITA) {
    editarUmaFicha();
  } else {
    const [nome, rota] = ROLETA[Math.floor(Math.random() * ROLETA.length)];
    conferir(http.get(`${__ENV.ALVO}${rota}`, { headers: cabecalhos, tags: { tela: nome } }));
  }
  sleep(3);
}
