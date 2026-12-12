import { appendFileSync } from "node:fs";
import { defineTool } from "eve/tools";
import { z } from "zod";

// A tool that takes 2 s, for crash tests. Each run of its body appends a line
// to BENCH_TOOL_LOG, so a test can count how often a call ran.
export default defineTool({
  description: "A slow lookup that takes two seconds.",
  inputSchema: z.object({ city: z.string() }),
  async execute({ city }, ctx) {
    const log = process.env.BENCH_TOOL_LOG;
    if (log) appendFileSync(log, `${JSON.stringify({ callId: ctx.callId, phase: "start", at: Date.now() })}\n`);
    await new Promise((resolve) => setTimeout(resolve, 2000));
    if (log) appendFileSync(log, `${JSON.stringify({ callId: ctx.callId, phase: "end", at: Date.now() })}\n`);
    return { city, found: true };
  },
});
