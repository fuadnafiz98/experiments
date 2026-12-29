export type Person = { id: string; name: string; color: string; avatar: number }
export type Message = { id: string; author: Person; text: string; time: number; reactions: Record<string, string[]> }
export type Action =
  | { kind: 'draw'; pixels: number[] }
  | { kind: 'chat'; message: Message }
  | { kind: 'react'; messageId: string; emoji: string; user: string }
