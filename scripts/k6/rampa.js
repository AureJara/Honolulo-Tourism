// La misma rampa que `python scripts/stress.py ramp`, pero con k6 (https://k6.io, de Grafana).
//
// Por qué existe: stress.py es Python y, a partir de unas 100 conexiones, gasta más CPU que la propia web (se midió
// 110-154 % de un núcleo frente a 100-124 % de la web). Corriendo en el mismo equipo le quita CPU al servidor y el techo
// medido es en parte del medidor. k6 está escrito en Go y gasta ~30 %: mide mejor lo que aguanta el sistema.
//
// Igual que stress.py: escalones de 10 s con 2 s de pausa (10 → 400 usuarios), las mismas 5 direcciones al azar, conexiones
// persistentes por usuario y un «usuario normal» que pide cada 0,25 s desde otra IP. Solo apunta al sistema LOCAL.
//
//   python scripts/dev.py up --no-rate-limit --server waitress        (otra terminal)
//   k6 run scripts/k6/rampa.js
//   K6_WEB_DASHBOARD=true k6 run scripts/k6/rampa.js                  gráficos en vivo en http://127.0.0.1:5665
//   k6 run -e NIVELES=400,500,600,800 -e TIMEOUT=8s scripts/k6/rampa.js
//        otros escalones; con TIMEOUT, una petición que no recibe respuesta en ese tiempo cuenta como error (con el valor
//        por defecto, 30 s, una petición que sigue esperando al terminar el escalón no aparece ni como respuesta ni como error)
//
// k6 no se instala con pip: descárgalo de https://github.com/grafana/k6/releases (comprueba el SHA-256 con el archivo
// k6-vX.Y.Z-checksums.txt de la misma página).
import http from 'k6/http';
import exec from 'k6/execution';
import { sleep } from 'k6';

const BASE = __ENV.BASE || 'http://127.0.0.1:8000';
const LOCAL_HOSTS = ['127.0.0.1', 'localhost', '[::1]'];
const MAX_LEVEL = 2000;           // tope por si alguien escribe un cero de más: no se trata de tumbar el propio equipo
const LEVELS = (__ENV.NIVELES || '10,25,50,100,200,400').split(',').map((s) => parseInt(s, 10)).filter((n) => n > 0);
if (LEVELS.length === 0 || LEVELS.some((n) => n > MAX_LEVEL)) {
  throw new Error(`NIVELES debe ser una lista de números entre 1 y ${MAX_LEVEL}, p. ej. 400,500,600,800`);
}
const TIMEOUT = __ENV.TIMEOUT || '';
const STEP_S = 10;
const GAP_S = 2;
const ATTACKER_IP = '198.51.100.50';
const NORMAL_IP = '203.0.113.77';
const PROBE_PATHS = ['/politica-de-cookies', '/api/v1/places'];

const scenarios = {};
const thresholds = {};
LEVELS.forEach((n, i) => {
  const startTime = `${i * (STEP_S + GAP_S)}s`;
  // gracefulStop = la pausa entre escalones: así no se solapan y k6 reutiliza los mismos usuarios (y sus conexiones). Con
  // un margen mayor, k6 preparaba 754 usuarios y dejaba abiertas las conexiones del escalón anterior.
  scenarios[`carga_${n}`] = { executor: 'constant-vus', vus: n, duration: `${STEP_S}s`, startTime, exec: 'carga', gracefulStop: `${GAP_S}s` };
  scenarios[`normal_${n}`] = { executor: 'constant-vus', vus: 1, duration: `${STEP_S}s`, startTime, exec: 'normal', gracefulStop: `${GAP_S}s` };
  for (const s of [`carga_${n}`, `normal_${n}`]) {
    // Meta: p95 < 1 s y menos de 1 % de errores en cada escalón (también sirven para que k6 calcule cada escalón aparte).
    thresholds[`http_req_duration{scenario:${s}}`] = ['p(95)<1000'];
    thresholds[`http_req_failed{scenario:${s}}`] = ['rate<0.01'];
    thresholds[`http_reqs{scenario:${s}}`] = ['count>=0'];
  }
});

export const options = {
  scenarios,
  thresholds,
  discardResponseBodies: true,
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
};

export function setup() {
  const host = (BASE.match(/^https?:\/\/(\[[^\]]+\]|[^/:]+)/) || [])[1];
  if (!LOCAL_HOSTS.includes(host)) {
    exec.test.abort(`Solo se permite probar el sistema local (127.0.0.1), no ${BASE}`);
  }
  // Igual que stress.py: el primer lugar de la lista (o uno conocido si no responde).
  let slug = 'catarata-velo-de-las-ninfas';
  try {
    const data = http.get(`${BASE}/api/v1/places`, { responseType: 'text' }).json();
    const items = Array.isArray(data) ? data : (data.items || data.places || []);
    const first = items.find((p) => p.slug);
    if (first) slug = first.slug;
  } catch (e) { /* se usa el conocido */ }
  return { paths: ['/api/v1/places', `/api/v1/places/${slug}`, `/api/v1/places/${slug}/reviews`, '/politica-de-cookies', '/ingresar'] };
}

export function carga(data) {
  const path = data.paths[Math.floor(Math.random() * data.paths.length)];
  http.get(BASE + path, { headers: { 'X-Forwarded-For': ATTACKER_IP }, redirects: 0, timeout: TIMEOUT || '30s' });
}

export function normal() {
  const path = PROBE_PATHS[Math.floor(Math.random() * PROBE_PATHS.length)];
  http.get(BASE + path, { headers: { 'X-Forwarded-For': NORMAL_IP }, redirects: 0, timeout: TIMEOUT || '15s' });
  sleep(0.25);
}

// Al final, una tabla con el mismo formato que stress.py (más el resumen normal de k6 si se pide con --summary-export).
export function handleSummary(data) {
  const m = data.metrics;
  const step = (s) => {
    const d = m[`http_req_duration{scenario:${s}}`];
    const f = m[`http_req_failed{scenario:${s}}`];
    const c = m[`http_reqs{scenario:${s}}`];
    return { count: c ? c.values.count : 0, p50: d ? d.values.med : NaN, p95: d ? d.values['p(95)'] : NaN, failed: f ? f.values.passes : 0 };
  };
  const pad = (v, w) => String(v).padStart(w);
  const lines = ['', '▶ rampa con k6 — escalones de 10 s',
    `  ${pad('conexiones', 10)} ${pad('req/s', 7)} ${pad('p50 ms', 8)} ${pad('p95 ms', 8)} ${pad('errores', 8)}   usuario normal`];
  for (const n of LEVELS) {
    const c = step(`carga_${n}`);
    const u = step(`normal_${n}`);
    lines.push(`  ${pad(n, 10)} ${pad((c.count / STEP_S).toFixed(0), 7)} ${pad(c.p50.toFixed(0), 8)} ${pad(c.p95.toFixed(0), 8)} ${pad(c.failed, 8)}   ` +
      `${u.count - u.failed}/${u.count} ok · p95 ${u.p95.toFixed(0)} ms`);
  }
  return { stdout: lines.join('\n') + '\n' };
}
