"use client";

import { FileUp, Loader2, ShieldCheck } from "lucide-react";
import { useId, useRef, useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { errorMessage } from "@/lib/api/client";
import { useUploadResume } from "@/lib/api/hooks";
import { cn } from "@/lib/utils";

export const MAX_BYTES = 5 * 1024 * 1024;
const ACCEPT = ".pdf,.docx";

/** Client-side pre-check for fast feedback. The server re-validates everything. */
export function precheck(file: File): string | null {
  const ext = file.name.toLowerCase().split(".").pop();
  if (ext !== "pdf" && ext !== "docx") return "Please choose a PDF or DOCX file.";
  if (file.size === 0) return "That file is empty.";
  if (file.size > MAX_BYTES) return "That file is larger than 5 MB.";
  return null;
}

export function UploadCard({
  onUploaded,
  compact = false,
}: {
  onUploaded?: (resumeId: string) => void;
  compact?: boolean;
}) {
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const upload = useUploadResume();
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  async function handle(file: File | undefined) {
    if (!file) return;
    const problem = precheck(file);
    setLocalError(problem);
    if (problem) return;
    try {
      const result = await upload.mutateAsync(file);
      onUploaded?.(result.resume.id);
    } catch {
      /* rendered below */
    } finally {
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  const error = localError ?? (upload.error ? errorMessage(upload.error) : null);

  return (
    <Card>
      {!compact && (
        <CardHeader>
          <CardTitle>Upload your resume</CardTitle>
          <CardDescription>
            PDF or DOCX, up to 5 MB. We&apos;ll identify your skills, experience and the areas
            worth preparing.
          </CardDescription>
        </CardHeader>
      )}
      <CardContent className="grid gap-3">
        <label
          htmlFor={inputId}
          onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            void handle(e.dataTransfer.files[0]);
          }}
          className={cn(
            "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed p-8 text-center transition-colors",
            dragging ? "border-primary bg-muted" : "hover:bg-muted/50",
            upload.isPending && "pointer-events-none opacity-60",
          )}
        >
          {upload.isPending ? (
            <Loader2 className="size-8 animate-spin text-muted-foreground" aria-hidden />
          ) : (
            <FileUp className="size-8 text-muted-foreground" aria-hidden />
          )}
          <span className="font-medium">
            {upload.isPending ? "Uploading…" : "Drop your resume here or click to browse"}
          </span>
          <span className="text-xs text-muted-foreground">PDF or DOCX · max 5 MB</span>
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            accept={ACCEPT}
            className="sr-only"
            aria-label="Resume file"
            onChange={(e) => void handle(e.target.files?.[0])}
          />
        </label>
        {error && (
          <Alert variant="destructive" role="alert">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <ShieldCheck className="size-3.5" aria-hidden />
          Analysed by a local AI model on this machine. You can delete it at any time.
        </p>
        {compact && (
          <Button variant="outline" onClick={() => inputRef.current?.click()} disabled={upload.isPending}>
            Choose file
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
