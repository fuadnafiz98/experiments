const express = require("express");
const pino = require("pino");

const log = pino();
const app = express();
const payments = process.env.PAYMENTS_URL ?? "http://localhost:8000";
const products = { mug: 12, lamp: 45, desk: 320 };

app.use(express.json());
app.get("/healthz", (_request, response) => response.json({ status: "ok" }));
app.get("/products", (_request, response) => response.json(products));

app.post("/checkout", async (request, response) => {
  const { customer, item, quantity, card } = request.body;
  if (!(item in products)) {
    log.warn({ customer, item }, "Unknown product");
    return response.status(404).json({ error: "Unknown product" });
  }
  const charge = await fetch(`${payments}/charge`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ customer, amount: products[item] * quantity, quantity, card }),
  });
  if (charge.ok) {
    log.info({ customer, item, quantity }, "Order placed");
    return response.status(201).json(await charge.json());
  }
  if (charge.status === 402) {
    log.warn({ customer, item }, "Card declined");
    return response.status(402).json({ error: "Card declined" });
  }
  log.error({ customer, item, status: charge.status }, "Payment service failed");
  response.status(502).json({ error: "Payment service failed" });
});

app.listen(3000, () => log.info("Storefront is listening"));
