import {
  FileSearch,
  Gauge,
  GitBranch,
  History,
  LayoutDashboard,
  MessageSquareText,
  Settings,
  Sparkles,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";

export interface NavPageDefinition {
  id: string;
  path: string;
  label: string;
  shortTitle: string;
  group: string;
  description: string;
  emptyTitle: string;
  emptyDescription: string;
  plannedPhase: string;
  icon: LucideIcon;
}

export const NAV_PAGES: NavPageDefinition[] = [
  {
    id: "overview",
    path: "/",
    label: "Live Demo",
    shortTitle: "Live Demo",
    group: "Inspect & Govern",
    description: "Side-by-side real source verification, org health, and stored run replays.",
    emptyTitle: "No runs recorded yet",
    emptyDescription: "Click Verify & Re-Heal to check a draft against real source text.",
    plannedPhase: "Live",
    icon: LayoutDashboard,
  },
  {
    id: "dag",
    path: "/provenance-dag",
    label: "Claim Map",
    shortTitle: "Claim Map",
    group: "Inspect & Govern",
    description: "Visual graph showing where every fact came from and what depends on it.",
    emptyTitle: "No claim map yet",
    emptyDescription: "Select a run to trace links between claims, sources, and agents.",
    plannedPhase: "Live",
    icon: GitBranch,
  },
  {
    id: "audit",
    path: "/audit-logs",
    label: "Security Log",
    shortTitle: "Security Log",
    group: "Inspect & Govern",
    description: "Tamper-evident activity log with one-click integrity check.",
    emptyTitle: "No security events yet",
    emptyDescription: "Logins, runs, checks, and fixes are recorded with SHA-256 hash chaining.",
    plannedPhase: "Live",
    icon: FileSearch,
  },
  {
    id: "settings",
    path: "/settings",
    label: "Safety Limits",
    shortTitle: "Safety Limits",
    group: "Inspect & Govern",
    description: "Active mode, verifier independence, kill switch, and caps (no secrets shown).",
    emptyTitle: "Settings unavailable",
    emptyDescription: "Sign in as admin or analyst to inspect live safety guardrails.",
    plannedPhase: "Live",
    icon: Settings,
  },
];

export const CUSTOMER_NAV_PAGES: NavPageDefinition[] = [
  {
    id: "workspace",
    path: "/workspace",
    label: "New Task",
    shortTitle: "New Task",
    group: "Start",
    description: "Ask your AI team to work on your own text, files, or links. Zero fake errors.",
    emptyTitle: "Start your first task",
    emptyDescription: "Type a task and add optional sources to get a checked answer.",
    plannedPhase: "Customer Mode",
    icon: Sparkles,
  },
  {
    id: "my-runs",
    path: "/my-runs",
    label: "Past Runs",
    shortTitle: "Past Runs",
    group: "Start",
    description: "Open, review, or remove your previous tasks and verified answers.",
    emptyTitle: "No past runs yet",
    emptyDescription: "Tasks you run from New Task will appear here.",
    plannedPhase: "Customer Mode",
    icon: History,
  },
  {
    id: "incidents",
    path: "/incidents",
    label: "Issues & Fixes",
    shortTitle: "Issues & Fixes",
    group: "Review & Help",
    description: "Shows real mistakes caught in your runs, before/after text, and how they were fixed.",
    emptyTitle: "No issues found",
    emptyDescription: "Clean runs stay quiet — issues appear only when a real problem is caught.",
    plannedPhase: "Customer Mode",
    icon: TriangleAlert,
  },
  {
    id: "ask",
    path: "/ask",
    label: "Ask AI",
    shortTitle: "Ask AI",
    group: "Review & Help",
    description: "Chat about your own runs — every answer cites real facts from your data.",
    emptyTitle: "Ask about your runs",
    emptyDescription: "Questions are answered only from your stored tasks, sources, and checks.",
    plannedPhase: "Customer Mode",
    icon: MessageSquareText,
  },
  {
    id: "usage",
    path: "/usage",
    label: "Limits & Stats",
    shortTitle: "Limits & Stats",
    group: "Review & Help",
    description: "Runs used, upload/URL limits, and real fix-rate stats for your workspace.",
    emptyTitle: "Stats unavailable",
    emptyDescription: "Sign in to view your workspace limits and summary stats.",
    plannedPhase: "Customer Mode",
    icon: Gauge,
  },
];
