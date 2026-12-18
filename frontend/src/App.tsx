import * as React from "react"

import { AppShell } from "@/components/app-sidebar"
import { TabBar, tabHref, type BookTab } from "@/components/tab-bar"
import { Toaster } from "@/components/ui/toast"
import { TooltipProvider } from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"
import { LibraryPage } from "@/pages/library"
import { ReaderPage } from "@/pages/reader"
import { SettingsPage } from "@/pages/settings"
import { TrashPage } from "@/pages/trash"

const TABS_KEY = "rebind.tabs"

function loadTabs(): BookTab[] {
  try {
    const t = JSON.parse(localStorage.getItem(TABS_KEY) ?? "[]")
    return Array.isArray(t) ? t.filter((x) => typeof x?.id === "string") : []
  } catch {
    return []
  }
}

// #/book/{id}/{part?}/{anchor?}
function bookOf(hash: string): BookTab | null {
  const m = hash.match(/^#\/book\/([^/]+)(?:\/([^/]+))?(?:\/([^/]+))?/)
  return m
    ? {
        id: m[1],
        part: m[2] && decodeURIComponent(m[2]),
        anchor: m[3] && decodeURIComponent(m[3]),
      }
    : null
}

type Nav = {
  hash: string
  tabs: BookTab[]
  // the home tab returns to whichever of library / trash / settings was last shown
  home: string
}

/** Follow an address change: the book in it becomes (or updates) its tab. */
function navigate(s: Nav, hash: string): Nav {
  const open = bookOf(hash)
  if (!open) return { ...s, hash, home: hash || "#/" }
  const cur = s.tabs.find((t) => t.id === open.id)
  if (!cur) return { ...s, hash, tabs: [...s.tabs, open] }
  // a bare #/book/{id} (library card, recent list) resumes where that tab was
  if (!open.part || (cur.part === open.part && cur.anchor === open.anchor)) {
    return { ...s, hash }
  }
  return { ...s, hash, tabs: s.tabs.map((t) => (t.id === open.id ? open : t)) }
}

function App() {
  const [nav, setNav] = React.useState(() =>
    navigate({ hash: "", tabs: loadTabs(), home: "#/" }, location.hash)
  )
  React.useEffect(() => {
    const onChange = () => setNav((s) => navigate(s, location.hash))
    addEventListener("hashchange", onChange)
    return () => removeEventListener("hashchange", onChange)
  }, [])
  const { hash, tabs, home: homeHref } = nav

  React.useEffect(() => {
    localStorage.setItem(TABS_KEY, JSON.stringify(tabs))
  }, [tabs])

  const open = bookOf(hash)
  const route =
    hash === "#/settings"
      ? "settings"
      : hash === "#/trash"
        ? "trash"
        : "library"
  const active = open?.id ?? null
  const close = (id: string) => {
    const i = tabs.findIndex((t) => t.id === id)
    const rest = tabs.filter((t) => t.id !== id)
    setNav((s) => ({ ...s, tabs: rest }))
    if (id === active) {
      const next = rest[Math.min(i, rest.length - 1)]
      location.hash = next ? tabHref(next) : homeHref
    }
  }

  return (
    <TooltipProvider>
      <Toaster>
        <TabBar
          tabs={tabs}
          active={active}
          homeHref={homeHref}
          onClose={close}
        />
        {!open && (
          <AppShell route={route}>
            {route === "settings" ? (
              <SettingsPage />
            ) : route === "trash" ? (
              <TrashPage />
            ) : (
              <LibraryPage />
            )}
          </AppShell>
        )}
        {/* open books stay mounted so switching tabs keeps each one's place */}
        {/* invisible, not display:none: a book still typesetting needs real sizes */}
        <div
          className={cn(
            "fixed inset-x-0 top-(--tabbar-h) bottom-0",
            !open && "invisible"
          )}
          inert={!open}
        >
          {tabs.map((t) => {
            const on = t.id === active
            return (
              <div
                key={t.id}
                className={cn("absolute inset-0", !on && "invisible")}
                inert={!on}
              >
                <ReaderPage id={t.id} part={t.part} anchor={t.anchor} />
              </div>
            )
          })}
        </div>
      </Toaster>
    </TooltipProvider>
  )
}

export default App
