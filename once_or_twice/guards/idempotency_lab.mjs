// Adapted from the "Using the middleware" example in the idempotency-lab README,
// Copyright (c) 2026 Johan Braga, MIT license. The handler here passes the
// request on to the fake booking desk.
//
//   node idempotency_lab.mjs SOURCE_FOLDER SERVICE_URL default|documented
import { createServer } from "node:http";
import { pathToFileURL } from "node:url";

const [source, service, setup] = process.argv.slice(2);
const from = (file) => import(pathToFileURL(`${source}/src/${file}`));
const { createStore } = await from("core.js");
const { createIdempotency } = await from("middleware.js");

const idempotency = createIdempotency({ store: createStore({ ttlMs: 86_400_000, leaseMs: 30_000 }) });

const book = async (url, body) => {
  const reply = await fetch(service + url, { method: "POST", body: JSON.stringify(body) });
  return reply.json();
};

const server = createServer((req, res) =>
  idempotency(req, res, async () => {
    const body = JSON.parse(req.body);
    try {
      const booking = await book(req.url, body);
      res.statusCode = 201;
      res.end(JSON.stringify(booking));
    } catch (error) {
      if (setup === "default") throw error;
      res.statusCode = 504;
      res.end(JSON.stringify({ error: "The booking desk did not answer. The request may or may not have gone through." }));
    }
  }),
).listen(0, "127.0.0.1", () => console.log(`ready ${server.address().port}`));
