import { lazy, Suspense, useCallback, useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { GoogleSignIn } from "@/components/google-sign-in"
import {
  readSession,
  sessionChanged,
  signIn,
  signOut,
  type AuthSession,
} from "@/lib/auth"

const AppShell = lazy(() => import("@/components/app-shell"))

export default function App() {
  const [session, setSession] = useState<AuthSession | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState("")
  const [error, setError] = useState("")

  useEffect(() => {
    let active = true
    const changed = () => void reloadSession()
    window.addEventListener(sessionChanged, changed)
    readSession()
      .then((result) => {
        if (active) setSession(result)
      })
      .catch(() => {
        if (active) setError("Could not load sign-in. Please try again.")
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
      window.removeEventListener(sessionChanged, changed)
    }
  }, [])

  const handleCredential = useCallback(async (credential: string) => {
    setBusy("Signing in…")
    setError("")
    try {
      setSession(await signIn(credential))
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Could not sign in. Please try again."
      )
    } finally {
      setBusy("")
    }
  }, [])

  async function reloadSession(fresh = false) {
    setLoading(true)
    setError("")
    try {
      setSession(await readSession(fresh))
    } catch {
      setSession(null)
      setError("Could not load sign-in. Please try again.")
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!session?.user) return
    // A tab can outlive its cookie, even with all rider polls disabled.
    // Switching browser windows may change focus without hiding the page.
    let inactive = document.hidden
    const blur = () => {
      inactive = true
    }
    const check = () => {
      if (document.hidden) {
        inactive = true
        setLoading(true)
      } else if (inactive) {
        inactive = false
        void reloadSession(true)
      }
    }
    const expiry = window.setTimeout(
      () => void reloadSession(true),
      Math.max(0, session.validUntil - Date.now())
    )
    document.addEventListener("visibilitychange", check)
    window.addEventListener("blur", blur)
    window.addEventListener("focus", check)
    return () => {
      window.clearTimeout(expiry)
      document.removeEventListener("visibilitychange", check)
      window.removeEventListener("blur", blur)
      window.removeEventListener("focus", check)
    }
  }, [session])

  async function handleSignOut() {
    setBusy("Signing out…")
    setError("")
    try {
      if (await signOut()) await reloadSession(true)
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Could not sign out. Please try again."
      )
    } finally {
      setBusy("")
    }
  }

  if (session?.user)
    return (
      <Suspense
        fallback={
          <main className="planner-loading" role="status">
            Opening Argos…
          </main>
        }
      >
        {loading && (
          <main className="planner-loading" role="status">
            Checking your sign-in…
          </main>
        )}
        <div hidden={loading}>
          <AppShell
            key={session.version}
            sessionVersion={session.version}
            user={session.user}
            onSignOut={handleSignOut}
            busy={Boolean(busy)}
            authError={error}
          />
        </div>
      </Suspense>
    )

  return (
    <main className="welcome" aria-labelledby="welcome-title">
      <img
        className="welcome-art"
        src="/argos-globe.png"
        alt=""
        fetchPriority="high"
      />
      <div className="welcome-shade" aria-hidden="true" />

      <div className="welcome-content">
        <header className="welcome-copy">
          <p className="welcome-eyebrow">
            <span className="size-1.5 bg-foreground" aria-hidden="true" />
            Welcome to Argos
          </p>
          <h1 id="welcome-title">Argos</h1>
          <p className="welcome-tagline">Smart Riding Experience</p>
        </header>

        <div
          className="welcome-action flex flex-col gap-4"
          aria-busy={loading || Boolean(busy)}
        >
          {loading || busy ? (
            <Button size="welcome" className="w-full" disabled>
              {busy || "Loading…"}
            </Button>
          ) : session?.clientId && session.nonce ? (
            <GoogleSignIn
              clientId={session.clientId}
              nonce={session.nonce}
              onCredential={handleCredential}
            />
          ) : !session ? (
            <Button
              size="welcome"
              className="w-full"
              onClick={() => void reloadSession()}
            >
              Try again
            </Button>
          ) : (
            <>
              <Button size="welcome" className="w-full" disabled>
                <span data-icon="inline-start" aria-hidden="true">
                  G
                </span>
                Continue with Google
              </Button>
              <p className="auth-message" role="status">
                Google sign-in is being set up.
              </p>
            </>
          )}

          {error && (
            <p className="auth-message" role="alert">
              {error}
            </p>
          )}
        </div>
      </div>
    </main>
  )
}
