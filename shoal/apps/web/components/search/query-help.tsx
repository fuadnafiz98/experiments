"use client";

import { InputGroupButton } from "@workspace/ui/components/input-group";
import { CircleHelpIcon } from "@workspace/ui/components/icons";
import { Popover, PopoverContent, PopoverDescription, PopoverHeader, PopoverTitle, PopoverTrigger } from "@workspace/ui/components/popover";

const rows: [typed: string, meaning: string][] = [
  ["\"alert page\"", "these words next to each other"],
  ["calib*", "words that begin like this"],
  ["+pump +valve", "all of these words"],
  ["red|blue", "one of these words"],
  ["-pump -\"alert page\"", "none of these words or phrases"],
  ["from:name", "written by a person, or by you with from:me"],
  ["in:support", "in a channel"],
  ["after:2025-03", "later than a day, month or year"],
  ["before:2025", "earlier than a day, month or year"],
  ["has:document", "messages that share a document"],
  ["ABC-1234", "ticket numbers, file names and error codes, exactly as typed"],
  ["deploy-*.yaml", "names with any text at the star"],
];

export function QueryHelp() {
  return (
    <Popover>
      <PopoverTrigger render={<InputGroupButton size="icon-xs" aria-label="How to search precisely" />}><CircleHelpIcon /></PopoverTrigger>
      <PopoverContent align="end" className="w-96 max-w-[calc(100vw-2rem)]">
        <PopoverHeader>
          <PopoverTitle>Search precisely</PopoverTitle>
          <PopoverDescription>Results meet all of these conditions. Other words decide the order.</PopoverDescription>
        </PopoverHeader>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
          {rows.map(([typed, meaning]) => (
            <div key={typed} className="contents">
              <dt className="font-mono text-xs leading-5 whitespace-nowrap">{typed}</dt>
              <dd className="text-muted-foreground">{meaning}</dd>
            </div>
          ))}
        </dl>
      </PopoverContent>
    </Popover>
  );
}
