import { Chat } from "@ai-sdk/react";
import { DefaultChatTransport, type ChatTransport, type UIMessageChunk } from "ai";
import { askAgent, goToSignIn, usesFixtures } from "../../lib/api";
import type { AgentMessage } from "../../lib/agent";
import type { AgentQuestion, Channel, Id } from "../../lib/contract";
import { channelLabel } from "../channel-name";
import { errorText } from "../use-resource";

const REMEMBERED_TURNS = 20;

export const messageText = (message: AgentMessage) => message.parts.map((part) => part.type === "text" ? part.text : "").join("");

function toRequest(messages: AgentMessage[], channel: Channel | undefined): AgentQuestion {
  const turns = messages.map((message) => ({ role: message.role === "user" ? "user" as const : "assistant" as const, text: messageText(message) }));
  const question = turns.pop()?.text ?? "";
  return { question: channel ? `In ${channelLabel(channel)}: ${question}` : question, history: turns.filter((turn) => turn.text).slice(-REMEMBERED_TURNS) };
}

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Replays a fixture answer through the same stream format as the server. */
function fixtureStream(request: AgentQuestion): ReadableStream<UIMessageChunk> {
  return new ReadableStream<UIMessageChunk>({
    async start(controller) {
      try {
        const answer = await askAgent(request);
        controller.enqueue({ type: "start" });
        for (const [index, step] of answer.steps.entries()) {
          controller.enqueue({ type: "data-step", id: `step-${index}`, data: step });
          await pause(150);
        }
        controller.enqueue({ type: "text-start", id: "answer" });
        for (const word of answer.answer.split(/(?<=\s)/)) {
          controller.enqueue({ type: "text-delta", id: "answer", delta: word });
          await pause(8);
        }
        controller.enqueue({ type: "text-end", id: "answer" });
        controller.enqueue({ type: "data-answer", id: "answer", data: answer });
        controller.enqueue({ type: "finish" });
      } catch (reason) {
        controller.enqueue({ type: "error", errorText: errorText(reason) });
      }
      controller.close();
    },
  });
}

function createTransport(channel: Channel | undefined): ChatTransport<AgentMessage> {
  if (usesFixtures) {
    return {
      sendMessages: async ({ messages }) => fixtureStream(toRequest(messages, channel)),
      reconnectToStream: async () => null,
    };
  }
  return new DefaultChatTransport<AgentMessage>({
    api: "/api/agent/stream",
    prepareSendMessagesRequest: ({ messages }) => ({ body: toRequest(messages, channel) }),
    fetch: async (address, init) => {
      const response = await fetch(address, init);
      if (response.status === 401) goToSignIn();
      return response;
    },
  });
}

const conversations = new Map<string, Chat<AgentMessage>>();

/** Asks in a new conversation about the whole workspace. */
export function startConversation(viewerId: Id, question: string): void {
  const chat = conversationFor(viewerId, undefined);
  void chat.stop().then(() => {
    chat.clearError();
    chat.messages = [];
    return chat.sendMessage({ text: question });
  });
}

/** Conversations outlive the page, so opening a citation and coming back keeps the answer. Each person has their own. */
export function conversationFor(viewerId: Id, channel: Channel | undefined): Chat<AgentMessage> {
  const key = `${viewerId}:${channel?.id ?? "workspace"}`;
  const existing = conversations.get(key);
  if (existing) return existing;
  const chat = new Chat<AgentMessage>({ id: key, transport: createTransport(channel) });
  conversations.set(key, chat);
  return chat;
}
