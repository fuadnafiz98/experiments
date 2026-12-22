/** Everyday conversation: varied enough that search has to separate signal from noise. */
import type { Random } from "./random";

const things = [
  "gateway", "river probe", "relay mast", "turbidity head", "level sensor", "charging dock", "site list", "alert page", "export job", "sync worker",
  "login screen", "map view", "report template", "install checklist", "firmware image", "test pond", "cable gland", "solar panel", "data feed",
  "status page", "price sheet", "customer portal", "barometer", "logger", "camera box", "field tablet", "build server", "message queue",
  "chart legend", "photo upload", "search box", "unit test", "mounting plate", "rain gauge", "staging site", "parts order", "training video",
];
const places = [
  "Greywater", "Upper Fenn", "Marsh End", "Kestrel Weir", "Low Holt", "Stonebeck", "Alder Bridge", "Quarry Lake", "Saltmere", "Birch Lock",
  "Northwick", "Cold Spring", "Heron Bend", "Millpond", "Easter Ford", "Rushy Mead", "Teal Harbour", "Otter Sluice",
];
const conditions = ["after the rain", "since this morning", "on two of the units", "for one customer", "when the signal is weak", "on older phones", "after the update", "only on Mondays, apparently", "in the cold", "under load", "at high tide", "with long names", "right after a restart"];
const symptoms = ["is slower than usual", "looks fine again", "shows odd values", "needs another look", "behaves", "is missing a label", "drops off for a minute", "is ready to try", "was mounted upside down", "finally passes", "asks for the same thing twice", "is out of stock", "needs a clean", "works better than I expected"];
const tasks = ["draft a note for the customer", "check the numbers again", "swap the spare one in", "write a test for it", "ask the supplier", "take photos next time", "clean up the labels", "compare it with last spring", "update the wiki", "walk through it with support", "measure it properly", "close the old tickets", "add it to the agenda", "try it on the bench first"];
const times = ["today", "tomorrow", "before lunch", "this week", "after the stand-up", "on Thursday", "when I am back", "early next week", "by the end of the day", "once the van is back"];
const food = ["lentil soup", "cinnamon buns", "dumplings", "plum cake", "sourdough", "ginger biscuits", "pea stew", "apricots from the garden"];
const hobbies = ["the climbing wall", "a pottery class", "the choir", "a night train north", "the allotment", "a chess evening", "a bike repair", "an orchid that refuses to die", "a long walk along the canal", "the school play"];

type Fill = (random: Random) => string;

const workOpeners: Fill[] = [
  r => `The ${r.pick(things)} at ${r.pick(places)} ${r.pick(symptoms)} ${r.pick(conditions)}.`,
  r => `Has anyone looked at the ${r.pick(things)} recently? It ${r.pick(symptoms)} ${r.pick(conditions)}.`,
  r => `I will ${r.pick(tasks)} ${r.pick(times)}. It is about the ${r.pick(things)}.`,
  r => `Quick update from ${r.pick(places)}: ${r.int(2, 14)} units checked, ${r.int(0, 3)} to revisit. The ${r.pick(things)} ${r.pick(symptoms)}.`,
  r => `Could someone ${r.pick(tasks)} ${r.pick(times)}? I am stuck on the ${r.pick(things)}.`,
  r => `Reminder: the ${r.pick(things)} review is ${r.pick(times)}, bring questions.`,
  r => `I compared the ${r.pick(things)} with the ${r.pick(things)} and the difference is about ${r.int(2, 40)} percent.`,
  r => `${r.pick(places)} called. They like the ${r.pick(things)} but the ${r.pick(things)} ${r.pick(symptoms)}.`,
  r => `Ticket ${r.int(1200, 9800)} is mine. The ${r.pick(things)} ${r.pick(symptoms)} ${r.pick(conditions)}.`,
  r => `New photos of the ${r.pick(things)} at ${r.pick(places)} are in the shared folder.`,
  r => `We have ${r.int(3, 60)} of the ${r.pick(things)} left, enough until the next delivery I think.`,
  r => `Tried the ${r.pick(things)} without the ${r.pick(things)}. It ${r.pick(symptoms)}, so that was not it.`,
  r => `Merged the change to the ${r.pick(things)}. Please ${r.pick(tasks)} if you notice anything ${r.pick(conditions)}.`,
  r => `The visit to ${r.pick(places)} moved, we go ${r.pick(times)} instead. Bring the spare ${r.pick(things)}.`,
  r => `Can I get a second pair of eyes on the ${r.pick(things)}? Mostly the part that runs ${r.pick(conditions)}.`,
  r => `Notes from the ${r.pick(places)} call: they want to ${r.pick(tasks)}, and the ${r.pick(things)} ${r.pick(symptoms)}.`,
  r => `The ${r.pick(things)} took ${r.int(3, 55)} minutes ${r.pick(conditions)}, usually it is half of that.`,
  r => `If you borrowed the ${r.pick(things)}, please put it back ${r.pick(times)}.`,
];

const workReplies: Fill[] = [
  r => `I can ${r.pick(tasks)} ${r.pick(times)}.`,
  r => `Same here, the ${r.pick(things)} ${r.pick(symptoms)} ${r.pick(conditions)}.`,
  () => "On it.",
  () => "Thanks, that helps a lot.",
  r => `Did you try it with the other ${r.pick(things)}?`,
  r => `At ${r.pick(places)} we had this too, a restart was enough.`,
  r => `Let me ${r.pick(tasks)} first and then we talk.`,
  () => "Looks good to me.",
  r => `I would rather ${r.pick(tasks)} than guess.`,
  r => `It took me ${r.int(10, 90)} minutes to find, but the ${r.pick(things)} ${r.pick(symptoms)} now.`,
  () => "No idea, sorry. Maybe ask in the other channel?",
  r => `Yes, ${r.pick(times)} works for me.`,
  r => `That explains the ${r.pick(things)}, thanks.`,
  () => "Can you share a screenshot?",
  r => `Only ${r.pick(conditions)}, otherwise it is fine.`,
  r => `The numbers are ${r.int(5, 95)} and ${r.int(5, 95)}, if that is what you were after.`,
  () => "Good catch.",
  r => `I left the ${r.pick(things)} in the van, will bring it ${r.pick(times)}.`,
];

