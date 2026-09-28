"use client";

import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { api } from "@/lib/api";

export interface User { username: string; role: "engineer" | "admin"; full_name: string; via: string; tier: "L1" | "L2" | "L3" | null }
interface Ctx { user: User | null; loading: boolean; logout: () => Promise<void>; refresh: () => void }

const AuthContext = createContext<Ctx>({ user: null, loading: true, logout: async () => {}, refresh: () => {} });

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const refresh = useCallback(() => {
    api<User>("auth/me").then(setUser).catch(() => setUser(null)).finally(() => setLoading(false));
  }, []);
  useEffect(() => { refresh(); }, [refresh]);
  const logout = async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    window.location.href = "/login";
  };
  return <AuthContext.Provider value={{ user, loading, logout, refresh }}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
