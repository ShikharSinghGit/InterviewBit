import { ArrowRight, BarChart3, FileText, MessagesSquare, Route } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button";

const features = [
  {
    icon: FileText,
    title: "Resume-aware analysis",
    body: "Separates the skills you claim from the experience you can demonstrate, and finds gaps worth preparing.",
  },
  {
    icon: Route,
    title: "A plan you control",
    body: "An editable, versioned preparation kit. AI suggests changes; nothing is applied without your approval.",
  },
  {
    icon: MessagesSquare,
    title: "Realistic practice",
    body: "One question at a time, adaptive follow-ups, and rubric-based feedback on every answer.",
  },
  {
    icon: BarChart3,
    title: "Honest progress",
    body: "Progress computed from your actual practice history, not from AI guesses. Clearly labelled estimates.",
  },
];

export default function LandingPage() {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-6 py-5">
        <span className="text-lg font-semibold tracking-tight">InterviewReady</span>
        <nav className="flex items-center gap-2">
          <Link href="/login" className={buttonVariants({ variant: "ghost" })}>
            Sign in
          </Link>
          <Link href="/register" className={buttonVariants()}>
            Get started
          </Link>
        </nav>
      </header>

      <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col px-6">
        <section className="py-20 md:py-28">
          <p className="mb-4 text-sm font-medium text-muted-foreground">
            Private by default · runs on local AI models
          </p>
          <h1 className="max-w-3xl text-4xl font-semibold tracking-tight text-balance md:text-6xl">
            Become genuinely interview-ready, with a coach built around your resume.
          </h1>
          <p className="mt-6 max-w-2xl text-lg text-muted-foreground">
            Upload your resume, choose your target role, and follow a personalised preparation
            plan with practice interviews, feedback, and progress tracking you can trust.
          </p>
          <div className="mt-10 flex flex-wrap gap-3">
            <Link href="/register" className={buttonVariants({ size: "lg" })}>
              Create your free account <ArrowRight data-icon="inline-end" />
            </Link>
            <Link href="/login" className={buttonVariants({ size: "lg", variant: "outline" })}>
              I already have an account
            </Link>
          </div>
        </section>

        <section className="grid gap-4 pb-24 sm:grid-cols-2 lg:grid-cols-4">
          {features.map(({ icon: Icon, title, body }) => (
            <div key={title} className="rounded-xl border bg-card p-5">
              <Icon className="mb-3 size-5 text-muted-foreground" aria-hidden />
              <h2 className="font-medium">{title}</h2>
              <p className="mt-1.5 text-sm text-muted-foreground">{body}</p>
            </div>
          ))}
        </section>
      </main>

      <footer className="border-t py-6 text-center text-xs text-muted-foreground">
        AI feedback and readiness scores are estimates and do not guarantee interview outcomes.
      </footer>
    </div>
  );
}