const socialOpeners: Fill[] = [
  r => `There is ${r.pick(food)} in the kitchen, first come first served.`,
  r => `Anyone up for ${r.pick(hobbies)} ${r.pick(times)}?`,
  r => `My weekend was ${r.pick(hobbies)} and far too much ${r.pick(food)}.`,
  r => `Good morning from ${r.pick(places)}, ${r.int(-4, 24)} degrees and no wind.`,
  r => `Does somebody have a recipe for ${r.pick(food)}?`,
  r => `Happy birthday! There will be ${r.pick(food)} ${r.pick(times)}.`,
  () => "The coffee machine is making the noise again.",
  r => `I saw an otter near ${r.pick(places)} on the way in.`,
  r => `Looking for a new home for ${r.pick(hobbies)}, long story.`,
  r => `The bus is ${r.int(10, 40)} minutes late, start without me.`,
  r => `Who left ${r.int(2, 9)} umbrellas at the front desk?`,
  r => `Song of the day suggestions please, ${r.pick(hobbies)} left me uninspired.`,
];

const socialReplies: Fill[] = [
  () => "Count me in!",
  () => "Haha, brilliant.",
  r => `Save me some ${r.pick(food)}.`,
  r => `Cannot, ${r.pick(hobbies)} that evening.`,
  () => "Congratulations!",
  () => "Enjoy!",
  r => `Better than ${r.pick(food)}, I suppose.`,
  () => "Pictures or it did not happen.",
  () => "Welcome back, by the way.",
];

const socialChannels = new Set(["random", "office", "general"]);

export function opener(random: Random, channel: string): string {
  const social = socialChannels.has(channel) && random.chance(channel === "random" ? 0.9 : 0.45);
  return random.pick(social ? socialOpeners : workOpeners)(random);
}

export function reply(random: Random, channel: string): string {
  const social = socialChannels.has(channel) && random.chance(channel === "random" ? 0.9 : 0.45);
  return random.pick(social ? socialReplies : workReplies)(random);
}

/** Threads that mention a decided topic without stating the outcome. */
export const distractorOpeners: ((topic: string, rejected: string) => string)[] = [
  topic => `Where did we write down the outcome on ${topic}? A customer asked and I could not find it.`,
  (topic, rejected) => `Playing devil's advocate on ${topic}: did anyone consider ${rejected}?`,
  topic => `Adding ${topic} to the agenda, there are still a few opinions about it.`,
  (topic, rejected) => `On ${topic}, I heard ${rejected} mentioned at the summit. Curious what you think.`,
  topic => `Reading up on ${topic} for the newcomers' guide, pointers welcome.`,
  (topic, rejected) => `Somebody outside the team assumed ${rejected} for ${topic}. Where do they get that from?`,
];

export const distractorReplies: ((topic: string, rejected: string) => string)[] = [
  () => "We talked about it, search this channel.",
  (_, rejected) => `${rejected[0].toUpperCase()}${rejected.slice(1)} came up before and was not popular.`,
  topic => `There is a longer thread about ${topic} somewhere.`,
  () => "I would not reopen that one without new numbers.",
  () => "Ask whoever posted the outcome, I only remember the arguments.",
  topic => `Happy to go through ${topic} with you in person.`,
];

export const reactions = ["Agreed.", "Works for me.", "Thanks for writing it down.", "Fine by me, we can revisit in a year.", "Noted, I will tell the others.", "Good, that was overdue.", "Understood.", "Makes sense."];

const documentSentences: Fill[] = [
  r => `The ${r.pick(things)} was measured at ${r.pick(places)} and at ${r.pick(places)}, with ${r.int(3, 40)} samples each.`,
  r => `Where the ${r.pick(things)} ${r.pick(symptoms)}, the crew should ${r.pick(tasks)} before leaving the site.`,
  r => `We expect the ${r.pick(things)} to need attention about ${r.int(2, 9)} times a year.`,
  r => `This section describes how the ${r.pick(things)} and the ${r.pick(things)} depend on each other.`,
  r => `During the trial at ${r.pick(places)} the ${r.pick(things)} failed ${r.int(1, 7)} times, mostly ${r.pick(conditions)}.`,
  r => `An alternative is to replace the ${r.pick(things)} entirely, which would cost more and take longer.`,
  r => `The people closest to the ${r.pick(things)} prefer a small change now over a large one next year.`,
  r => `Results differed by ${r.int(2, 30)} percent between ${r.pick(places)} and ${r.pick(places)}, and the reason is not fully understood.`,
  r => `Anyone changing the ${r.pick(things)} should also ${r.pick(tasks)}.`,
  () => "The numbers in this section come from one season and should be read with that in mind.",
  r => `A second visit confirmed that the ${r.pick(things)} ${r.pick(symptoms)} ${r.pick(conditions)}.`,
  () => "Open points are collected at the end of the document so that they do not interrupt the reading.",
];

export function paragraph(random: Random): string {
  return Array.from({ length: random.int(3, 7) }, () => random.pick(documentSentences)(random)).join(" ");
}
