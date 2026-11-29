"use client";

import { CalendarClock, Check, Loader2, Pencil, Target } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { type Analysis, errorMessage, type Goal, type GoalInput } from "@/lib/api/client";
import { useSaveGoal } from "@/lib/api/hooks";
import { cn } from "@/lib/utils";

const LEVELS = ["junior", "mid", "senior", "staff", "principal", "lead", "manager"] as const;
type Level = (typeof LEVELS)[number];

export function splitList(value: string): string[] {
  return value.split(",").map((s) => s.trim()).filter(Boolean);
}

function initialState(goal: Goal | null, analysis: Analysis | undefined): GoalInput {
  if (goal) {
    return {
      target_role: goal.target_role, target_level: goal.target_level as Level,
      years_experience: goal.years_experience, interview_date: goal.interview_date,
      hours_per_week: goal.hours_per_week, target_companies: goal.target_companies,
      job_description: goal.job_description, focus_skills: goal.focus_skills,
      resume_analysis_id: goal.resume_analysis_id,
    };
  }
  const d = analysis?.goal_defaults;
  return {
    target_role: d?.target_role ?? "", target_level: (d?.target_level as Level) ?? "mid",
    years_experience: d?.years_experience ?? 0, interview_date: null, hours_per_week: null,
    target_companies: [], job_description: null, focus_skills: [],
    resume_analysis_id: analysis?.id ?? null,
  };
}

/**
 * Progressive questionnaire: step 1 is required (role, level, years, prefilled from the resume);
 * steps 2-3 are optional and can be skipped. Each step saves, so nothing is lost.
 */
