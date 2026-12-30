/** Sends orders to the storefront: mostly good ones, with declined cards, unknown products, slow cards and empty orders. */
export async function sendOrders(count: number, pauseMs: number, report?: (line: string) => void): Promise<Record<number, number>> {
  const answers: Record<number, number> = {};
  const items = ["mug", "lamp", "desk"];
  for (let i = 0; i < count; i++) {
    const order = { customer: `customer-${i % 20}`, item: items[i % 3], quantity: 1 + (i % 4), card: "ok" };
    if (i % 10 === 3) order.card = "declined";
    if (i % 25 === 7) order.quantity = 0;
    if (i % 40 === 11) order.item = "unicorn";
    if (i % 20 === 5) order.card = "slow";
    const response = await fetch("http://localhost:3000/checkout", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(order) });
    answers[response.status] = (answers[response.status] ?? 0) + 1;
    report?.(`POST /checkout ${response.status} ${order.customer} ${order.quantity} x ${order.item}, card ${order.card}`);
    await new Promise((done) => setTimeout(done, pauseMs));
  }
  return answers;
}

if (import.meta.main) console.log(await sendOrders(Number(process.argv[2] ?? 300), 200, console.log));
