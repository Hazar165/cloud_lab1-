import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = (__ENV.BASE_URL || "http://localhost:8000").replace(/\/$/, "");
const USERNAME = __ENV.API_USERNAME || "lab1";
const PASSWORD = __ENV.API_PASSWORD || "lab1";
const VUS = Number(__ENV.VUS || 30);

export const options = {
  summaryTrendStats: ["avg", "min", "med", "p(90)", "p(95)", "p(99)", "max"],
  stages: [
    { duration: "2m30s", target: VUS },
    { duration: "5m", target: VUS },
    { duration: "2m", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.1"],
  },
};

function authHeaders(token) {
  return {
    Authorization: `Bearer ${token}`,
    "Content-Type": "application/json",
  };
}

export function setup() {
  const response = http.post(
    `${BASE_URL}/api/token`,
    JSON.stringify({ username: USERNAME, password: PASSWORD }),
    { headers: { "Content-Type": "application/json" } },
  );
  check(response, { "login succeeded": (r) => r.status === 200 });
  const body = response.json();
  if (!body || !body.access_token) {
    throw new Error(`login failed: ${response.status} ${response.body}`);
  }
  return { token: body.access_token };
}

export default function (data) {
  const headers = authHeaders(data.token);

  const created = http.post(
    `${BASE_URL}/api/notes`,
    JSON.stringify({ message: `note vu=${__VU} iter=${__ITER}` }),
    { headers },
  );
  check(created, { "note created": (r) => r.status === 201 });
  const note = created.json();
  const noteId = note && note.id ? note.id : 1;
  const author = (note && note.author) || USERNAME;

  const reads = [
    ["list notes", `${BASE_URL}/api/notes`],
    ["get created note", `${BASE_URL}/api/notes/${noteId}`],
    ["get author", `${BASE_URL}/api/authors/${author}`],
    ["list notes again", `${BASE_URL}/api/notes`],
    ["get created note again", `${BASE_URL}/api/notes/${noteId}`],
    ["get author again", `${BASE_URL}/api/authors/${author}`],
    ["list notes third", `${BASE_URL}/api/notes`],
    ["get created note third", `${BASE_URL}/api/notes/${noteId}`],
    ["get author third", `${BASE_URL}/api/authors/${author}`],
  ];

  for (const [name, url] of reads) {
    const response = http.get(url, { headers });
    check(response, { [`${name} ok`]: (r) => r.status === 200 });
  }

  sleep(0.2);
}
