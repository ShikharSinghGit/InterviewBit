"use client";

import { AlertTriangle, BadgeCheck, Briefcase, CircleHelp, Lightbulb, Sparkles } from "lucide-react";
import { useMemo, useState } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { Analysis, CandidateSkill } from "@/lib/api/client";
import { cn } from "@/lib/utils";

const CATEGORY_LABELS: Record<string, string> = {
  language: "Languages", frontend: "Frontend", backend: "Backend", database: "Databases",
  cloud: "Cloud", devops: "DevOps", testing: "Testing", architecture: "Architecture",
  ai_ml: "AI / ML", mobile: "Mobile", data: "Data", security: "Security", tool: "Tools",
  soft_skill: "Soft skills", other: "Other",
};

type Filter = "all" | "demonstrated" | "claimed";

export function groupSkills(skills: CandidateSkill[], filter: Filter) {
  const groups = new Map<string, CandidateSkill[]>();
  for (const s of skills) {
    if (filter !== "all" && s.claim_level !== filter) continue;
    const list = groups.get(s.category) ?? [];
    list.push(s);
    groups.set(s.category, list);
  }
  return [...groups.entries()].sort((a, b) => b[1].length - a[1].length);
}

function SkillChip({ skill, selected, onSelect }: {
  skill: CandidateSkill; selected: boolean; onSelect: () => void;
}) {
  const demonstrated = skill.claim_level === "demonstrated";
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs transition-colors",
        demonstrated ? "border-transparent bg-primary text-primary-foreground"
          : "border-dashed text-foreground hover:bg-muted",
        selected && "ring-2 ring-ring ring-offset-1 ring-offset-background",
      )}
    >
      {demonstrated && <BadgeCheck className="size-3.5" aria-hidden />}
      {skill.name}
      <span className="sr-only">({skill.claim_level})</span>
    </button>
  );
}

