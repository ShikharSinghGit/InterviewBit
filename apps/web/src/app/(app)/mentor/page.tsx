"use client";

import { MessageSquarePlus, Trash2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";

import { Chat } from "@/components/mentor/chat";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useConversation, useConversations, useCreateConversation, useDeleteConversation } from "@/lib/api/mentor";
import { cn } from "@/lib/utils";

function MentorInner() {
  const params = useSearchParams();
  const router = useRouter();
  const conversations = useConversations();
  const create = useCreateConversation();
  const remove = useDeleteConversation();
  const [selected, setSelected] = useState<string | null>(null);
  const handledTopic = useRef<string | null>(null);
  const list = conversations.data ?? [];
  const activeId = selected ?? list[0]?.id ?? null;
  const active = useConversation(activeId);

  // Deep link from a kit topic: /mentor?topic=<id> starts a topic-focused conversation once.
  const topicId = params.get("topic");
  useEffect(() => {
    if (!topicId || handledTopic.current === topicId) return;
    handledTopic.current = topicId;
    create.mutate({ topic_id: topicId }, {
      onSuccess: (c) => { setSelected(c.id); router.replace("/mentor"); },
    });
  }, [topicId, create, router]);

  async function newChat() {
    const c = await create.mutateAsync({});
    setSelected(c.id);
  }

  return (
    <div className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">AI mentor</h1>
        <p className="mt-1 text-muted-foreground">Ask about any concept. Answers use your target and preparation kit.</p>
      </div>
      <div className="grid h-[70vh] min-h-[480px] overflow-hidden rounded-xl border md:grid-cols-[240px_1fr]">
        <aside className="flex min-h-0 flex-col border-b md:border-r md:border-b-0" aria-label="Conversations">
          <div className="p-2">
            <Button className="w-full" variant="outline" onClick={() => void newChat()} disabled={create.isPending}>
              <MessageSquarePlus data-icon="inline-start" /> New chat
            </Button>
          </div>
          <ul className="min-h-0 flex-1 overflow-y-auto p-2 pt-0">
            {conversations.isPending && <Skeleton className="h-8" />}
            {list.map((c) => (
              <li key={c.id} className="group flex items-center gap-1">
                <button type="button" onClick={() => setSelected(c.id)} aria-current={c.id === activeId ? "true" : undefined}
                  className={cn("min-w-0 flex-1 truncate rounded-md px-2 py-1.5 text-left text-sm",
                    c.id === activeId ? "bg-muted font-medium" : "text-muted-foreground hover:bg-muted/60")}>
                  {c.title}
                </button>
                <Button size="icon-xs" variant="ghost" aria-label={`Delete conversation ${c.title}`}
                  className="opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
                  onClick={() => window.confirm("Delete this conversation? This can't be undone.")
                    && remove.mutate(c.id, { onSuccess: () => setSelected(null) })}>
                  <Trash2 />
                </Button>
              </li>
            ))}
          </ul>
        </aside>
        <section className="min-h-0" aria-label="Chat">
          {activeId && active.data ? (
            <Chat key={activeId} conversation={active.data} />
          ) : list.length === 0 && !conversations.isPending ? (
            <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
              <p className="text-sm text-muted-foreground">Start a conversation with your mentor.</p>
              <Button onClick={() => void newChat()} disabled={create.isPending}>
                <MessageSquarePlus data-icon="inline-start" /> New chat
              </Button>
            </div>
          ) : <Skeleton className="m-4 h-32" />}
        </section>
      </div>
    </div>
  );
}

export default function MentorPage() {
  return <Suspense><MentorInner /></Suspense>;
}
