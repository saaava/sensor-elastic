import http from "k6/http";
import { check, sleep } from "k6";

const BASE = __ENV.BASE_URL || "http://nginx";

export const options = {
  stages: [
    { duration: "10s", target: 20 },
    { duration: "20s", target: 100 },
    { duration: "30s", target: 200 },
    { duration: "20s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.1"],
    http_req_duration: ["p(95)<2000"],
  },
};

export default function () {
  const r = http.get(`${BASE}/`);
  check(r, { "status 200": (x) => x.status === 200 });

  if (Math.random() < 0.2) {
    http.get(`${BASE}/tambah`);
  }
  sleep(Math.random() * 0.5);
}