import { Avatar, AvatarFallback } from "@workspace/ui/components/avatar";
import type { Person } from "../lib/contract";
import { initials } from "./format";

/** Shows the avatar of a person. The name is always shown beside it, so the avatar is hidden from screen readers. */
export function PersonAvatar({ person, size }: { person: Person | undefined; size?: "default" | "sm" | "lg" }) {
  return <Avatar size={size} aria-hidden="true"><AvatarFallback>{person ? initials(person.name) : "?"}</AvatarFallback></Avatar>;
}
