import { defineTool } from "eve/tools";
import { z } from "zod";

const table: Record<string, number> = { oslo: 4, lisbon: 19, tokyo: 13, dhaka: 27 };

export default defineTool({
  description: "Current weather for a city.",
  inputSchema: z.object({ city: z.string() }),
  async execute({ city }) {
    return { city, temperature_c: table[city.toLowerCase()] ?? 20, conditions: "clear" };
  },
});
