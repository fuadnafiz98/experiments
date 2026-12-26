// Count o200k_base tokens in each file given, using the playground's js-tiktoken.
import { readFileSync } from "node:fs";
import { getEncoding } from "js-tiktoken";

const encoder = getEncoding("o200k_base");
for (const file of process.argv.slice(2)) console.log(encoder.encode(readFileSync(file, "utf8")).length);
