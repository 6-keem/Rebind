import * as React from "react"
import { BookOpenIcon, HouseIcon, XIcon } from "lucide-react"

import { api, type BookSummary } from "@/lib/api"
import { cn } from "@/lib/utils"
import { t } from "@/lib/i18n"

export type BookTab = { id: string; part?: string; anchor?: string }

export const tabHref = (t: BookTab) =>
  `#/book/${t.id}${t.part ? "/" + encodeURIComponent(t.part) : ""}${
    t.anchor ? "/" + encodeURIComponent(t.anchor) : ""
  }`

/** Home plus one tab per open book. Empty space drags the window in the desktop app. */
export function TabBar({
  tabs,
  active,
  homeHref,
  onClose,
}: {
  tabs: BookTab[]
  active: string | null
  homeHref: string
  onClose: (id: string) => void
}) {
  const [books, setBooks] = React.useState<Record<string, BookSummary>>({})
  const ids = tabs.map((t) => t.id).join(",")
  // refetched on every switch too, so a rename shows up in the tab
  React.useEffect(() => {
    if (!ids) return
    api
      .books()
      .then((list) => setBooks(Object.fromEntries(list.map((b) => [b.id, b]))))
      .catch(() => {})
  }, [ids, active])

  return (
    <nav
      aria-label={t("탭")}
      data-tauri-drag-region
      className="sticky top-0 z-30 flex h-(--tabbar-h) shrink-0 items-center gap-1 bg-sidebar pr-2 pl-(--tabbar-inset) select-none"
    >
      <a
        href={homeHref}
        aria-label={t("홈")}
        aria-current={active === null ? "page" : undefined}
        className={cn(
          "grid size-8 shrink-0 place-items-center rounded-lg text-muted-foreground transition-colors outline-none hover:bg-accent hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50",
          active === null && "bg-accent text-foreground"
        )}
      >
        <HouseIcon className="size-4" />
      </a>
      <div
        data-tauri-drag-region
        className="flex h-full min-w-0 flex-1 [scrollbar-width:none] items-center gap-1 overflow-x-auto"
      >
        {tabs.map((tab) => {
          const b = books[tab.id]
          const on = tab.id === active
          return (
            <div
              key={tab.id}
              className={cn(
                // every tab is its own outlined pill so neighbouring titles don't run together
                "group/tab relative flex h-8 max-w-56 min-w-28 flex-1 items-center rounded-lg border text-sm transition-colors",
                on
                  ? "border-foreground/20 bg-background text-foreground"
                  : "border-border text-muted-foreground hover:bg-accent hover:text-foreground"
              )}
              // middle-click closes, as in a browser
              onAuxClick={(e) => e.button === 1 && onClose(tab.id)}
            >
              <a
                href={tabHref(tab)}
                aria-current={on ? "page" : undefined}
                title={b?.title}
                className="flex h-full min-w-0 flex-1 items-center gap-2 rounded-[inherit] pr-7 pl-2.5 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
              >
                {b?.cover ? (
                  <img
                    src={`${b.cover}?v=${b.edited ?? ""}`}
                    alt=""
                    className="h-4 w-3 shrink-0 rounded-[2px] object-cover"
                  />
                ) : (
                  <BookOpenIcon className="size-3.5 shrink-0" />
                )}
                <span className="truncate">{b?.title ?? "…"}</span>
              </a>
              <button
                type="button"
                aria-label={t("탭 닫기")}
                onClick={() => onClose(tab.id)}
                className={cn(
                  "absolute right-1.5 grid size-5 place-items-center rounded-md text-muted-foreground opacity-0 transition-opacity outline-none group-hover/tab:opacity-100 hover:bg-muted hover:text-foreground focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring/50 pointer-coarse:opacity-100",
                  on && "opacity-100"
                )}
              >
                <XIcon className="size-3.5" />
              </button>
            </div>
          )
        })}
      </div>
    </nav>
  )
}
