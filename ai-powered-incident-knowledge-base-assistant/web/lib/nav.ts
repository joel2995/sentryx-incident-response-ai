import { BookCheck, BookPlus, FlaskConical, Gauge, LineChart, MessageCircleQuestion, MessagesSquare, Route, ScrollText, Search, Server, Ticket, Users, Workflow } from "lucide-react";

export interface NavItem { href: string; label: string; icon: typeof Search; group: string; admin?: boolean; keywords?: string }

export const NAV: NavItem[] = [
  { href: "/", label: "Ask", icon: MessageCircleQuestion, group: "", keywords: "home search question" },
  { href: "/resolve", label: "Resolve", icon: Search, group: "Support workflow", keywords: "answer fix similar incidents" },
  { href: "/tickets", label: "Tickets", icon: Ticket, group: "Support workflow", keywords: "queue sla cases mine tier" },
  { href: "/triage", label: "Triage", icon: Route, group: "Support workflow", keywords: "classify priority route" },
  { href: "/agents", label: "Escalate (L1 → L3)", icon: Workflow, group: "Support workflow", keywords: "agents handoff rca a2a" },
  { href: "/kb/propose", label: "Propose article", icon: BookPlus, group: "Support workflow", keywords: "knowledge base new article write" },
  { href: "/insights", label: "Insights", icon: LineChart, group: "Support workflow", keywords: "analytics trends major incident" },
  { href: "/admin", label: "Overview", icon: Gauge, group: "Administration", admin: true, keywords: "kpi dashboard admin" },
  { href: "/admin/knowledge", label: "Knowledge base", icon: BookCheck, group: "Administration", admin: true, keywords: "approve publish gaps drafts" },
  { href: "/evaluation", label: "Evaluation", icon: FlaskConical, group: "Administration", admin: true, keywords: "metrics ndcg mrr" },
  { href: "/feedback", label: "Feedback", icon: MessagesSquare, group: "Administration", admin: true, keywords: "ratings outcomes" },
  { href: "/admin/users", label: "Users & roles", icon: Users, group: "Administration", admin: true, keywords: "accounts rbac" },
  { href: "/admin/audit", label: "Audit log", icon: ScrollText, group: "Administration", admin: true, keywords: "activity history compliance" },
  { href: "/admin/system", label: "System", icon: Server, group: "Administration", admin: true, keywords: "health llm config reindex" },
];
