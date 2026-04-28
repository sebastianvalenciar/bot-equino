/**
 * Prueba de carga con k6 contra POST /webhook (CSV que completa predicción en un mensaje).
 *
 * Pipeline recomendado (Docker / local):
 *   1. python seed.py predicciones data_sample.json
 *   2. python scripts/seed_users.py --prediccion-carga
 *      → copiar la línea export STRESS_HORSE_IDS=...
 *   3. STRESS_HORSE_IDS="<ids del paso 2>" k6 run scripts/stress_test.js
 *
 * ``STRESS_HORSE_IDS`` debe tener exactamente tantos IDs como ``puestos_a_premiar``
 * de la categoría activa (p. ej. 5 IDs separados por coma). Tres valores no bastan.
 */

import exec from "k6/execution";
import http from "k6/http";
import { check } from "k6";

/** IDs de CaballoPrediccion (coma), mismo orden que puestos — obligatorio para persistir filas en prediccion_usuario */
const DEFAULT_IDS = "1,2,3,4,5";

export const options = {
  stages: [
    { duration: "15s", target: 50 },
    { duration: "1s", target: 100 },
    { duration: "1m", target: 100 },
    { duration: "10s", target: 0 },
  ],
  thresholds: {
    http_req_duration: ["p(95)<150", "p(99)<150"],
  },
};

function stressHorseCsv() {
  const raw = (__ENV.STRESS_HORSE_IDS || "").trim();
  return raw.length > 0 ? raw : DEFAULT_IDS;
}

function buildWebhookPayload(fromPhone, bodyText) {
  return {
    entry: [
      {
        changes: [
          {
            value: {
              messages: [
                {
                  from: fromPhone,
                  type: "text",
                  text: { body: bodyText },
                },
              ],
            },
          },
        ],
      },
    ],
  };
}

function phoneForSeedUser(index) {
  const i = index % 1000;
  return `57300${String(i).padStart(7, "0")}`;
}

export default function () {
  const idx = Number(exec.scenario.iterationInTest % 1000);
  const fromPhone = phoneForSeedUser(idx);
  const bodyText = stressHorseCsv();
  const payload = buildWebhookPayload(fromPhone, bodyText);
  const body = JSON.stringify(payload);

  const res = http.post(`${__ENV.BASE_URL || "http://localhost:10000"}/webhook`, body, {
    headers: { "Content-Type": "application/json" },
  });

  check(res, {
    "status es 200": (r) => r.status === 200,
    "http_req_duration < 150ms": (r) => r.timings.duration < 150,
  });
}
