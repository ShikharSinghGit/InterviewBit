"use client";

import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { ChevronDown, ChevronRight, GripVertical, MessageCircleQuestion, Plus, Sparkles, StickyNote, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import type { KitOp, KitSkillT, KitTopicT } from "@/lib/api/client";
import { formatMinutes } from "@/lib/kit/reorder";
import { cn } from "@/lib/utils";

import { TopicIllustration } from "./topic-illustration";

const PRIORITIES = ["high", "medium", "low"] as const;
const QTYPES = ["conceptual", "coding", "system_design", "behavioral", "practical"] as const;
const DIFFICULTIES = ["easy", "medium", "hard"] as const;
const selectClass = "h-8 rounded-lg border bg-transparent px-2 text-sm";

export const priorityVariant = (p: string) =>
  p === "high" ? "default" : p === "medium" ? "secondary" : "outline";

type Props = {
  topic: KitTopicT;
  skills: KitSkillT[];
  skillId: string;
  disabled: boolean;
  onOps: (ops: KitOp[]) => void;
  highlight?: boolean;
  open: boolean;
  onToggle: () => void;
  onMoreQuestions?: () => void;
};

export function TopicRow({ topic, skills, skillId, disabled, onOps, highlight, open, onToggle, onMoreQuestions }: Props) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: topic.id, data: { type: "topic", skillId }, disabled });
  const [draft, setDraft] = useState({
    title: topic.title, description: topic.description ?? "", priority: topic.priority,
    est_minutes: topic.est_minutes, notes: topic.notes ?? "",
  });
  const [question, setQuestion] = useState({ prompt: "", qtype: "conceptual", difficulty: "medium" });

  const dirty = draft.title !== topic.title || draft.description !== (topic.description ?? "")
    || draft.priority !== topic.priority || draft.est_minutes !== topic.est_minutes
    || draft.notes !== (topic.notes ?? "");

  function save() {
    const set: Record<string, unknown> = {};
    if (draft.title.trim() !== topic.title) set.title = draft.title.trim();
    if (draft.description !== (topic.description ?? "")) set.description = draft.description;
    if (draft.priority !== topic.priority) set.priority = draft.priority;
    if (draft.est_minutes !== topic.est_minutes) set.est_minutes = draft.est_minutes;
    if (draft.notes !== (topic.notes ?? "")) set.notes = draft.notes;
    if (Object.keys(set).length) onOps([{ op: "update_topic", topic_id: topic.id, set } as KitOp]);
  }

  function addQuestion() {
    if (question.prompt.trim().length < 5) return;
    onOps([{ op: "add_question", topic_id: topic.id, prompt: question.prompt.trim(),
      qtype: question.qtype, difficulty: question.difficulty } as KitOp]);
    setQuestion({ ...question, prompt: "" });
  }

  const style = { transform: CSS.Transform.toString(transform), transition };

  return (
    <li ref={setNodeRef} style={style}
      className={cn("rounded-lg border bg-card", isDragging && "z-10 opacity-70 shadow-lg",
        highlight && "ring-2 ring-amber-400")}>
      <div className="flex items-center gap-1.5 px-2 py-1.5">
        <button type="button" {...attributes} {...listeners} disabled={disabled}
          aria-label={`Reorder topic ${topic.title}`}
          className="cursor-grab touch-none rounded p-1 text-muted-foreground hover:bg-muted disabled:cursor-default">
          <GripVertical className="size-4" aria-hidden />
        </button>
        <button type="button" onClick={onToggle} aria-expanded={open}
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left text-sm">
          {open ? <ChevronDown className="size-4 shrink-0" aria-hidden /> : <ChevronRight className="size-4 shrink-0" aria-hidden />}
          <span className={cn("truncate font-medium", topic.optional && "text-muted-foreground")}>{topic.title}</span>
        </button>
        {topic.notes && <StickyNote className="size-3.5 text-muted-foreground" aria-label="Has notes" />}
        {topic.optional && <Badge variant="outline" className="text-[10px]">optional</Badge>}
        <Badge variant={priorityVariant(topic.priority)} className="text-[10px]">{topic.priority}</Badge>
        <span className="hidden w-14 text-right text-xs text-muted-foreground sm:inline">{formatMinutes(topic.est_minutes)}</span>
      </div>

      {open && (
        <div className="grid gap-4 border-t p-3">
          <div className="grid gap-3 sm:grid-cols-[1fr_auto_auto]">
            <div className="grid gap-1">
              <Label htmlFor={`t-title-${topic.id}`}>Title</Label>
              <Input id={`t-title-${topic.id}`} value={draft.title} maxLength={160} disabled={disabled}
                onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
            </div>
            <div className="grid gap-1">
              <Label htmlFor={`t-pri-${topic.id}`}>Priority</Label>
              <select id={`t-pri-${topic.id}`} className={selectClass} value={draft.priority} disabled={disabled}
                onChange={(e) => setDraft({ ...draft, priority: e.target.value })}>
                {PRIORITIES.map((p) => <option key={p} value={p}>{p}</option>)}
              </select>
            </div>
            <div className="grid gap-1">
              <Label htmlFor={`t-min-${topic.id}`}>Minutes</Label>
              <Input id={`t-min-${topic.id}`} type="number" min={5} max={600} className="w-24"
                value={draft.est_minutes} disabled={disabled}
                onChange={(e) => setDraft({ ...draft, est_minutes: Number(e.target.value) || 5 })} />
            </div>
          </div>
          <div className="grid gap-1">
            <Label htmlFor={`t-desc-${topic.id}`}>What to study</Label>
            <Textarea id={`t-desc-${topic.id}`} rows={2} value={draft.description} disabled={disabled}
              onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
          </div>
          <div className="grid gap-1">
            <Label htmlFor={`t-notes-${topic.id}`}>My notes</Label>
            <Textarea id={`t-notes-${topic.id}`} rows={2} value={draft.notes} disabled={disabled}
              placeholder="Private notes, links, reminders…"
              onChange={(e) => setDraft({ ...draft, notes: e.target.value })} />
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button size="sm" onClick={save} disabled={disabled || !dirty || !draft.title.trim()}>Save topic</Button>
            <label className="flex items-center gap-2 text-sm">
              <Switch checked={topic.optional} disabled={disabled} aria-label="Optional topic"
                onCheckedChange={(v) => onOps([{ op: "update_topic", topic_id: topic.id, set: { optional: v } } as KitOp])} />
              Optional
            </label>
            {skills.length > 1 && (
              <select aria-label="Move to technology" className={selectClass} value="" disabled={disabled}
                onChange={(e) => e.target.value && onOps([{ op: "move_topic", topic_id: topic.id,
                  kit_skill_id: e.target.value, position: 9999 } as KitOp])}>
                <option value="">Move to…</option>
                {skills.filter((s) => s.id !== skillId).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            )}
            <Link href={`/mentor?topic=${topic.id}`} className={buttonVariants({ size: "sm", variant: "ghost" })}>
              <MessageCircleQuestion data-icon="inline-start" /> Ask the mentor
            </Link>
            <span className="flex-1" />
            <Button size="sm" variant="ghost" className="text-destructive" disabled={disabled}
              onClick={() => window.confirm(`Remove topic "${topic.title}"? You can restore it from version history.`)
                && onOps([{ op: "remove_topic", topic_id: topic.id } as KitOp])}>
              <Trash2 data-icon="inline-start" /> Remove topic
            </Button>
          </div>
          <TopicIllustration topicId={topic.id} />

          <div className="grid gap-2">
            <h4 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
              Interview questions ({topic.questions.length})
            </h4>
            <ul className="grid gap-1.5">
              {topic.questions.map((q) => (
                <li key={q.id} className="flex items-start gap-2 rounded-md bg-muted/50 p-2 text-sm">
                  <div className="min-w-0 flex-1">
                    <p>{q.prompt}</p>
                    <div className="mt-1 flex flex-wrap gap-1">
                      <Badge variant="outline" className="text-[10px]">{q.qtype.replace("_", " ")}</Badge>
                      <Badge variant="outline" className="text-[10px]">{q.difficulty}</Badge>
                      {q.source === "user" && <Badge variant="secondary" className="text-[10px]">mine</Badge>}
                    </div>
                  </div>
                  <Button size="icon-sm" variant="ghost" aria-label="Remove question" disabled={disabled}
                    onClick={() => onOps([{ op: "remove_question", question_id: q.id } as KitOp])}>
                    <Trash2 />
                  </Button>
                </li>
              ))}
            </ul>
            <div className="grid gap-2 rounded-md border border-dashed p-2">
              <Label htmlFor={`q-new-${topic.id}`}>Add your own question</Label>
              <Textarea id={`q-new-${topic.id}`} rows={2} value={question.prompt} disabled={disabled}
                onChange={(e) => setQuestion({ ...question, prompt: e.target.value })} />
              <div className="flex flex-wrap gap-2">
                <select aria-label="Question type" className={selectClass} value={question.qtype} disabled={disabled}
                  onChange={(e) => setQuestion({ ...question, qtype: e.target.value })}>
                  {QTYPES.map((t) => <option key={t} value={t}>{t.replace("_", " ")}</option>)}
                </select>
                <select aria-label="Question difficulty" className={selectClass} value={question.difficulty} disabled={disabled}
                  onChange={(e) => setQuestion({ ...question, difficulty: e.target.value })}>
                  {DIFFICULTIES.map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
                <Button size="sm" variant="outline" onClick={addQuestion}
                  disabled={disabled || question.prompt.trim().length < 5}>
                  <Plus data-icon="inline-start" /> Add question
                </Button>
                {onMoreQuestions && (
                  <Button size="sm" variant="ghost" onClick={onMoreQuestions} disabled={disabled}>
                    <Sparkles data-icon="inline-start" /> More questions with AI
                  </Button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </li>
  );
}