export function GoalForm({ goal, analysis }: { goal: Goal | null; analysis?: Analysis }) {
  const save = useSaveGoal();
  const [editing, setEditing] = useState(goal === null);
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [values, setValues] = useState<GoalInput>(() => initialState(goal, analysis));
  const [companies, setCompanies] = useState((values.target_companies ?? []).join(", "));
  const today = new Date().toISOString().slice(0, 10);
  const skillOptions = analysis?.skills.map((s) => s.name) ?? [];

  function set<K extends keyof GoalInput>(key: K, value: GoalInput[K]) {
    setValues((v) => ({ ...v, [key]: value }));
  }

  async function submit(next: 2 | 3 | "done") {
    try {
      await save.mutateAsync({ ...values, target_companies: splitList(companies) });
      if (next === "done") {
        setEditing(false);
        setStep(1);
        toast.success("Target saved");
      } else {
        setStep(next);
      }
    } catch {
      /* rendered below */
    }
  }

  if (!editing && goal) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Target className="size-4" aria-hidden /> Your target
          </CardTitle>
          <CardDescription>Your preparation kit (next milestone) will be built for this goal.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 text-sm">
          <p className="text-base font-medium">
            <span className="capitalize">{goal.target_level}</span> {goal.target_role}
            <span className="font-normal text-muted-foreground"> · {goal.years_experience} yrs</span>
          </p>
          <div className="flex flex-wrap gap-2">
            {goal.days_until_interview != null && (
              <Badge variant="secondary"><CalendarClock data-icon="inline-start" />
                {goal.days_until_interview} days to interview</Badge>
            )}
            {goal.hours_per_week && <Badge variant="outline">{goal.hours_per_week} h/week</Badge>}
            {goal.target_companies.map((c) => <Badge key={c} variant="outline">{c}</Badge>)}
            {goal.focus_skills.map((s) => <Badge key={s} variant="outline">Focus: {s}</Badge>)}
          </div>
          <div>
            <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
              <Pencil data-icon="inline-start" /> Edit target
            </Button>
          </div>
        </CardContent>
      </Card>
    );
  }

  const stepTitle = { 1: "What are you preparing for?", 2: "How much time do you have?",
    3: "Anything specific? (optional)" }[step];

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between gap-2">
          <CardTitle>{stepTitle}</CardTitle>
          <span className="text-xs text-muted-foreground">Step {step} of 3</span>
        </div>
        {step === 1 && analysis && (
          <CardDescription>Pre-filled from your resume. Adjust anything that&apos;s off.</CardDescription>
        )}
      </CardHeader>
      <CardContent className="grid gap-4">
        {step === 1 && (
          <>
            <div className="grid gap-1.5">
              <Label htmlFor="goal-role">Target role</Label>
              <Input id="goal-role" value={values.target_role} maxLength={120}
                onChange={(e) => set("target_role", e.target.value)} />
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="grid gap-1.5">
                <Label htmlFor="goal-level">Level</Label>
                <select id="goal-level" value={values.target_level}
                  onChange={(e) => set("target_level", e.target.value as Level)}
                  className="h-8 rounded-lg border bg-transparent px-2.5 text-sm capitalize">
                  {LEVELS.map((l) => <option key={l} value={l}>{l}</option>)}
                </select>
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="goal-years">Years of experience to cover</Label>
                <Input id="goal-years" type="number" min={0} max={50} value={values.years_experience}
                  onChange={(e) => set("years_experience", Number(e.target.value))} />
              </div>
            </div>
          </>
        )}

        {step === 2 && (
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-1.5">
              <Label htmlFor="goal-date">Interview date (if known)</Label>
              <Input id="goal-date" type="date" min={today} value={values.interview_date ?? ""}
                onChange={(e) => set("interview_date", e.target.value || null)} />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="goal-hours">Hours per week you can prepare</Label>
              <Input id="goal-hours" type="number" min={1} max={80} value={values.hours_per_week ?? ""}
                onChange={(e) => set("hours_per_week", e.target.value ? Number(e.target.value) : null)} />
            </div>
          </div>
        )}

        {step === 3 && (
          <>
            <div className="grid gap-1.5">
              <Label htmlFor="goal-companies">Target companies (comma separated)</Label>
              <Input id="goal-companies" value={companies} placeholder="e.g. Acme, Globex"
                onChange={(e) => setCompanies(e.target.value)} />
            </div>
            {skillOptions.length > 0 && (
              <fieldset className="grid gap-1.5">
                <legend className="mb-1.5 text-sm font-medium">Technologies needing extra attention</legend>
                <div className="flex flex-wrap gap-1.5">
                  {skillOptions.map((name) => {
                    const on = values.focus_skills?.includes(name) ?? false;
                    return (
                      <button key={name} type="button" aria-pressed={on}
                        onClick={() => set("focus_skills", on
                          ? (values.focus_skills ?? []).filter((s) => s !== name)
                          : [...(values.focus_skills ?? []), name].slice(0, 20))}
                        className={cn("inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs",
                          on ? "border-transparent bg-primary text-primary-foreground" : "hover:bg-muted")}>
                        {on && <Check className="size-3" aria-hidden />}{name}
                      </button>
                    );
                  })}
                </div>
              </fieldset>
            )}
            <div className="grid gap-1.5">
              <Label htmlFor="goal-jd">Job description (optional, paste text)</Label>
              <Textarea id="goal-jd" rows={5} maxLength={20000} value={values.job_description ?? ""}
                onChange={(e) => set("job_description", e.target.value || null)} />
              <p className="text-xs text-muted-foreground">Treated as data; used to tailor your kit.</p>
            </div>
          </>
        )}

        {save.error && (
          <Alert variant="destructive" role="alert">
            <AlertDescription>{errorMessage(save.error)}</AlertDescription>
          </Alert>
        )}

        <div className="flex flex-wrap gap-2">
          <Button onClick={() => void submit(step === 3 ? "done" : ((step + 1) as 2 | 3))}
            disabled={save.isPending || !values.target_role.trim()}>
            {save.isPending && <Loader2 className="animate-spin" data-icon="inline-start" />}
            {step === 3 ? "Save target" : "Save & continue"}
          </Button>
          {step > 1 && (
            <Button variant="ghost" onClick={() => void submit("done")} disabled={save.isPending}>
              Skip the rest
            </Button>
          )}
          {goal && step === 1 && (
            <Button variant="ghost" onClick={() => setEditing(false)}>Cancel</Button>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
