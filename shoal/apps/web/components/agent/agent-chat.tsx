"use client";

import { useChat, type Chat } from "@ai-sdk/react";
import { useState } from "react";
import { Alert, AlertDescription } from "@workspace/ui/components/alert";
import { Bubble, BubbleContent } from "@workspace/ui/components/bubble";
import { Button } from "@workspace/ui/components/button";
import { ArrowRightIcon, ArrowUpIcon, BotIcon, PlusIcon, XIcon } from "@workspace/ui/components/icons";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupTextarea } from "@workspace/ui/components/input-group";
import { Item, ItemContent, ItemGroup, ItemTitle } from "@workspace/ui/components/item";
import { Message, MessageContent } from "@workspace/ui/components/message";
import { MessageScroller, MessageScrollerButton, MessageScrollerContent, MessageScrollerItem, MessageScrollerProvider, MessageScrollerViewport } from "@workspace/ui/components/message-scroller";
import { Spinner } from "@workspace/ui/components/spinner";
import { Trace, TraceIcon, TraceLine, TraceTitle } from "@workspace/ui/components/trace";
import type { AgentMessage } from "../../lib/agent";
import type { Channel } from "../../lib/contract";
import { channelLabel } from "../channel-name";
import { EmptyState, ErrorState, LoadingRows } from "../states";
import { useWorkspace } from "../workspace-provider";
import { AgentAnswerView } from "./agent-answer";
import { AgentMode } from "./agent-mode";
import { conversationFor } from "./conversation";

const workspaceQuestions = [
  "Who owns the billing service now?",
  "What is the public API rate limit, and why did it change?",
  "Which questions are still open?",
  "What ideas have people suggested this year?",
];
const channelQuestions = ["What was decided here recently?", "Which questions are still open?", "What problems came up, and how were they solved?"];

export function AgentChat({ channel }: { channel?: Channel }) {
  const { session, error, reload } = useWorkspace();
  if (error) return <ErrorState title="Shoal did not load" message={error} onRetry={reload} />;
  if (!session) return <div className="p-4"><LoadingRows rows={4} label="Loading the agent" /></div>;
  // Even the name of the channel would go to the provider with the question.
  if (channel && channel.kind !== "public" && !session.agentReadsPrivate) {
    return <EmptyState icon={BotIcon} title="The agent does not read this channel" description="Its answers come from a model provider, and text of private channels and direct messages is not sent there." />;
  }
  const chat = conversationFor(session.viewer.id, channel);
  return <Conversation key={chat.id} chat={chat} channel={channel} />;
}

function Conversation({ chat, channel }: { chat: Chat<AgentMessage>; channel?: Channel }) {
  const publicOnly = useWorkspace().session?.agentReadsPrivate === false;
  const { messages, sendMessage, setMessages, status, stop, error, regenerate, clearError } = useChat({ chat, throttle: 50 });
  const [text, setText] = useState("");
  const busy = status === "submitted" || status === "streaming";
  const last = messages.at(-1);
  const answer = messages.flatMap((message) => message.parts).findLast((part) => part.type === "data-answer")?.data;

  function ask(question: string) {
    if (!question.trim() || busy) return;
    setText("");
    clearError();
    void sendMessage({ text: question.trim() });
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {!messages.length ? <Starters channel={channel} onAsk={ask} /> : (
        <MessageScrollerProvider autoScroll defaultScrollPosition="end">
          <MessageScroller className="flex-1">
            <MessageScrollerViewport aria-label="Conversation with the agent" tabIndex={0}>
              <MessageScrollerContent className="mx-auto w-full max-w-3xl px-4 py-6">
                {messages.map((message) => (
                  <MessageScrollerItem key={message.id} messageId={message.id} scrollAnchor={message.role === "user"}>
                    <Message align={message.role === "user" ? "end" : "start"}>
                      <MessageContent>
                        {message.role === "user"
                          ? <Bubble variant="secondary"><BubbleContent className="whitespace-pre-wrap">{message.parts.map((part) => part.type === "text" ? part.text : "").join("")}</BubbleContent></Bubble>
                          : <AgentAnswerView message={message} streaming={busy && message === last} />}
                      </MessageContent>
                    </Message>
                  </MessageScrollerItem>
                ))}
                {status === "submitted" && <Trace><TraceLine status="running"><TraceIcon><Spinner /></TraceIcon><TraceTitle>Searching the workspace</TraceTitle></TraceLine></Trace>}
                {error && (
                  <Alert variant="destructive">
                    <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
                      <span className="wrap-anywhere">The agent could not answer. {error.message}</span>
                      <Button size="sm" variant="outline" className="text-foreground" onClick={() => void regenerate()}>Try again</Button>
                    </AlertDescription>
                  </Alert>
                )}
              </MessageScrollerContent>
            </MessageScrollerViewport>
            <MessageScrollerButton aria-label="Scroll to the latest answer" />
          </MessageScroller>
        </MessageScrollerProvider>
      )}
      <form className="mx-auto w-full max-w-3xl shrink-0 px-3 pb-3 sm:px-4" onSubmit={(event) => { event.preventDefault(); ask(text); }}>
        <InputGroup className="items-end">
          <InputGroupTextarea
            aria-label="Ask the agent" placeholder={channel ? `Ask about ${channelLabel(channel)}` : "Ask about decisions, problems or people"}
            rows={1} className="max-h-40 min-h-9 min-w-0 overflow-y-auto" value={text} maxLength={1800}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
              event.preventDefault();
              ask(text);
            }}
          />
          <InputGroupAddon align="inline-end" className="py-1">
            {busy
              ? <InputGroupButton size="icon-sm" variant="default" aria-label="Stop answering" onClick={() => void stop()}><XIcon /></InputGroupButton>
              : <InputGroupButton type="submit" size="icon-sm" variant="default" disabled={!text.trim()} aria-label="Ask"><ArrowUpIcon /></InputGroupButton>}
          </InputGroupAddon>
        </InputGroup>
        {publicOnly && <p className="mt-2 text-xs text-muted-foreground">Answers come from public channels only. Private channels and direct messages are not sent to the model provider.</p>}
        <div className="mt-2 flex h-6 items-center justify-between gap-2">
          <AgentMode answer={answer} />
          {messages.length > 0 && <Button variant="ghost" size="xs" disabled={busy} onClick={() => { clearError(); setMessages([]); }}><PlusIcon />New conversation</Button>}
        </div>
      </form>
    </div>
  );
}

function Starters({ channel, onAsk }: { channel?: Channel; onAsk: (question: string) => void }) {
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <div className="m-auto flex w-full max-w-xl flex-col gap-4 p-4">
        <div className="flex flex-col gap-1">
          <h2 className="text-lg">{channel ? `Ask about ${channelLabel(channel)}` : "Ask what the company knows"}</h2>
          <p className="text-sm text-muted-foreground">Answers cite the messages, threads and documents they come from, and only use what you can read.</p>
        </div>
        <ItemGroup className="gap-1" aria-label="Suggested questions">
          {(channel ? channelQuestions : workspaceQuestions).map((question) => (
            <div key={question} role="listitem">
              <Item size="sm" variant="muted" className="cursor-pointer text-left" render={<button type="button" onClick={() => onAsk(question)} />}>
                <ItemContent><ItemTitle className="line-clamp-2">{question}</ItemTitle></ItemContent>
                <ArrowRightIcon className="size-4 text-muted-foreground" aria-hidden="true" />
              </Item>
            </div>
          ))}
        </ItemGroup>
      </div>
    </div>
  );
}
