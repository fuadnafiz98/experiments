/** Schemas for requests that change something. None names the person who asks, that is the session's part. */
import { z } from "zod";
import { reactionNames, type RemovalRule } from "./contract";
import { idSchema } from "./requests";

const text = z.string().trim().min(1, "Write something first.").max(8_000);
const version = z.number().int().min(1);
const scope = z.enum(["messages", "threads", "memory", "documents"]);
const days = z.number().int().min(1).max(36_500);

export const editSchema = z.object({ text, version });
export const reactionSchema = z.object({ name: z.enum(reactionNames), on: z.boolean() });
export const pinSchema = z.object({ pinned: z.boolean() });
export const threadChangeSchema = z.union([z.strictObject({ status: z.enum(["open", "resolved"]) }), z.strictObject({ channelId: idSchema })]);
export const channelChangeSchema = z.strictObject({
  name: z.string().trim().regex(/^[a-z0-9][a-z0-9-]{0,39}$/, "A channel name has up to 40 small letters, digits and hyphens.").optional(),
  topic: z.string().trim().max(200).optional(), archived: z.boolean().optional(), retentionDays: days.nullable().optional(),
});
export const replacementSchema = z.object({ text, revision: version });
export const draftDecisionSchema = z.object({ accept: z.boolean(), revision: version });
/** "person" without an id is the person who asks. An administrator can name somebody else. */
const ruleSchema = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("channel"), channelId: idSchema }), z.object({ kind: z.literal("expired"), channelId: idSchema, days }), z.object({ kind: z.literal("person"), ofPersonId: idSchema.optional() }),
]);
export const removalPreviewSchema = ruleSchema;
export const removalSchema = z.object({ rule: ruleSchema, messages: z.number().int().min(0) });
export const ruleOf = (rule: z.infer<typeof ruleSchema>, viewerId: string): RemovalRule => rule.kind === "person" ? { kind: "person", personId: rule.ofPersonId ?? viewerId } : rule;
export const namespaceListSchema = z.object({ prefix: z.string().max(80).optional(), cursor: z.string().max(500).optional(), pageSize: z.coerce.number().int().min(1).max(50).optional() });
export const optionSchema = z.object({
  scope, attribute: z.string().regex(/^[a-z_]{1,40}$/), option: z.enum(["filterable", "fuzzy", "regex", "glob", "search", "language", "stemming", "precision"]), value: z.union([z.boolean(), z.string().max(20)]),
});
export const explainSchema = z.object({ query: z.string().trim().min(1, "Paste a search first.").max(1_000), scope });
export const operationSchema = z.object({ kind: z.enum(["rebuild", "backup", "incremental", "export", "recall", "warm", "retry"]) });
