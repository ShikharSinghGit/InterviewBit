import type { Kit } from "@/lib/api/client";

/** Pure helpers for optimistic UI. The server remains the source of truth: its response
 *  replaces this optimistic state as soon as it arrives. */

export function moveItem<T>(items: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) return items;
  const next = items.slice();
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

export function reorderSkills(kit: Kit, skillId: string, to: number): Kit {
  const skills = kit.skills ?? [];
  const from = skills.findIndex((s) => s.id === skillId);
  return { ...kit, skills: moveItem(skills, from, to).map((s, i) => ({ ...s, position: i })) };
}

export function reorderTopics(kit: Kit, skillId: string, topicId: string, to: number): Kit {
  return {
    ...kit,
    skills: (kit.skills ?? []).map((s) => {
      if (s.id !== skillId) return s;
      const from = s.topics.findIndex((t) => t.id === topicId);
      return { ...s, topics: moveItem(s.topics, from, to).map((t, i) => ({ ...t, position: i })) };
    }),
  };
}

export const formatMinutes = (minutes: number) =>
  minutes < 60 ? `${minutes} min` : `${Math.round((minutes / 60) * 10) / 10} h`;
