import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ResolveX - AI incident resolution",
  description: "AI-powered incident knowledge base: hybrid retrieval, grounded resolutions, triage, L1-L3 agents and ITSM workflow",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen">{children}</body>
    </html>
  );
}
