"use client";

import { BookPlus } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import ArticleForm from "@/components/ArticleForm";
import { Card, DataTable, PageHeader, useToast } from "@/components/ui";
import { api } from "@/lib/api";

interface Candidate { id: number; ts: string; status: string; reviewed_by: string | null; review_note: string | null;
  published_incident_id: string | null; source: string; payload: Record<string, string> }

export default function ProposePage() {
  const [mine, setMine] = useState<Candidate[]>([]);
  const { toast, toastNode } = useToast();
  const load = useCallback(() => { api<Candidate[]>("api/v1/kb/proposals/mine").then(setMine).catch(() => {}); }, []);
  useEffect(() => { load(); }, [load]);
  const [initial, setInitial] = useState<string | undefined>();
  useEffect(() => { setInitial(new URLSearchParams(window.location.search).get("q") ?? undefined); }, []);

  return (
    <>
      {toastNode}
      <PageHeader title="Propose a knowledge article" icon={<BookPlus size={26} />}
        subtitle={<>Solved something the knowledge base doesn&apos;t cover? Write it up here. A <b>KB admin reviews</b> it (and may edit it) before it is
          <b> published and indexed</b>, so the next engineer finds it. You can also propose an article when resolving a ticket.</>} />
      <ArticleForm key={initial ?? "blank"} mode="propose" initial={initial ? { description: initial } : undefined} onDone={(m) => { toast(m); load(); }} />
      <Card className="mt-6" title="My proposals">
        <DataTable rows={mine.map((c) => ({ id: c.id, title: c.payload.incident_title, from: c.source, status: c.status,
          reviewed_by: c.reviewed_by, published_as: c.published_incident_id, note: c.review_note, submitted: new Date(c.ts).toLocaleString() }))} />
      </Card>
    </>
  );
}
