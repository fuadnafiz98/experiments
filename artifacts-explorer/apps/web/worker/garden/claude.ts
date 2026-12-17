import Anthropic from "@anthropic-ai/sdk";
import { formatDoc, parseDoc, type DreamPlan } from "../../shared/garden/memory.ts";

/**
 * Optional: asks Claude to word each new lesson from its evidence. Runs only
 * when ANTHROPIC_API_KEY is set (in .dev.vars); any failure keeps the
 * scripted text, so a dream never depends on the API.
 */
export async function wordLessons(apiKey: string, plan: DreamPlan): Promise<{ plan: DreamPlan; worded: number; error?: string }> {
  const step = plan.steps.find((item) => item.message.startsWith("dream: promote"));
  if (!step) return { plan, worded: 0 };
  const client = new Anthropic({ apiKey });
  let worded = 0;
  let error: string | undefined;
  for (const [path, text] of Object.entries(step.writes)) {
    if (!text) continue;
    try {
      const response = await client.beta.messages.create({
        model: "claude-opus-5-5",
        max_tokens: 2000,
        betas: ["server-side-fallback-2026-07-01"],
        fallbacks: "default",
        output_config: { effort: "low" },
        system:
          "You maintain the memory of coding agents. Rewrite a lesson so a future agent can follow it: one sentence that states the rule, then one sentence that says how to check for the mistake. Plain words, no headings, no lists.",
        messages: [{ role: "user", content: text }],
      });
      if (response.stop_reason === "refusal") continue;
      const rule = response.content.flatMap((block) => (block.type === "text" ? [block.text.trim()] : [])).join(" ");
      if (!rule) continue;
      const { meta, body } = parseDoc(text);
      const [heading, , ...rest] = body.split("\n");
      const evidence = rest.join("\n").slice(rest.join("\n").indexOf("## Evidence"));
      step.writes[path] = formatDoc({ ...meta, "worded-by": "claude-opus-5-5" }, `${heading}\n\n${rule}\n\n${evidence}`);
      worded++;
    } catch (caught) {
      error = caught instanceof Anthropic.APIError ? `Claude API ${caught.status}: ${caught.message}` : String(caught);
      break;
    }
  }
  return { plan, worded, error };
}
