"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Bot, Cloud, Cpu, Loader2, Mic, MicOff, Send, Square, User, Volume2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { type Conversation, errorMessage, type MentorMessage } from "@/lib/api/client";
import { mentorKeys, streamMentorReply } from "@/lib/api/mentor";
import { SpeechPlayer } from "@/lib/voice/player";
import { useVoiceInput } from "@/lib/voice/use-voice-input";
import { cn } from "@/lib/utils";

import { Markdown } from "./markdown";

export const QUICK_PROMPTS = ["Explain it more simply", "Show a short code example",
  "Give me a real-world example", "Quiz me with one question"];

export function ProviderBadge({ provider, model }: { provider: string | null; model: string | null }) {
  if (!provider) return null;
  const cloud = provider !== "ollama" && provider !== "fake";
  const Icon = cloud ? Cloud : Cpu;
  return (
    <Badge variant="outline" className="gap-1 text-[10px] font-normal" title={cloud ? "Answered by a cloud provider (your data was redacted)" : "Answered by the local model"}>
      <Icon className="size-3" aria-hidden />{cloud ? "cloud" : "local"} · {model ?? provider}
    </Badge>
  );
}

type Pending = { user: string; reply: string; provider: string | null; model: string | null };

export function Chat({ conversation }: { conversation: Conversation }) {
  const qc = useQueryClient();
  const [input, setInput] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const [readingId, setReadingId] = useState<string | null>(null);
  const [player] = useState(() => new SpeechPlayer((on) => { if (!on) setReadingId(null); }));
  const dictation = useVoiceInput({
    language: "en", onText: (t) => setInput((prev) => (prev ? `${prev} ${t}` : t)),
    onSpeechStart: () => player.stop(),
  });
  useEffect(() => () => player.stop(), [player]);
  function readAloud(id: string, text: string) {
    if (readingId === id) { player.stop(); setReadingId(null); return; }
    setReadingId(id);
    void player.speak(text).catch((e: unknown) => { setReadingId(null); toast.error(errorMessage(e)); });
  }
  const bottomRef = useRef<HTMLDivElement>(null);
  const messages = conversation.messages ?? [];

  useEffect(() => { bottomRef.current?.scrollIntoView?.({ block: "end" }); }, [messages.length, pending?.reply]);

  async function send(text: string) {
    const content = text.trim();
    if (!content || pending) return;
    setInput("");
    setPending({ user: content, reply: "", provider: null, model: null });
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamMentorReply(conversation.id, content, (e) => {
        if (e.event === "token") setPending((p) => p && { ...p, reply: p.reply + e.data.text });
        if (e.event === "done") setPending((p) => p && { ...p, provider: e.data.provider, model: e.data.model });
        if (e.event === "error") toast.error(e.data.detail);
      }, controller.signal);
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) toast.error(errorMessage(e));
    } finally {
      abortRef.current = null;
      await qc.invalidateQueries({ queryKey: mentorKeys.conversation(conversation.id) });
      void qc.invalidateQueries({ queryKey: mentorKeys.list });
      setPending(null);
    }
  }

  const bubbles: (MentorMessage | { id: string; role: string; content: string; status: string;
    provider: string | null; model: string | null; streaming?: boolean })[] = [...messages];
  if (pending) {
    bubbles.push({ id: "pending-user", role: "user", content: pending.user, status: "complete", provider: null, model: null });
    bubbles.push({ id: "pending-reply", role: "assistant", content: pending.reply, status: "complete",
      provider: pending.provider, model: pending.model, streaming: true });
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto p-4" aria-live="polite">
        {bubbles.length === 0 && (
          <p className="mt-10 text-center text-sm text-muted-foreground">
            Ask anything: a concept, a comparison, an example, or to be quizzed.
            {conversation.topic_title && <> This chat is about <strong>{conversation.topic_title}</strong>.</>}
          </p>
        )}
        <ol className="grid gap-4">
          {bubbles.map((m) => {
            const mine = m.role === "user";
            const streaming = "streaming" in m && m.streaming;
            return (
              <li key={m.id} className={cn("flex gap-2.5", mine && "flex-row-reverse")}>
                <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-muted" aria-hidden>
                  {mine ? <User className="size-4" /> : <Bot className="size-4" />}
                </span>
                <div className={cn("grid min-w-0 max-w-[85%] gap-1.5 rounded-xl px-3.5 py-2.5",
                  mine ? "bg-primary text-primary-foreground" : "border bg-card")}>
                  <span className="sr-only">{mine ? "You" : "Mentor"}:</span>
                  {mine ? <p className="text-sm whitespace-pre-wrap">{m.content}</p>
                    : m.content ? <Markdown>{m.content}</Markdown>
                      : <Loader2 className="size-4 animate-spin text-muted-foreground" aria-label="Thinking" />}
                  {!mine && !streaming && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      <ProviderBadge provider={m.provider} model={m.model} />
                      {m.content && (
                        <Button size="xs" variant="ghost" aria-pressed={readingId === m.id}
                          aria-label={readingId === m.id ? "Stop reading" : "Read aloud"}
                          onClick={() => readAloud(m.id, m.content)}>
                          <Volume2 data-icon="inline-start" />{readingId === m.id ? "Stop" : "Read aloud"}
                        </Button>
                      )}
                      {m.status !== "complete" && (
                        <Badge variant="destructive" className="text-[10px]">{m.status === "partial" ? "interrupted" : "failed"}</Badge>
                      )}
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
        <div ref={bottomRef} />
      </div>
      <div className="grid gap-2 border-t p-3">
        <div className="flex flex-wrap gap-1.5">
          {QUICK_PROMPTS.map((q) => (
            <button key={q} type="button" disabled={Boolean(pending) || messages.length === 0}
              onClick={() => void send(q)}
              className="rounded-full border px-2.5 py-1 text-xs text-muted-foreground hover:bg-muted disabled:opacity-40">
              {q}
            </button>
          ))}
        </div>
        <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); void send(input); }}>
          <Textarea aria-label="Message the mentor" rows={2} maxLength={4000} value={input}
            placeholder="Ask the mentor… (Enter to send, Shift+Enter for a new line)"
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(input); } }} />
          <Button type="button" variant={dictation.listening ? "default" : "outline"}
            aria-label={dictation.listening ? "Stop dictation" : "Dictate with your voice"}
            aria-pressed={dictation.listening} disabled={Boolean(pending)}
            onClick={() => void (dictation.listening ? dictation.stop() : dictation.start())}>
            {dictation.state === "loading" || dictation.state === "transcribing"
              ? <Loader2 className="animate-spin" /> : dictation.listening ? <MicOff /> : <Mic />}
          </Button>
          {pending ? (
            <Button type="button" variant="outline" onClick={() => abortRef.current?.abort()} aria-label="Stop generating">
              <Square />
            </Button>
          ) : (
            <Button type="submit" disabled={!input.trim()} aria-label="Send"><Send /></Button>
          )}
        </form>
        <p className="text-[11px] text-muted-foreground">AI answers can be wrong. Verify important details.</p>
      </div>
    </div>
  );
}
