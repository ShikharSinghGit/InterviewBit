"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { MermaidDiagram } from "./mermaid-diagram";

/**
 * Safe Markdown for AI output: react-markdown never renders raw HTML (no rehype-raw), so model
 * output can't inject scripts or markup. Links open in a new tab without referrer/opener.
 * ```mermaid blocks render as diagrams (see MermaidDiagram).
 */
export function Markdown({ children }: { children: string }) {
  return (
    <div className="prose-sm grid gap-2 text-sm leading-relaxed [&_li]:ml-4 [&_ol]:list-decimal [&_ul]:list-disc">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children: c }) => (
            <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="underline underline-offset-4">{c}</a>
          ),
          pre: ({ node, children: c }) => {
            const first = node?.children[0];
            const classes = first && "properties" in first ? first.properties?.className : undefined;
            if (Array.isArray(classes) && classes.includes("language-mermaid")) return <>{c}</>;
            return <pre className="overflow-x-auto rounded-lg bg-muted p-3 font-mono text-xs leading-relaxed">{c}</pre>;
          },
          code: ({ className, children: c }) =>
            className === "language-mermaid" ? <MermaidDiagram code={String(c).trimEnd()} />
              : className ? <code className={className}>{c}</code>
                : <code className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]">{c}</code>,
          table: ({ children: c }) => <div className="overflow-x-auto"><table className="text-xs">{c}</table></div>,
          h1: ({ children: c }) => <h3 className="font-semibold">{c}</h3>,
          h2: ({ children: c }) => <h3 className="font-semibold">{c}</h3>,
          h3: ({ children: c }) => <h4 className="font-semibold">{c}</h4>,
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
