"use client";

import { closestCenter, DndContext, type DragEndEvent, KeyboardSensor, PointerSensor, useSensor, useSensors } from "@dnd-kit/core";
import { SortableContext, sortableKeyboardCoordinates, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { Plus } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type { Kit, KitOp } from "@/lib/api/client";
import { useCreateProposal, useKitOps, useProposals } from "@/lib/api/kit-hooks";
import { reorderSkills, reorderTopics } from "@/lib/kit/reorder";

import { SkillCard } from "./skill-card";

/** The syllabus editor. Every change becomes one or more typed operations; the server
 *  validates them, applies them atomically and returns the new kit version. */
export function KitEditor({ kit }: { kit: Kit }) {
  const kitOps = useKitOps();
  const createProposal = useCreateProposal(kit.id);
  const proposals = useProposals(kit.id);
  const aiBusy = createProposal.isPending
    || proposals.data?.[0]?.status === "generating" || proposals.data?.[0]?.status === "ready";
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }));
  const [newSkill, setNewSkill] = useState("");
  const skills = kit.skills ?? [];
  const changed = new Set(kit.changed_topic_ids ?? []);
  const disabled = kitOps.isPending;

  function send(ops: KitOp[], optimistic?: Kit) {
    kitOps.mutate({ kit, ops, optimistic });
  }

  function onSkillDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const to = skills.findIndex((s) => s.id === over.id);
    send([{ op: "move_skill", kit_skill_id: String(active.id), position: to } as KitOp],
      reorderSkills(kit, String(active.id), to));
  }

  function addSkill(e: React.FormEvent) {
    e.preventDefault();
    if (!newSkill.trim()) return;
    send([{ op: "add_skill", name: newSkill.trim(), priority: "medium" } as KitOp]);
    setNewSkill("");
  }

  return (
    <div className="grid gap-4">
      {changed.size > 0 && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100" role="status">
          {changed.size} topic(s) changed in your last edit (highlighted). Once practice tracking
          starts (M5/M6), changed topics you&apos;d already completed will be flagged for revision.
        </p>
      )}
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onSkillDragEnd}>
        <SortableContext items={skills.map((s) => s.id)} strategy={verticalListSortingStrategy}>
          <div className="grid gap-4">
            {skills.map((skill) => (
              <SkillCard key={skill.id} skill={skill} skills={skills} disabled={disabled}
                changedTopicIds={changed} aiBusy={aiBusy}
                onAi={(body) => {
                  createProposal.mutate(body);
                  document.getElementById("ai-assistant")?.scrollIntoView({ behavior: "smooth" });
                }}
                onOps={(ops, move) => send(ops, move ? reorderTopics(kit, skill.id, move.topicId, move.to) : undefined)} />
            ))}
          </div>
        </SortableContext>
      </DndContext>
      <Card className="border-dashed">
        <CardContent>
          <form onSubmit={addSkill} className="flex gap-2">
            <Input aria-label="New technology" placeholder="Add a technology or area (e.g. AWS)…"
              value={newSkill} maxLength={80} disabled={disabled} onChange={(e) => setNewSkill(e.target.value)} />
            <Button type="submit" disabled={disabled || !newSkill.trim()}>
              <Plus data-icon="inline-start" /> Add technology
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
