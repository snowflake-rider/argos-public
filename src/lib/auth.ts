export type User = { id: string; name: string; email: string }
export type AuthSession = { clientId: string | null; nonce: string | null; user: User | null }

export async function readSession(): Promise<AuthSession> {
  const response = await fetch("/api/auth/session", { cache: "no-store" })
  if (!response.ok) throw new Error("Could not load sign-in. Please try again.")
  return response.json()
}

export async function signIn(credential: string): Promise<User> {
  const response = await fetch("/api/auth/google", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ credential }),
  })
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || "Could not sign in. Please try again.")
  return result.user
}

export async function signOut() {
  const response = await fetch("/api/auth/logout", { method: "POST" })
  if (!response.ok) throw new Error("Could not sign out. Please try again.")
  window.google?.accounts.id.disableAutoSelect()
}
