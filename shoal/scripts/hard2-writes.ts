/** Kind 8: something changes, and the very next search has to know. Nothing waits and nothing is asked twice. */
import { type Corpus, idSet } from "./hard2-corpus";
import type { Draft } from "./hard2-find";
import { exporting, type InventedWords, posting, reading, removing, searching, sending, step } from "./hard2-steps";
import type { Action, ActionScenario, Expect, SearchBody, Step } from "./hard2-types";
import type { Wording } from "./hard2-wording";

const now = (text: string, more: Partial<SearchBody> = {}) => searching(text, { open: true, facets: true, ...more });

/** `leaving` is the person whose messages all go at the end. They do nothing else in the set. */
export function writes(corpus: Corpus, invented: InventedWords, leaving: string, { writes: own, hasSmoke }: Wording): Draft<ActionScenario>[] {
  const drafts: Draft<ActionScenario>[] = [];
  const channel = (name: string) => corpus.channel(name).id;
  const place = (name: string) => channel(own.place(name));
  const say = (sentence: string, word: string) => own.say(sentence).replace("{}", word);
  const admin = corpus.company.people.find(({ isAdmin }) => isAdmin)!.id;
  const pool = corpus.outsiders().filter(id => id !== leaving);
  const people = (count: number) => corpus.random.sample(pool, count);
  const add = (title: string, as: string, pass: string, actions: Action[], cleanup: Step[], more: Partial<Draft<ActionScenario>> = {}) =>
    drafts.push({ kind: "write path", form: "actions", title, asker: corpus.asker(as), pass, actions, cleanup, ...more });
  const edit = (name: string, as: string, saved: string, text: string, version: number, status = 200): Step => step(name, as, sending("PATCH", `/api/messages/${saved}`, { text, version }), { status });
  /** `beside` are the counts of the field that the search chooses a value of. They ignore that choice, so what is elsewhere stands there. */
  const gone = (name: string, as: string, word: string, more: Partial<SearchBody> = {}, beside?: Expect["facets"]) => step(name, as, now(word, more), { none: true, ...(beside ? { facets: beside } : {}) });
  const without = (counts: Record<string, number>, value: string) => Object.fromEntries(Object.entries(counts).filter(([key]) => key !== value));

  { const [a, b] = people(2) as [string, string];
    const word = invented.next();
    add("Post", a, "The first search after the answer has the message, for the author and for others, in every mode.", [
      posting("post", a, place("general"), say("The {} arrived this morning.", word), "$post"),
      step("author", a, now(word), { exactlySaved: ["$post"], total: 1 }), step("somebody else, hybrid", b, now(word, { mode: "hybrid" }), { first: ["$post"] }), step("by person and channel", b, now(`from:"${corpus.person(a).name}" in:${own.place("general")} "${word}"`), { exactlySaved: ["$post"], total: 1 }),
      step("export", b, exporting(word, "json", { open: true }), { exactlySaved: ["$post"], rows: 1 }),
    ], removing(a, "$post")); }

  { const [member] = corpus.channel("project-heron").memberIds as [string];
    const other = corpus.channel("project-heron").memberIds[1]!;
    const [outside] = people(1) as [string];
    const word = invented.next();
    add("Post into a private channel", member, "Members find it at once. For everybody else there is no result and no count.", [
      posting("post", member, channel("project-heron"), say("Bring the {} to the next flight.", word), "$post"), step("another member", other, now(word), { exactlySaved: ["$post"], total: 1 }),
      gone("outsider", outside, word), gone("administrator", admin, word), step("outsider opens it", outside, reading("/api/messages/$post"), { status: 404 }),
    ], removing(member, "$post")); }

  { const [a, b] = people(2) as [string, string];
    const [first, second] = [invented.next(), invented.next()];
    add("Edit", a, "The new word is found and the old one is not, at once.", [
      posting("post", a, place("office"), say("We store the {} in the cellar.", first), "$post"), step("old word", b, now(first), { exactlySaved: ["$post"] }), edit("edit", a, "$post", say("We store the {} in the cellar.", second), 1),
      step("new word", b, now(second), { exactlySaved: ["$post"], total: 1 }), gone("old word again", b, first), step("list with the new text", b, now(`from:"${corpus.person(a).name}" "${say("{} in the cellar", second)}"`, { sort: "newest" }), { exactlySaved: ["$post"] }),
    ], removing(a, "$post")); }

  { const [a, b] = people(2) as [string, string];
    const [first, second, third] = [invented.next(), invented.next(), invented.next()];
    add("Two windows edit one message, one after the other", a, "The edit that started from the old version is refused with 409, and no search ever finds its text.", [
      posting("post", a, place("design"), say("Colour of the {} is open.", first), "$post"), edit("first window", a, "$post", say("Colour of the {} is open.", second), 1), edit("second window", a, "$post", say("Colour of the {} is open.", third), 1, 409),
      step("winner", b, now(second), { exactlySaved: ["$post"], total: 1 }), gone("loser", b, third), gone("original", b, first), step("version", a, reading("/api/messages/$post"), { status: 200, values: { "message.state.version": 2 } }),
      edit("second window looks again", a, "$post", say("Colour of the {} is open.", third), 2), step("then it is found", b, now(third), { exactlySaved: ["$post"], total: 1 }), gone("and the winner is replaced", b, second),
    ], removing(a, "$post")); }

  { const [a, b] = people(2) as [string, string];
    const [first, ...others] = [invented.next(), invented.next(), invented.next(), invented.next()] as [string, string, string, string];
    add("Three edits at the same moment", a, "One edit wins, the others get 409. The search finds the text of the winner and never that of the others.", [
      posting("post", a, place("qa"), say("The {} test is red.", first), "$post"), { name: "three edits", statuses: [200, 409, 409], race: others.map((word, index) => edit(`edit ${index + 1}`, a, "$post", say("The {} test is red.", word), 1)) },
      step("winner", b, now("\"$winner.text\""), { exactlySaved: ["$post"], total: 1 }), step("first loser", b, now("\"$loser1.text\""), { none: true }), step("second loser", b, now("\"$loser2.text\""), { none: true }), gone("original", b, first),
    ], removing(a, "$post")); }

  { const [a, b] = people(2) as [string, string];
    const word = invented.next();
    add("Delete", a, "The message is gone from search, counts, export and its own address at once. A second delete changes nothing.", [
      posting("post", a, place("random"), say("Lost: one {}, blue.", word), "$post"), step("there", b, now(word), { exactlySaved: ["$post"], total: 1 }), step("delete", a, sending("DELETE", "/api/messages/$post"), { status: 200 }),
      gone("search", b, word), gone("hybrid", b, word, { mode: "hybrid" }), step("export", b, exporting(word, "json", { open: true }), { rows: 0 }), step("address", b, reading("/api/messages/$post"), { status: 404 }), step("delete again", a, sending("DELETE", "/api/messages/$post"), { status: 404 }),
    ], []); }

  { const [a, b, c] = people(3) as [string, string, string];
    const [question, reply] = [invented.next(), invented.next()];
    add("Delete the first message of a thread", a, "The reply stays and is found, the words of the first message are not, neither as a message nor as a thread.", [
      posting("post", a, place("hardware"), say("Does anybody have a {} left?", question), "$post"), posting("reply", b, place("hardware"), say("Two, beside the {}.", reply), "$reply", "$post"),
      step("thread", c, now(question, { scope: "threads" }), { exactlySaved: ["$post"] }), step("delete", a, sending("DELETE", "/api/messages/$post"), { status: 200 }), gone("first message", c, question), gone("thread by its words", c, question, { scope: "threads" }), step("reply", c, now(reply), { exactlySaved: ["$reply"], total: 1 }),
    ], removing(b, "$reply")); }

  { const [a, b, c] = people(3) as [string, string, string];
    const word = invented.next();
    add("Replies and one result for each thread", a, "Each reply is in the next search, and the number of threads does not grow with it.", [
      posting("post", a, place("field-ops"), say("The {} is stuck.", word), "$post"), posting("reply", b, place("field-ops"), say("Turn the {} to the left.", word), "$one", "$post"), step("two in one thread", c, now(word, { onePerThread: true }), { total: 2, threads: 1 }),
      posting("second reply", c, place("field-ops"), say("Oil the {} first.", word), "$two", "$post"), step("three in one thread", a, now(word, { onePerThread: true }), { total: 3, threads: 1 }), step("newest first", a, now(word, { sort: "newest" }), { sequence: ["$two", "$one", "$post"] }),
      step("inside the thread", b, now(own.say("oil"), { threadId: "$post" }), { exactlySaved: ["$two"] }),
    ], [...removing(c, "$two"), ...removing(b, "$one"), ...removing(a, "$post")]); }

  { const [a, b, c] = people(3) as [string, string, string];
    const word = invented.next();
    add("Move a thread to another channel", a, "The whole thread is found in the new channel and nothing of it in the old one, at once.", [
      posting("post", a, place("web-app"), say("Who knows the {}?", word), "$post"), posting("reply", b, place("web-app"), say("The {} is from the old portal.", word), "$reply", "$post"), step("before", c, now(`in:${own.place("web-app")} ${word}`), { exactlySaved: ["$post", "$reply"], total: 2 }),
      step("move", a, sending("PATCH", "/api/threads/$post", { channelId: place("customer-feedback") }), { status: 200 }), step("new channel", c, now(`in:${own.place("customer-feedback")} ${word}`), { exactlySaved: ["$post", "$reply"], total: 2 }), gone("old channel", c, `in:${own.place("web-app")} ${word}`, {}, { channel: { [place("customer-feedback")]: 2 } }),
      step("thread in the new channel", c, now(word, { scope: "threads", channelIds: [place("customer-feedback")] }), { exactlySaved: ["$post"] }),
    ], [...removing(b, "$reply"), ...removing(a, "$post")]); }

  { const [a, b] = people(2) as [string, string];
    const word = invented.next();
    const insider = corpus.channel("leadership").memberIds.find(id => id !== admin)!;
    add("An administrator moves a thread out of sight", a, "After the move only members of the private channel find it, and the author gets the same 404 as for something that does not exist.", [
      posting("post", a, place("general"), say("By mistake: the {} contract is up.", word), "$post"), posting("reply", b, place("general"), say("Better not discuss the {} here.", word), "$reply", "$post"), step("open for all", b, now(word), { exactlySaved: ["$post", "$reply"], total: 2 }),
      step("move", admin, sending("PATCH", "/api/threads/$post", { channelId: channel("leadership") }), { status: 200 }), gone("author searches", a, word), gone("threads", b, word, { scope: "threads" }),
      step("author opens it", a, reading("/api/threads/$post"), { status: 404 }), step("something missing", a, reading("/api/threads/m99999999"), { status: 404, sameAs: { step: "author opens it" } }), step("a member finds it", insider, now(`in:leadership ${word}`), { exactlySaved: ["$post", "$reply"], total: 2 }),
    ], removing(admin, "$reply", "$post")); }

  { const [a] = people(1) as [string];
    const [word, late] = [invented.next(), invented.next()];
    const home = channel(own.archive.channel);
    const before = corpus.counts(a, "messages", [home]).total;
    const guide = corpus.document(own.archive.document);
    const said = corpus.decision(own.archive.topic);
    const { phrase } = own.archive;
    add("Archive a channel and restore it", admin, "An archived channel is out of every search at once and takes no posts. Restored, it is complete again.", [
      step("before", a, searching(`in:${own.archive.channel}`, { facets: true, sort: "newest" }), { total: before }), step("a decision in it", a, searching(`"${phrase}"`), { exactly: idSet([said.id]) }), step("archive", admin, sending("PATCH", `/api/channels/${home}`, { archived: true }), { status: 200 }),
      step("message", a, searching(`"${phrase}"`, { facets: true }), { none: true }), step("record", a, searching(`"${phrase}"`, { scope: "memory", facets: true }), { none: true }), step("document", a, searching(guide.title, { scope: "documents" }), { absent: [guide.id] }), step("count", a, searching(`in:${own.archive.channel}`, { facets: true, sort: "newest" }), { none: true }),
      step("post into it", a, sending("POST", `/api/channels/${home}/messages`, { text: say("Is the {} still on?", late) }), { status: 409 }), gone("the refused text", a, late),
      step("restore", admin, sending("PATCH", `/api/channels/${home}`, { archived: false }), { status: 200 }), step("all back", a, searching(`in:${own.archive.channel}`, { facets: true, sort: "newest" }), { total: before }), step("message back", a, searching(`"${phrase}"`), { exactly: idSet([said.id]) }), step("document back", a, searching(guide.title, { scope: "documents" }), { first: [guide.id] }),
      posting("post again", a, home, say("The {} is on.", word), "$post"), step("found", a, now(word), { exactlySaved: ["$post"], total: 1 }),
    ], [step("restore", admin, sending("PATCH", `/api/channels/${home}`, { archived: false }), {}), ...removing(a, "$post")]); }

  { const [a] = people(1) as [string];
    const found = corpus.messages(a, { channel: own.rename.channel, phrase: own.rename.phrase });
    add("Rename a channel", admin, "in: knows the new name at once and the old one no more. The results are the same.", [
      step("before", a, searching(`in:${own.rename.channel} "${own.rename.phrase}"`, { limit: 100 }), { exactly: idSet(found.map(({ id }) => id)) }), step("rename", admin, sending("PATCH", `/api/channels/${channel(own.rename.channel)}`, { name: own.rename.to }), { status: 200 }),
      step("new name", a, searching(`in:${own.rename.to} "${own.rename.phrase}"`, { limit: 100 }), { exactly: idSet(found.map(({ id }) => id)) }), step("old name", a, searching(`in:${own.rename.channel} "${own.rename.phrase}"`, { facets: true }), { none: true, notice: own.rename.channel }),
    ], [step("rename back", admin, sending("PATCH", `/api/channels/${channel(own.rename.channel)}`, { name: own.rename.channel }), {})]); }

  { const [a, b, c] = people(3) as [string, string, string];
    const old = corpus.decision(own.replace.topic);
    const [word, late] = [invented.next(), invented.next()];
    add("Replace a decision, twice from the same page", a, "The first replacement is in the memory at once. The second started from the replaced one, gets 409 and is found nowhere. Without the replacement the old decision holds again.", [
      step("before", c, searching(own.replace.find, { scope: "memory" }), { first: [`r-${old.id}`] }), step("first", a, sending("POST", `/api/memory/r-${old.id}/replacement`, { text: own.replace.first(word), revision: 1 }), { status: 200 }, { save: "$new" }),
      step("second", b, sending("POST", `/api/memory/r-${old.id}/replacement`, { text: own.replace.second(late), revision: 1 }), { status: 409 }),
      step("new one", c, now(word, { scope: "memory" }), { exactlySaved: ["r-$new"], total: 1 }), gone("refused one", c, late, { scope: "memory" }), gone("refused message", c, late), step("remove the new one", a, sending("DELETE", "/api/messages/$new"), { status: 200 }), gone("gone from the memory", c, word, { scope: "memory" }),
      step("the old one is a decision again", c, reading(`/api/memory?status=resolved&q=${encodeURIComponent(`"${own.replace.listed}"`)}`), { first: [`r-${old.id}`] }),
    ], removing(a, "$new")); }

  { const [a, b] = people(2) as [string, string];
    const word = invented.next();
    add("A message becomes a decision and stops being one", a, "The record is in the memory with the message, and leaves it with the edit.", [
      posting("post", a, place("analytics"), say("Decision: every {} gets a number.", word), "$post"), step("record", b, now(word, { scope: "memory" }), { exactlySaved: ["r-$post"], total: 1 }), step("as a kind of message", b, now(word, { kinds: ["decision"] }), { exactlySaved: ["$post"] }),
      edit("edit", a, "$post", say("Maybe every {} gets a number.", word), 1), gone("no record", b, word, { scope: "memory" }), gone("no decision", b, word, { kinds: ["decision"] }, { kind: { message: 1 } }), step("still a message", b, now(word), { exactlySaved: ["$post"], total: 1 }),
    ], removing(a, "$post")); }

  { const [a, b, c] = people(3) as [string, string, string];
    const word = invented.next();
    add("Resolve a thread and open it again", a, "The filter for the state of a thread follows each change at once.", [
      posting("post", a, place("infrastructure"), say("The {} beeps at night.", word), "$post"), posting("reply", b, place("infrastructure"), own.say("I will have a look."), "$reply", "$post"), step("open", c, now(word, { scope: "threads", kinds: ["open"] }), { exactlySaved: ["$post"], total: 1 }),
      step("resolve", a, sending("PATCH", "/api/threads/$post", { status: "resolved" }), { status: 200 }), gone("not open", c, word, { scope: "threads", kinds: ["open"] }, { kind: { resolved: 1 } }), step("resolved", c, now(word, { scope: "threads", kinds: ["resolved"] }), { exactlySaved: ["$post"], total: 1 }),
      step("open again", a, sending("PATCH", "/api/threads/$post", { status: "open" }), { status: 200 }), step("open once more", c, now(word, { scope: "threads", kinds: ["open"] }), { exactlySaved: ["$post"], total: 1 }),
    ], [...removing(b, "$reply"), ...removing(a, "$post")]); }

  { const crowd = people(5);
    const [reader] = people(1) as [string];
    const word = invented.next();
    const saved = crowd.map((_, index) => `$post${index + 1}`);
    add("Five people post at the same moment", reader, "The next search has all five.", [
      { name: "five posts", together: crowd.map((as, index) => ({ as, does: "post" as const, steps: [posting(`post ${index + 1}`, as, place("releases"), say(`Vote ${index + 1} for {}.`, word), saved[index]!)] })) }, step("all", reader, now(word), { exactlySaved: saved, total: 5 }), step("by person", reader, now(`from:"${corpus.person(crowd[2]!).name}" ${word}`), { exactlySaved: [saved[2]!], total: 1 }),
    ], crowd.flatMap((as, index) => removing(as, saved[index]!))); }

  { const [a] = people(1) as [string];
    const { name } = corpus.person(leaving);
    const all = corpus.company.messages.filter(({ authorId }) => authorId === leaving).length;
    const visible = corpus.messages(a, { author: leaving }).length;
    const rest = corpus.counts(a, "messages").total - visible;
    const rule = { kind: "person" };
    add("A person removes everything they wrote", leaving, "A removal with a wrong count is refused and removes nothing. With the right count nothing of the person is found afterwards, and nothing of others is missing.", [
      step("before", a, searching(`from:"${name}"`, { facets: true, sort: "newest" }), { total: visible }), step("preview", leaving, sending("POST", "/api/removals/preview", rule), { status: 200, amounts: corpus.removalOf(leaving) }), step("wrong count", leaving, sending("POST", "/api/removals", { rule, messages: all - 1 }), { status: 409 }),
      step("nothing is missing", a, searching(`from:"${name}"`, { facets: true, sort: "newest" }), { total: visible }), step("remove", leaving, sending("POST", "/api/removals", { rule, messages: all }), { status: 200, values: { messages: all } }), step("nothing left", a, searching(`from:"${name}"`, { facets: true, sort: "newest" }), { none: true, facets: { author: without(corpus.counts(a, "messages").author, leaving) } }),
      step("nothing left with a word", a, searching(`from:"${name}" ${own.say("gateway")}`, { mode: "hybrid" }), { none: true }), step("everybody else", a, searching("", { facets: true, sort: "newest" }), { total: rest }),
    ], [], { destructive: true }); }

  if (!hasSmoke) return drafts;
  { const [a, b] = people(2) as [string, string];
    const [first, second] = [invented.next(), invented.next()];
    add("Post, edit from an old version, delete", a, "Each search knows the change before it.", [
      posting("post", a, channel("announcements"), `The ${first} opens on Monday.`, "$post"), step("found", b, now(first), { exactlySaved: ["$post"], total: 1 }), edit("edit", a, "$post", `The ${second} opens on Monday.`, 1), edit("edit from the old version", a, "$post", "Something else.", 1, 409),
      step("new word", b, now(second), { exactlySaved: ["$post"] }), step("delete", a, sending("DELETE", "/api/messages/$post"), { status: 200 }), gone("gone", b, second),
    ], [], { smoke: true }); }

  { const [a, b, c] = people(3) as [string, string, string];
    const [first, second, third, fourth] = [invented.next(), invented.next(), invented.next(), invented.next()] as [string, string, string, string];
    const old = corpus.decision("test environment data");
    const home = channel("marketing");
    const inHome = corpus.counts(c, "messages", [home]).total;
    const own = corpus.company.messages.filter(({ authorId }) => authorId === c).length;
    add("One of everything that changes something", a, "Each kind of change is known to the next search.", [
      posting("post", a, home, `The ${first} is loud.`, "$post"), posting("reply", b, home, `Put felt, "thick, grey", under the ${first}.`, "$reply", "$post"), step("one per thread", c, now(first, { onePerThread: true }), { total: 2, threads: 1 }), step("inside the thread", c, now("felt", { threadId: "$post" }), { exactlySaved: ["$reply"] }),
      step("csv", c, exporting(first, "csv", { open: true }), { exactlySaved: ["$post", "$reply"], rows: 2, truncated: false, cell: { row: "$reply", column: "text", value: `Put felt, "thick, grey", under the ${first}.` } }),
      { name: "two edits", statuses: [200, 409], race: [edit("edit 1", a, "$post", `The ${second} is loud.`, 1), edit("edit 2", a, "$post", `The ${third} is loud.`, 1)] }, step("winner", c, now("\"$winner.text\""), { exactlySaved: ["$post"], total: 1 }), step("loser", c, now("\"$loser1.text\""), { none: true }), step("version", a, reading("/api/messages/$post"), { status: 200, values: { "message.state.version": 2 } }),
      step("resolve", a, sending("PATCH", "/api/threads/$post", { status: "resolved" }), { status: 200 }), step("resolved", c, now(first, { scope: "threads", kinds: ["resolved"] }), { none: true }), step("resolved, by its new text", c, now("is loud", { scope: "threads", kinds: ["resolved"], channelIds: [home] }), { exactlySaved: ["$post"] }),
      step("move", a, sending("PATCH", "/api/threads/$post", { channelId: channel("sales") }), { status: 200 }), step("moved", c, now(`in:sales ${first}`), { exactlySaved: ["$reply"], total: 1 }), gone("not in the old channel", c, `in:marketing ${first}`, {}, { channel: { [channel("sales")]: 1 } }),
      step("out of sight", admin, sending("PATCH", "/api/threads/$post", { channelId: channel("leadership") }), { status: 200 }), gone("out of sight for the author", b, first), step("the author opens it", a, reading("/api/threads/$post"), { status: 404 }),
      step("archive", admin, sending("PATCH", `/api/channels/${home}`, { archived: true, topic: "Closed for now" }), { status: 200 }), step("archived", c, searching("in:marketing", { facets: true, sort: "newest" }), { none: true }), step("post into it", b, sending("POST", `/api/channels/${home}/messages`, { text: "Good morning" }), { status: 409 }),
      step("restore", admin, sending("PATCH", `/api/channels/${home}`, { archived: false }), { status: 200 }), step("restored", c, searching("in:marketing", { facets: true, sort: "newest" }), { total: inHome }),
      step("replace", a, sending("POST", `/api/memory/r-${old.id}/replacement`, { text: `Decision: staging gets the ${fourth}.`, revision: 1 }), { status: 200 }, { save: "$new" }), step("replace the old one again", b, sending("POST", `/api/memory/r-${old.id}/replacement`, { text: "Decision: no.", revision: 1 }), { status: 409 }), step("record", c, now(fourth, { scope: "memory" }), { exactlySaved: ["r-$new"], total: 1 }),
      step("removal, counted", c, sending("POST", "/api/removals/preview", { kind: "person" }), { status: 200, amounts: corpus.removalOf(c) }), step("removal with a wrong count", c, sending("POST", "/api/removals", { rule: { kind: "person" }, messages: own - 1 }), { status: 409 }),
    ], [...removing(admin, "$reply", "$post"), ...removing(a, "$new"), step("restore", admin, sending("PATCH", `/api/channels/${home}`, { archived: false }), {})], { smoke: true }); }

  return drafts;
}
