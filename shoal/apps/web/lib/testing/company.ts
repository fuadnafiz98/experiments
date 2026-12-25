import { generateCompany } from "../../../../scripts/company/generate";
import { saveCompany } from "../../../../scripts/company/save";
import { openDatabase, transaction } from "../db";

/** An in-memory app database with the default company. */
export function testDatabase() {
  const company = generateCompany(7, "small");
  const db = openDatabase(":memory:");
  transaction(db, () => saveCompany(db, company));
  return { db, company };
}
