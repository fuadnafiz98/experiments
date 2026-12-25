"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { getMessages } from "../../lib/api";
import { getMessage } from "../../lib/api-actions";
import type { Id, Message } from "../../lib/contract";
import { errorText } from "../use-resource";

const PAGE = 50;

interface Loaded {
  /** Changes when the list is replaced, not when it grows, so the scroller starts over only then. */
  generation: number;
  viewerId: Id;
  messages: Message[];
  hasMore: boolean;
  hasNewer: boolean;
}

/** The messages of one channel: the newest page, or the page around `anchor` when a link points at an older message. */
export function useChannelMessages(channelId: Id, viewerId: Id | undefined, anchor: Id | null) {
  const [loaded, setLoaded] = useState<Loaded>();
  const [error, setError] = useState<string>();
  const [olderError, setOlderError] = useState<string>();
  const loadingOlder = useRef(false);
  const latest = useRef<Loaded>(undefined);
  useEffect(() => { latest.current = loaded; }, [loaded]);

  const load = useCallback((around: Id | null, signal?: AbortSignal) => {
    if (!viewerId) return;
    setError(undefined);
    getMessages(channelId, around ? { around, limit: PAGE } : { limit: PAGE }, signal).then(
      (page) => {
        if (signal?.aborted) return;
        setLoaded((before) => ({ generation: (before?.generation ?? 0) + 1, viewerId, messages: page.messages, hasMore: page.hasMore, hasNewer: page.hasNewer ?? false }));
      },
      (reason: unknown) => { if (!signal?.aborted) { setLoaded(undefined); setError(errorText(reason)); } },
    );
  }, [channelId, viewerId]);

  useEffect(() => {
    if (!viewerId) return;
    const list = latest.current;
    if (list?.viewerId === viewerId && (anchor === null || list.messages.some((message) => message.id === anchor))) return;
    const controller = new AbortController();
    load(anchor, controller.signal);
    return () => controller.abort();
  }, [viewerId, anchor, load]);

  const loadOlder = useCallback(async () => {
    const oldest = loaded?.messages[0];
    if (!oldest || !viewerId || !loaded.hasMore || loadingOlder.current) return;
    loadingOlder.current = true;
    setOlderError(undefined);
    try {
      const page = await getMessages(channelId, { before: oldest.id, limit: PAGE });
      setLoaded((state) => {
        if (!state || state.messages[0]?.id !== oldest.id) return state;
        const known = new Set(state.messages.map((message) => message.id));
        const older = page.messages.filter((message) => !known.has(message.id));
        return { ...state, messages: [...older, ...state.messages], hasMore: page.hasMore && older.length > 0 };
      });
    } catch (reason) {
      setOlderError(errorText(reason));
    } finally {
      loadingOlder.current = false;
    }
  }, [channelId, viewerId, loaded]);

  /** Shows a message that was just posted: a top-level message goes to the end, a reply raises the count of its thread. */
  const add = useCallback((message: Message, rootId: Id | null) => {
    setLoaded((state) => {
      if (!state) return state;
      if (!rootId) return { ...state, messages: [...state.messages, message] };
      return { ...state, messages: state.messages.map((item) => item.id === rootId ? { ...item, threadId: item.id, replyCount: item.replyCount + 1 } : item) };
    });
  }, []);

  const change = useCallback((message: Message) => {
    setLoaded((state) => state && { ...state, messages: state.messages.map((item) => item.id === message.id ? message : item) });
  }, []);

  /** Asks for the current state. A removed message leaves the list, unless replies keep its place. */
  const refresh = useCallback((id: Id) => {
    getMessage(id).then(({ message }) => change(message), () => setLoaded((state) => state && { ...state, messages: state.messages.filter((item) => item.id !== id) }));
  }, [change]);

  return { loaded, error, olderError, loadOlder, add, change, refresh, showLatest: () => load(null), retry: () => load(anchor) };
}
