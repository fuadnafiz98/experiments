import { Avatar, AvatarFallback } from "@workspace/ui/components/avatar";
import type { Person } from "../lib/contract";
import { initials } from "./format";

/** The person's name is always shown beside the avatar, so the avatar itself stays silent. */
export function PersonAvatar({ person, size }: { person: Person | undefined; size?: "default" | "sm" | "lg" }) {
  return <Avatar size={size} aria-hidden="true"><AvatarFallback>{person ? initials(person.name) : "?"}</AvatarFallback></Avatar>;
}
