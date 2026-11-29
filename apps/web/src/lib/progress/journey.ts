/** Dashboard journey: derived from persisted backend state, never stored separately. */
export type Step = { title: string; body: string; milestone?: string; done: boolean; href?: string };

export function journeySteps(
  hasAnalysis: boolean, hasGoal: boolean, kitApproved = false, hasPractised = false,
  hasReadinessReport = false,
): Step[] {
  return [
    { title: "Upload your resume", body: "PDF or DOCX. We extract skills, experience and projects.",
      done: hasAnalysis, href: "/resume" },
    { title: "Review your profile & set a target", body: "Claimed vs demonstrated skills, gaps, and your goal.",
      done: hasAnalysis && hasGoal, href: "/resume" },
    { title: "Approve your preparation kit", body: "A topic-by-topic plan you can edit at any time.",
      done: kitApproved, href: "/kit" },
    { title: "Practice and get feedback", body: "Questions, mock interviews and rubric-based scoring.",
      done: hasPractised, href: "/practice" },
    { title: "Track your readiness", body: "Progress computed from your real practice history.",
      done: hasReadinessReport, href: "/progress" },
  ];
}
