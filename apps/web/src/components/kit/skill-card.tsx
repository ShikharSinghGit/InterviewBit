"use client";

import { closestCenter, DndContext, type DragEndEvent, KeyboardSensor, PointerSensor, useSensor, useSensors } from "@dnd-kit/core";
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { Check, GripVertical, Pencil, Plus, Sparkles, Trash2, X } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import type { KitOp, KitSkillT } from "@/lib/api/client";
import { formatMinutes } from "@/lib/kit/reorder";
import { cn } from "@/lib/utils";

import { TopicRow } from "./topic-row";

type Props = {
  skill: KitSkillT;
  skills: KitSkillT[];
  disabled: boolean;
  onOps: (ops: KitOp[], optimisticTopicMove?: { topicId: string; to: number }) => void;
  changedTopicIds: Set<string>;
  /** Ask the AI for a proposal scoped to this technology or one of its topics. */
  onAi?: (body: { mode: "regenerate_skill" | "more_questions"; kit_skill_id?: string;
    topic_id?: string; instructions?: string }) => void;
  aiBusy?: boolean;
};

export function SkillCard({ skill, skills, disabled, onOps, changedTopicIds, onAi, aiBusy }: Props) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: skill.id, data: { type: "skill" }, disabled });
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }));
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(skill.name);
  const [newTopic, setNewTopic] = useState("");
  // Expanded rows live here (not in TopicRow) so they stay open when a row re-mounts after a save.
  const [openIds, setOpenIds] = useState<Set<string>>(new Set());
  const toggle = (id: string) => setOpenIds((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const minutes = skill.topics.reduce((sum, t) => sum + t.est_minutes, 0);

  function onTopicDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const to = skill.topics.findIndex((t) => t.id === over.id);
    onOps([{ op: "move_topic", topic_id: String(active.id), position: to } as KitOp],
      { topicId: String(active.id), to });
  }

  function addTopic() {
    if (!newTopic.trim()) return;
    onOps([{ op: "add_topic", kit_skill_id: skill.id, title: newTopic.trim() } as KitOp]);
    setNewTopic("");
  }

  const style = { transform: CSS.Transform.toString(transform), transition };

  return (
    <Card ref={setNodeRef} style={style}
      className={cn(isDragging && "z-10 opacity-80 shadow-xl", skill.optional && "border-dashed")}>
      <CardHeader className="gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" {...attributes} {...listeners} disabled={disabled}
            aria-label={`Reorder technology ${skill.name}`}
            className="cursor-grab touch-none rounded p-1 text-muted-foreground hover:bg-muted disabled:cursor-default">
            <GripVertical className="size-4" aria-hidden />
          </button>
          {renaming ? (
            <form className="flex items-center gap-1" onSubmit={(e) => {
              e.preventDefault();
              if (name.trim() && name.trim() !== skill.name) {
                onOps([{ op: "update_skill", kit_skill_id: skill.id, set: { name: name.trim() } } as KitOp]);
              }
              setRenaming(false);
            }}>
              <Input aria-label="Technology name" value={name} maxLength={80} autoFocus
                onChange={(e) => setName(e.target.value)} className="h-8 w-48" />
              <Button type="submit" size="icon-sm" variant="ghost" aria-label="Save name"><Check /></Button>
              <Button type="button" size="icon-sm" variant="ghost" aria-label="Cancel rename"
                onClick={() => { setName(skill.name); setRenaming(false); }}><X /></Button>
            </form>
          ) : (
            <h3 className="text-base font-semibold">{skill.name}</h3>
          )}
          {!renaming && (
            <Button size="icon-xs" variant="ghost" aria-label={`Rename ${skill.name}`} disabled={disabled}
              onClick={() => setRenaming(true)}><Pencil /></Button>
          )}
          {skill.kind !== "technical" && <Badge variant="outline" className="text-[10px]">{skill.kind.replace("_", " ")}</Badge>}
          {skill.source === "user" && <Badge variant="secondary" className="text-[10px]">added by you</Badge>}
          <span className="flex-1" />
          <span className="text-xs text-muted-foreground">{skill.topics.length} topics · {formatMinutes(minutes)}</span>
        </div>
        {skill.rationale && <p className="pl-8 text-sm text-muted-foreground">{skill.rationale}</p>}
        <div className="flex flex-wrap items-center gap-3 pl-8 text-sm">
          <label className="flex items-center gap-1.5">
            Priority
            <select aria-label={`Priority of ${skill.name}`} value={skill.priority} disabled={disabled}
              className="h-7 rounded-md border bg-transparent px-1.5 text-sm"
              onChange={(e) => onOps([{ op: "update_skill", kit_skill_id: skill.id, set: { priority: e.target.value } } as KitOp])}>
              <option value="high">high</option><option value="medium">medium</option><option value="low">low</option>
            </select>
          </label>
          <label className="flex items-center gap-1.5">
            <Switch checked={skill.optional} disabled={disabled} aria-label={`${skill.name} optional`}
              onCheckedChange={(v) => onOps([{ op: "update_skill", kit_skill_id: skill.id, set: { optional: v } } as KitOp])} />
            Optional
          </label>
          <span className="flex-1" />
          {onAi && (
            <Button size="sm" variant="ghost" disabled={disabled || aiBusy}
              onClick={() => {
                const instructions = window.prompt(`Regenerate the topics for ${skill.name}. Any focus? (optional)`, "");
                if (instructions !== null) {
                  onAi({ mode: "regenerate_skill", kit_skill_id: skill.id, instructions: instructions || undefined });
                }
              }}>
              <Sparkles data-icon="inline-start" /> Regenerate with AI
            </Button>
          )}
          <Button size="sm" variant="ghost" className="text-destructive" disabled={disabled}
            onClick={() => window.confirm(`Remove ${skill.name} and its ${skill.topics.length} topics? You can restore it from version history.`)
              && onOps([{ op: "remove_skill", kit_skill_id: skill.id } as KitOp])}>
            <Trash2 data-icon="inline-start" /> Remove
          </Button>
        </div>
      </CardHeader>
      <CardContent className="grid gap-2">
        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onTopicDragEnd}>
          <SortableContext items={skill.topics.map((t) => t.id)} strategy={verticalListSortingStrategy}>
            <ol className="grid gap-1.5" aria-label={`${skill.name} topics`}>
              {skill.topics.map((t) => (
                <TopicRow key={`${t.id}-${t.title}-${t.est_minutes}-${t.priority}-${t.notes ?? ""}`}
                  topic={t} skills={skills} skillId={skill.id} disabled={disabled}
                  onOps={(ops) => onOps(ops)} highlight={changedTopicIds.has(t.id)}
                  open={openIds.has(t.id)} onToggle={() => toggle(t.id)}
                  onMoreQuestions={onAi && !aiBusy ? () => onAi({ mode: "more_questions", topic_id: t.id }) : undefined} />
              ))}
            </ol>
          </SortableContext>
        </DndContext>
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); addTopic(); }}>
          <Input aria-label={`New topic for ${skill.name}`} placeholder="Add a topic…" value={newTopic}
            maxLength={160} disabled={disabled} onChange={(e) => setNewTopic(e.target.value)} />
          <Button type="submit" variant="outline" disabled={disabled || !newTopic.trim()}>
            <Plus data-icon="inline-start" /> Add topic
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
