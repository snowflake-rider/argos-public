import { lazy, Suspense, useEffect, useState } from "react"
import {
  ArrowUpRight,
  Bike,
  CircleDot,
  House,
  LogOut,
  Route,
  Settings,
  UserRound,
} from "lucide-react"

import { DataConnection } from "@/components/data-connection"
import { GpsStatus } from "@/components/gps-status"
import { useLiveGps } from "@/hooks/use-live-gps"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import type { User } from "@/lib/auth"

const RoutePlanner = lazy(() => import("@/components/route-planner"))

const views = [
  { value: "home", label: "Home", icon: House },
  { value: "routes", label: "Routes", icon: Route },
  { value: "record", label: "Record", icon: CircleDot },
  { value: "profile", label: "Profile", icon: UserRound },
  { value: "settings", label: "Settings", icon: Settings },
] as const

type View = (typeof views)[number]["value"]

function readView(): View {
  const value = window.location.hash.slice(1)
  return views.some((item) => item.value === value) ? (value as View) : "routes"
}

type Props = {
  user: User
  onSignOut: () => void
  busy: boolean
  authError: string
}

export default function AppShell(props: Props) {
  const { user, onSignOut, busy, authError } = props
  const [view, setView] = useState<View>(readView)
  const live = useLiveGps()
  const firstName = user.name.trim().split(/\s+/)[0] || "rider"

  useEffect(() => {
    const syncView = () => {
      setView(readView())
      window.scrollTo({ top: 0, behavior: "instant" })
    }
    window.addEventListener("hashchange", syncView)
    return () => window.removeEventListener("hashchange", syncView)
  }, [])

  function openView(value: unknown) {
    if (!views.some((item) => item.value === value)) return
    setView(value as View)
    window.location.hash = value as View
    window.scrollTo({ top: 0, behavior: "instant" })
  }

  return (
    <Tabs
      value={view}
      onValueChange={openView}
      className="app-shell planner"
      data-view={view}
    >
      {view !== "routes" && (
        <header className="planner-header">
          <a
            className="planner-brand"
            href="/"
            aria-label="Argos home"
            onClick={(event) => {
              event.preventDefault()
              openView("home")
            }}
          >
            <span className="brand-mark" aria-hidden="true">
              A
            </span>
            argos
            <span className="brand-divider" aria-hidden="true" />
            <span className="brand-caption">Ride your own way.</span>
          </a>
          <Badge variant="secondary">
            <Bike data-icon="inline-start" />
            Cycling
          </Badge>
        </header>
      )}

      <TabsContent value="home" className="app-tab-panel">
        <main className="app-page" aria-labelledby="home-title">
          <div className="app-page-heading">
            <p className="app-eyebrow">LET’S GET OUT THERE</p>
            <h1 id="home-title">Hey, {firstName}.</h1>
            <p>Your next ride starts here.</p>
          </div>
          <section className="home-ride-hero" aria-labelledby="ride-hero-title">
            <Bike
              className="home-ride-art"
              aria-hidden="true"
              strokeWidth={1}
            />
            <div className="home-ride-copy">
              <p className="app-eyebrow">MAKE ROOM FOR A RIDE</p>
              <h2 id="ride-hero-title">
                Where to
                <br />
                today?
              </h2>
              <p>Find your way, one turn at a time.</p>
              <Button size="lg" onClick={() => openView("routes")}>
                Plan a ride
                <ArrowUpRight data-icon="inline-end" />
              </Button>
            </div>
          </section>
          <section aria-label="Live Pi GPS">
            <GpsStatus live={live} />
          </section>
          <div className="app-card-grid">
            <Card>
              <CardHeader>
                <CardTitle>Ready when you are</CardTitle>
                <CardDescription>
                  Choose your start and destination. Explore the route before
                  heading out.
                </CardDescription>
              </CardHeader>
              <CardFooter>
                <Button variant="ghost" onClick={() => openView("routes")}>
                  <Route data-icon="inline-start" />
                  Open Routes
                </Button>
              </CardFooter>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Your riding space</CardTitle>
                <CardDescription>
                  Your profile, account, and connection are all a tap away.
                </CardDescription>
              </CardHeader>
              <CardFooter>
                <Button variant="ghost" onClick={() => openView("profile")}>
                  <UserRound data-icon="inline-start" />
                  View profile
                </Button>
              </CardFooter>
            </Card>
          </div>
        </main>
      </TabsContent>

      <TabsContent value="routes" keepMounted className="app-tab-panel">
        <Suspense
          fallback={
            <div className="planner-loading" role="status">
              Opening your route planner…
            </div>
          }
        >
          <RoutePlanner live={live} />
        </Suspense>
      </TabsContent>

      <TabsContent value="record" className="app-tab-panel">
        <main className="app-page" aria-labelledby="record-title">
          <div className="app-page-heading">
            <p className="app-eyebrow">EVERY RIDE HAS A STORY</p>
            <h1 id="record-title">Record</h1>
            <p>A place for the miles you make.</p>
          </div>
          <section aria-label="Live Pi GPS">
            <GpsStatus live={live} />
          </section>
          <Card>
            <CardHeader>
              <CardTitle>Ride recording</CardTitle>
              <CardDescription>
                A home for your future activities.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Empty className="record-empty">
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <CircleDot />
                  </EmptyMedia>
                  <EmptyTitle>Ride recording is coming soon</EmptyTitle>
                  <EmptyDescription>
                    Starting, stopping, and saving rides from the webapp isn’t
                    available yet. You can plan your next ride in Routes.
                  </EmptyDescription>
                </EmptyHeader>
                <EmptyContent>
                  <Badge variant="secondary">Coming soon</Badge>
                  <Button variant="outline" onClick={() => openView("routes")}>
                    <Route data-icon="inline-start" />
                    Plan a route
                  </Button>
                </EmptyContent>
              </Empty>
            </CardContent>
          </Card>
        </main>
      </TabsContent>

      <TabsContent value="profile" className="app-tab-panel">
        <main className="app-page" aria-labelledby="profile-title">
          <div className="app-page-heading">
            <p className="app-eyebrow">YOUR RIDING SPACE</p>
            <h1 id="profile-title">Profile</h1>
          </div>
          <Card>
            <CardHeader>
              <div className="profile-monogram" aria-hidden="true">
                {firstName.slice(0, 1).toUpperCase()}
              </div>
              <CardTitle>{user.name}</CardTitle>
              <CardDescription>{user.email}</CardDescription>
            </CardHeader>
            <CardContent>
              <Badge variant="secondary">Signed in with Google</Badge>
              <dl className="settings-details mt-6">
                <div>
                  <dt>Activity</dt>
                  <dd>Cycling</dd>
                </div>
                <div>
                  <dt>GPS device</dt>
                  <dd>{live.device}</dd>
                </div>
              </dl>
            </CardContent>
            <CardFooter>
              <Button variant="outline" onClick={() => openView("settings")}>
                <Settings data-icon="inline-start" />
                Account settings
              </Button>
            </CardFooter>
          </Card>
        </main>
      </TabsContent>

      <TabsContent value="settings" className="app-tab-panel">
        <main className="app-page" aria-labelledby="settings-title">
          <div className="app-page-heading">
            <p className="app-eyebrow">SET UP FOR YOUR RIDE</p>
            <h1 id="settings-title">Settings</h1>
          </div>
          <Card>
            <CardHeader>
              <CardTitle>Map &amp; routing</CardTitle>
              <CardDescription>Your current map preferences.</CardDescription>
            </CardHeader>
            <CardContent>
              <dl className="settings-details">
                <div>
                  <dt>Activity</dt>
                  <dd>Cycling</dd>
                </div>
                <div>
                  <dt>Distance units</dt>
                  <dd>Kilometers</dd>
                </div>
              </dl>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Data connection</CardTitle>
              <CardDescription>
                Check that Argos can reach your server.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <DataConnection />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Account</CardTitle>
              <CardDescription>{user.email}</CardDescription>
            </CardHeader>
            <CardFooter>
              <Button variant="outline" onClick={onSignOut} disabled={busy}>
                <LogOut data-icon="inline-start" />
                {busy ? "Signing out…" : "Sign out"}
              </Button>
            </CardFooter>
          </Card>
          {authError && (
            <Alert variant="destructive">
              <AlertTitle>Could not sign out</AlertTitle>
              <AlertDescription>{authError}</AlertDescription>
            </Alert>
          )}
        </main>
      </TabsContent>

      <nav className="app-tab-dock" aria-label="Primary navigation">
        <TabsList variant="dock" aria-label="Argos views">
          {views.map(({ value, label, icon: Icon }) => (
            <TabsTrigger key={value} value={value}>
              <Icon aria-hidden="true" />
              <span>{label}</span>
            </TabsTrigger>
          ))}
        </TabsList>
      </nav>
    </Tabs>
  )
}