function SkillsPanel({ skills }: { skills: CandidateSkill[] }) {
  const [filter, setFilter] = useState<Filter>("all");
  const [selected, setSelected] = useState<string | null>(null);
  const groups = useMemo(() => groupSkills(skills, filter), [skills, filter]);
  const current = skills.find((s) => s.slug === selected);
  const counts = {
    demonstrated: skills.filter((s) => s.claim_level === "demonstrated").length,
    claimed: skills.filter((s) => s.claim_level === "claimed").length,
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Skills</CardTitle>
        <CardDescription>
          <span className="font-medium text-foreground">Demonstrated</span> skills are backed by a
          sentence in your resume that we verified. <span className="font-medium text-foreground">Claimed</span>{" "}
          skills are only listed. Both are unverified until you practise them.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter skills">
          {(["all", "demonstrated", "claimed"] as const).map((f) => (
            <button key={f} type="button" onClick={() => setFilter(f)} aria-pressed={filter === f}
              className={cn("rounded-md px-2.5 py-1 text-xs capitalize",
                filter === f ? "bg-muted font-medium" : "text-muted-foreground hover:bg-muted/60")}>
              {f}{f !== "all" && ` (${counts[f]})`}
            </button>
          ))}
        </div>
        {groups.length === 0 && <p className="text-sm text-muted-foreground">No skills in this view.</p>}
        {groups.map(([category, list]) => (
          <div key={category} className="grid gap-2">
            <h3 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
              {CATEGORY_LABELS[category] ?? category}
            </h3>
            <div className="flex flex-wrap gap-1.5">
              {list.map((s) => (
                <SkillChip key={s.slug} skill={s} selected={selected === s.slug}
                  onSelect={() => setSelected(selected === s.slug ? null : s.slug)} />
              ))}
            </div>
          </div>
        ))}
        {current && (
          <div className="rounded-lg border bg-muted/40 p-3 text-sm" aria-live="polite">
            <p className="font-medium">
              {current.name} · <span className="capitalize">{current.claim_level}</span>
              {current.years_used ? ` · ~${current.years_used} yrs` : ""}
            </p>
            {current.evidence.length > 0 ? (
              <ul className="mt-1.5 grid gap-1">
                {current.evidence.map((q) => (
                  <li key={q} className="text-muted-foreground">&ldquo;{q}&rdquo;</li>
                ))}
              </ul>
            ) : (
              <p className="mt-1 text-muted-foreground">
                {current.downgraded
                  ? "The AI quoted evidence that isn't in your resume, so this is treated as claimed."
                  : "Listed in your resume without a supporting achievement or project."}
              </p>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function ListCard({ title, icon: Icon, items, empty }: {
  title: string; icon: typeof Lightbulb; items: { primary: string; secondary?: string }[];
  empty: string;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Icon className="size-4 text-muted-foreground" aria-hidden /> {title}
        </CardTitle>
      </CardHeader>
      <CardContent>
        {items.length === 0 ? <p className="text-sm text-muted-foreground">{empty}</p> : (
          <ul className="grid gap-2.5 text-sm">
            {items.map((i) => (
              <li key={i.primary}>
                <span className="font-medium">{i.primary}</span>
                {i.secondary && <span className="block text-muted-foreground">{i.secondary}</span>}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

export function AnalysisView({ analysis }: { analysis: Analysis }) {
  const { profile, insights } = analysis;
  return (
    <div className="grid gap-6">
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle className="text-xl">{profile.headline}</CardTitle>
            <Badge variant="secondary" className="capitalize">{profile.seniority} (estimate)</Badge>
            {profile.total_years_experience != null && (
              <Badge variant="outline">{profile.total_years_experience} yrs experience</Badge>
            )}
          </div>
          <CardDescription>{profile.summary}</CardDescription>
        </CardHeader>
        <CardContent>
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Sparkles className="size-3.5" aria-hidden />
            AI-generated by {analysis.model} in {(analysis.duration_ms / 1000).toFixed(0)}s. Check it
            against your own knowledge.
          </p>
        </CardContent>
      </Card>

      {analysis.warnings.length > 0 && (
        <Alert>
          <AlertTriangle aria-hidden />
          <AlertTitle>Things to know about this analysis</AlertTitle>
          <AlertDescription>
            <ul className="list-disc pl-4">
              {analysis.warnings.map((w) => <li key={w}>{w}</li>)}
            </ul>
          </AlertDescription>
        </Alert>
      )}

      <SkillsPanel skills={analysis.skills} />

      <div className="grid gap-6 md:grid-cols-2">
        <ListCard title="Strengths" icon={Lightbulb} empty="None identified."
          items={insights.strengths.map((s) => ({ primary: s }))} />
        <ListCard title="Likely knowledge gaps" icon={CircleHelp} empty="None identified."
          items={insights.knowledge_gaps.map((g) => ({ primary: g.area, secondary: g.reason }))} />
        <ListCard title="Needs validation in interviews" icon={BadgeCheck} empty="Nothing flagged."
          items={insights.needs_validation.map((v) => ({ primary: v.skill, secondary: v.reason }))} />
        <ListCard title="Missing from your resume" icon={AlertTriangle} empty="Nothing obvious."
          items={insights.missing_information.map((m) => ({ primary: m.item, secondary: m.why_it_matters }))} />
      </div>

      {profile.roles.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Briefcase className="size-4 text-muted-foreground" aria-hidden /> Experience
            </CardTitle>
          </CardHeader>
          <CardContent>
            <ol className="grid gap-4">
              {profile.roles.map((r) => (
                <li key={`${r.company}-${r.title}-${r.start}`} className="border-l-2 pl-4">
                  <p className="font-medium">{r.title} · {r.company}</p>
                  <p className="text-xs text-muted-foreground">
                    {[r.start, r.end].filter(Boolean).join(" – ")}
                  </p>
                  {r.highlights.length > 0 && (
                    <ul className="mt-1.5 list-disc pl-4 text-sm text-muted-foreground">
                      {r.highlights.map((h) => <li key={h}>{h}</li>)}
                    </ul>
                  )}
                </li>
              ))}
            </ol>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
