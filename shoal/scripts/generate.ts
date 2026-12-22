/** Creates the app database: npm run generate -- [--scale small|full] [--seed 7] */
import { existsSync, rmSync } from "node:fs";
import { parseArgs } from "node:util";
import { databasePath, openDatabase, transaction } from "../apps/web/lib/db";
import { generateCompany, type Scale, scales } from "./company/generate";
import { loadEnvironment } from "./environment";
import { saveCompany } from "./company/save";

loadEnvironment();
const { values } = parseArgs({ options: { scale: { type: "string", default: "small" }, seed: { type: "string", default: "7" } } });
if (!(values.scale in scales)) throw new Error(`--scale must be one of: ${Object.keys(scales).join(", ")}`);
const seed = Number(values.seed);
if (!Number.isInteger(seed)) throw new Error("--seed must be an integer");

const started = performance.now();
const company = generateCompany(seed, values.scale as Scale);
const file = databasePath();
for (const suffix of ["", "-wal", "-shm"]) if (existsSync(file + suffix)) rmSync(file + suffix);
const db = openDatabase(file);
transaction(db, () => saveCompany(db, company));
db.exec("ANALYZE; PRAGMA wal_checkpoint(TRUNCATE);");
db.close();

console.log(`Wrote ${file} in ${((performance.now() - started) / 1000).toFixed(1)} s`);
for (const [name, rows] of Object.entries(company)) console.log(`  ${name}: ${rows.length}`);
