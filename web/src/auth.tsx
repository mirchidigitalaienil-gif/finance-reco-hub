import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, type ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { Spinner } from "./components/ui";
import { api, ApiError, post, type User } from "./lib/api";

const UserContext = createContext<User | null>(null);
export const CHANGE_PASSWORD = "/account/password";

export function useUser(): User {
  const user = useContext(UserContext);
  if (!user) throw new Error("useUser outside RequireLogin");
  return user;
}

/** Admins and super admins may do everything; only super admins manage users (isSuperAdmin). */
export function can(user: User, role: "maker" | "checker" | "admin") {
  return user.role === "admin" || user.role === "superadmin" || user.role === role;
}

export const isSuperAdmin = (user: User) => user.role === "superadmin";

export function RequireLogin({ children }: { children: ReactNode }) {
  const location = useLocation();
  const me = useQuery({
    queryKey: ["me"],
    queryFn: () => api<User>("/api/auth/me"),
    retry: (count, error) => !(error instanceof ApiError && error.status === 401) && count < 2,
  });
  if (me.isLoading)
    return (
      <div className="flex h-screen items-center justify-center">
        <Spinner />
      </div>
    );
  if (!me.data) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  // An admin set this person's password: they choose their own before anything else (the API insists too).
  if (me.data.must_change_password && location.pathname !== CHANGE_PASSWORD) return <Navigate to={CHANGE_PASSWORD} replace />;
  return <UserContext.Provider value={me.data}>{children}</UserContext.Provider>;
}

export function useLogout() {
  const client = useQueryClient();
  return async () => {
    await post("/api/auth/logout");
    client.clear();
    window.location.assign("/login");
  };
}
