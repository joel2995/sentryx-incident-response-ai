"use client";

/* Rex on the ticket page: the conversation that travels with this ticket. L1 starts it, L2/L3 pick up where the previous
   tier stopped (facts, steps tried, causes left), the admin turns the finished conversation into knowledge. */
import { Bot } from "lucide-react";
import { useCallback, useState } from "react";
import RexChat, { RexView } from "@/components/RexChat";
import { Button, Card } from "@/components/ui";
import { api } from "@/lib/api";

export default function RexTicketPanel({ ticketId, onChanged }: { ticketId: number; onChanged?: () => void }) {
  const [conv, setConv] = useState<RexView | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const open = useCallback(async () => {
    setLoading(true); setErr(null);
    try { setConv(await api<RexView>(`api/v1/rex/tickets/${ticketId}`)); }
    catch (e) { setErr((e as Error).message); }
    finally { setLoading(false); }
  }, [ticketId]);

  const update = (v: RexView) => {
    const changed = v.status !== conv?.status || v.ticket_id !== conv?.ticket_id;
    setConv(v);
    if (changed) onChanged?.();          // escalated / resolved via Rex -> refresh the ticket above
  };

  return (
    <Card title={<span className="flex items-center gap-2"><Bot size={16} /> Troubleshoot with Rex</span>}>
      {!conv ? (
        <div className="flex flex-wrap items-center justify-between gap-3 text-sm text-ink-2">
          <p className="max-w-md">Rex narrows the cause, guides the fix step by step and keeps track of what was tried - the same conversation
            continues across L1, L2 and L3.</p>
          <Button onClick={open} loading={loading}><Bot size={15} /> Open Rex for this ticket</Button>
          {err && <p className="w-full text-xs text-red-500">{err}</p>}
        </div>
      ) : (
        <div className="-mx-5 -mb-5 h-[560px] border-t border-border"><RexChat conv={conv} onUpdate={update} /></div>
      )}
    </Card>
  );
}
