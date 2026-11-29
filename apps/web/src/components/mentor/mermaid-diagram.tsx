"use client";

import { useEffect, useId, useState } from "react";

/**
 * Renders a ```mermaid block from AI output. Mermaid is loaded on demand (it is large) and
 * runs with securityLevel "strict": no click handlers/JS links, labels HTML-sanitised
 * (DOMPurify), so model output can't inject script. Invalid or still-streaming code falls back
 * to showing the source, so nothing is ever lost.
 */
let ready: Promise<typeof import("mermaid").default> | null = null;

function loadMermaid() {
  ready ??= import("mermaid").then(({ default: mermaid }) => {
    const dark = document.documentElement.classList.contains("dark");
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: dark ? "dark" : "neutral",
      fontFamily: "inherit",
      maxTextSize: 20_000,
    });
    return mermaid;
  });
  return ready;
}

type State = { code: string; svg: string | null; failed: boolean };

export function MermaidDiagram({ code }: { code: string }) {
  const id = `mmd-${useId().replace(/[^a-zA-Z0-9-]/g, "")}`;
  const [state, setState] = useState<State>({ code: "", svg: null, failed: false });

  useEffect(() => {
    let cancelled = false;
    // Debounce: while a reply streams the block changes on every token.
    const timer = setTimeout(() => {
      void (async () => {
        try {
          const mermaid = await loadMermaid();
          if (!(await mermaid.parse(code, { suppressErrors: true }))) throw new Error("invalid");
          const { svg } = await mermaid.render(id, code);
          if (!cancelled) setState({ code, svg, failed: false });
        } catch {
          document.getElementById(`d${id}`)?.remove(); // mermaid's temp node on failure
          if (!cancelled) setState({ code, svg: null, failed: true });
        }
      })();
    }, 400);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [code, id]);

  const current = state.code === code;
  if (current && state.svg) {
    return (
      <figure className="grid gap-1">
        <div role="img" aria-label="Diagram" className="overflow-x-auto rounded-lg border bg-background p-3 [&_svg]:mx-auto [&_svg]:h-auto [&_svg]:max-w-full"
          // Safe: produced by mermaid with securityLevel "strict" (DOMPurify-sanitised SVG).
          dangerouslySetInnerHTML={{ __html: state.svg }} />
        <details className="text-xs text-muted-foreground">
          <summary className="cursor-pointer">Diagram source</summary>
          <pre className="mt-1 overflow-x-auto rounded-lg bg-muted p-3 font-mono">{code}</pre>
        </details>
      </figure>
    );
  }
  return (
    <div className="grid gap-1">
      <pre className="overflow-x-auto rounded-lg bg-muted p-3 font-mono text-xs leading-relaxed"><code>{code}</code></pre>
      {current && state.failed && (
        <p className="text-xs text-muted-foreground">This diagram couldn&apos;t be drawn; showing its source.</p>
      )}
    </div>
  );
}
