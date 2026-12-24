export type User = { id: string; name: string; email: string }
export type AuthSession =
  | { user: User; version: string; validUntil: number }
  | { user: null; clientId: string | null; nonce: string | null }

export const sessionChanged = "argos:session-changed"
const versionHeader = "X-Argos-Session-Version"
let active: { version: string | null; invalid?: boolean } = { version: null }
let loading: Promise<AuthSession> | null = null
let checking: AbortController | null = null

// Keep the tab bound to the account it rendered, even if another tab replaces
// the shared HttpOnly cookie. Only the server can authenticate that cookie.
export async function fetchAsUser(
  path: `/api/${string}`,
  options: RequestInit = {}
) {
  const current = active
  if (current.invalid) throw new DOMException("Session changed", "AbortError")
  const headers = new Headers(options.headers)
  if (current.version) headers.set(versionHeader, current.version)
  const response = await fetch(path, {
    ...options,
    headers,
    redirect: "error",
    signal: options.signal ?? AbortSignal.timeout(10_000),
  })
  // Concurrent 401s clear each panel, but trigger only one session check.
  if (current !== active || (current.invalid && response.status !== 401)) {
    await response.body?.cancel()
    throw new DOMException("Session changed", "AbortError")
  }
  if (response.status === 401 && !current.invalid && !options.signal?.aborted) {
    current.invalid = true
    window.dispatchEvent(new Event(sessionChanged))
  }
  return response
}

// Hosting errors may be HTML or empty. Never display a parser diagnostic.
export async function errorMessage(response: Response, fallback: string) {
  const result = await response.json().catch(() => null)
  return typeof result?.error === "string" && result.error.trim()
    ? result.error
    : fallback
}

function signedIn(
  response: Response,
  user: User,
  started: number
): AuthSession {
  const version = response.headers.get(versionHeader)
  const remaining = Number(response.headers.get("X-Argos-Session-Remaining-Ms"))
  // Use the server's remaining lifetime and include round-trip time. The
  // browser clock may be in a different time zone or have a different offset.
  const validUntil = started + remaining
  if (
    !version ||
    !/^[A-Za-z0-9_-]{43}$/.test(version) ||
    !Number.isSafeInteger(remaining) ||
    remaining <= 0 ||
    remaining > 3_600_000 ||
    validUntil <= Date.now() ||
    typeof user?.email !== "string" ||
    !user.email.trim() ||
    typeof user.id !== "string" ||
    !user.id
  )
    throw new Error("Could not verify your sign-in. Please try again.")
  // Keep in-flight replies from a returning tab when its account stayed the same.
  if (active.invalid || active.version !== version) {
    const rejected = active.invalid && active.version === version
    active = { version }
    if (rejected)
      throw new Error("Could not restore your sign-in. Please try again.")
  }
  return {
    user: {
      ...user,
      name: (typeof user.name === "string" && user.name) || "Rider",
    },
    version,
    validUntil,
  }
}

async function loadSession(): Promise<AuthSession> {
  while (true) {
    const controller = new AbortController()
    checking = controller
    const started = Date.now()
    try {
      const response = await fetch("/api/auth/session", {
        cache: "no-store",
        signal: AbortSignal.any([
          controller.signal,
          AbortSignal.timeout(10_000),
        ]),
      })
      if (!response.ok)
        throw new Error("Could not load sign-in. Please try again.")
      const session = await response.json()
      if (controller.signal.aborted) continue
      if (session.user !== null)
        return signedIn(response, session.user, started)
      active = { version: null }
      return session
    } catch (error) {
      if (!controller.signal.aborted) throw error
    }
  }
}

export function readSession(fresh = false): Promise<AuthSession> {
  // Concurrent callers share a nonce and one result. A second tab return
  // supersedes any check made before the cookie could have changed again.
  if (fresh) checking?.abort()
  loading ??= loadSession().finally(() => {
    checking = null
    loading = null
  })
  return loading
}

export async function signIn(credential: string): Promise<AuthSession> {
  const started = Date.now()
  const response = await fetch("/api/auth/google", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ credential }),
    signal: AbortSignal.timeout(15_000),
  })
  if (!response.ok)
    throw new Error(
      await errorMessage(response, "Could not sign in. Please try again.")
    )
  const result = await response.json().catch(() => null)
  return signedIn(response, result?.user, started)
}

export async function signOut() {
  const response = await fetchAsUser("/api/auth/logout", { method: "POST" })
  if (response.status === 401) return false
  if (!response.ok) throw new Error("Could not sign out. Please try again.")
  active.invalid = true
  window.google?.accounts.id.disableAutoSelect()
  return true
}
