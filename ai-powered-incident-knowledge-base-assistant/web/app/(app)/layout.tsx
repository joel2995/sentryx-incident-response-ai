import CommandPalette from "@/components/CommandPalette";
import Copilot from "@/components/Copilot";
import Sidebar from "@/components/Sidebar";
import { AuthProvider } from "@/lib/auth";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <AuthProvider>
      <div className="lg:flex">
        <Sidebar />
        <main className="min-w-0 flex-1 px-4 py-6 sm:px-8 lg:py-10">
          <div className="mx-auto max-w-6xl">{children}</div>
        </main>
      </div>
      <CommandPalette />
      <Copilot />
    </AuthProvider>
  );
}
