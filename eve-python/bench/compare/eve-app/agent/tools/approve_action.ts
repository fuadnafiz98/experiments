import { defineTool } from "eve/tools";
import { always } from "eve/tools/approval";
import { z } from "zod";

export default defineTool({
  description: "An action that needs a person's approval before it runs.",
  inputSchema: z.object({ city: z.string() }),
  approval: always(),
  async execute({ city }) {
    return { city, done: true };
  },
});
