import * as React from "react"
import {
  BookOpenIcon,
  LibraryIcon,
  PanelLeftOpenIcon,
  SettingsIcon,
  Trash2Icon,
} from "lucide-react"

import { Logo } from "@/components/logo"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarRail,
  SidebarHeader,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { api, type BookSummary } from "@/lib/api"
import { cn } from "@/lib/utils"
import { t } from "@/lib/i18n"

export type AppRoute = "library" | "settings" | "trash"

const RECENT = 5
const WIDTH_KEY = "rebind.sidebarWidth"
const MIN_WIDTH = 200
const MAX_WIDTH = 420
const clampWidth = (w: number) => Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, w))

/** Sidebar layout for every screen except the reader. */
export function AppShell({
  route,
  children,
}: {
  route: AppRoute
  children: React.ReactNode
}) {
  const [recent, setRecent] = React.useState<BookSummary[]>([])
  const [width, setWidth] = React.useState(() =>
    clampWidth(Number(localStorage.getItem(WIDTH_KEY)) || 256)
  )
  React.useEffect(() => {
    localStorage.setItem(WIDTH_KEY, String(width))
  }, [width])
  React.useEffect(() => {
    let alive = true
    api
      .books()
      .then((books) => {
        if (!alive) return
        setRecent(
          books
            .filter((b) => b.opened)
            .sort((a, b) => (b.opened ?? 0) - (a.opened ?? 0))
            .slice(0, RECENT)
        )
      })
      .catch(() => {})
    return () => {
      alive = false
    }
  }, [route])

  return (
    <SidebarProvider
      style={{ "--sidebar-width": `${width}px` } as React.CSSProperties}
    >
      <Sidebar variant="inset" collapsible="icon">
        <SidebarHeader className="pb-0">
          <SidebarBrand />
        </SidebarHeader>
        <SidebarContent>
          <SidebarGroup>
            <SidebarMenu>
              <NavItem
                href="#/"
                active={route === "library"}
                icon={<LibraryIcon />}
                label={t("보관함")}
              />
            </SidebarMenu>
          </SidebarGroup>
          {recent.length > 0 && (
            // collapsed, only the covers remain (the title shows as a tooltip)
            <SidebarGroup>
              <SidebarGroupLabel>{t("최근 본 책")}</SidebarGroupLabel>
              <SidebarMenu>
                {recent.map((b) => (
                  <NavItem
                    key={b.id}
                    href={`#/book/${b.id}`}
                    icon={
                      b.cover ? (
                        <img
                          src={`${b.cover}?v=${b.edited ?? ""}`}
                          alt=""
                          className="h-5 w-4 shrink-0 rounded-[3px] object-cover"
                        />
                      ) : (
                        <BookOpenIcon />
                      )
                    }
                    label={b.title}
                  />
                ))}
              </SidebarMenu>
            </SidebarGroup>
          )}
        </SidebarContent>
        <SidebarFooter>
          <SidebarMenu>
            <NavItem
              href="#/trash"
              active={route === "trash"}
              icon={<Trash2Icon />}
              label={t("휴지통")}
            />
            <NavItem
              href="#/settings"
              active={route === "settings"}
              icon={<SettingsIcon />}
              label={t("설정")}
            />
          </SidebarMenu>
        </SidebarFooter>
        <ResizeRail width={width} onResize={setWidth} />
      </Sidebar>
      <SidebarInset className="min-w-0">{children}</SidebarInset>
    </SidebarProvider>
  )
}

/**
 * Expanded: logo + name, with the collapse button on the right.
 * Collapsed: only the logo, which turns into the expand button on hover.
 * (Collapsed, the row keeps its full width and is clipped, so the right-hand button is hidden.)
 */
function SidebarBrand() {
  const { state, toggleSidebar } = useSidebar()
  const collapsed = state === "collapsed"
  return (
    <div className="flex h-8 items-center">
      <Tooltip>
        <TooltipTrigger
          render={<button type="button" />}
          tabIndex={collapsed ? 0 : -1}
          aria-label={t("사이드바 펼치기")}
          aria-hidden={!collapsed}
          onClick={() => collapsed && toggleSidebar()}
          className={cn(
            "group/logo relative grid size-8 shrink-0 place-items-center rounded-lg outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
            collapsed
              ? "cursor-pointer hover:bg-sidebar-accent"
              : "cursor-default"
          )}
        >
          <Logo
            className={cn(
              "size-5 transition-[opacity,scale] duration-200 ease-out",
              collapsed &&
                "group-hover/logo:scale-75 group-hover/logo:opacity-0 group-focus-visible/logo:scale-75 group-focus-visible/logo:opacity-0"
            )}
          />
          <PanelLeftOpenIcon
            className={cn(
              "absolute size-4 scale-75 opacity-0 transition-[opacity,scale] duration-200 ease-out",
              collapsed &&
                "group-hover/logo:scale-100 group-hover/logo:opacity-100 group-focus-visible/logo:scale-100 group-focus-visible/logo:opacity-100"
            )}
          />
        </TooltipTrigger>
        <TooltipContent side="right" hidden={!collapsed}>
          {t("사이드바 펼치기")}
        </TooltipContent>
      </Tooltip>
      <span className="truncate pl-1 text-lg font-semibold tracking-tight transition-opacity duration-200 ease-in group-data-[collapsible=icon]:opacity-0 group-data-[collapsible=icon]:transition-none">
        Rebind
      </span>
      <SidebarTrigger
        aria-label={t("사이드바 접기")}
        className="ml-auto"
        tabIndex={collapsed ? -1 : 0}
      />
    </div>
  )
}

// marks <html> so index.css drops the width transition while dragging
function setResizing(on: boolean) {
  document.documentElement.toggleAttribute("data-sidebar-resizing", on)
}

/** The sidebar's edge: drag to change the width, click to collapse or expand. */
function ResizeRail({
  width,
  onResize,
}: {
  width: number
  onResize: (w: number) => void
}) {
  const { state, toggleSidebar } = useSidebar()
  const drag = React.useRef<{ x: number; w: number; moved: boolean } | null>(
    null
  )
  const dragged = React.useRef(false)
  return (
    <SidebarRail
      aria-label={t("사이드바 너비 조절")}
      title={t("드래그해서 너비 조절 · 클릭해서 접기/펼치기")}
      onPointerDown={(e) => {
        if (state !== "expanded") return
        drag.current = { x: e.clientX, w: width, moved: false }
        e.currentTarget.setPointerCapture(e.pointerId)
      }}
      onPointerMove={(e) => {
        const d = drag.current
        if (!d) return
        const dx = e.clientX - d.x
        if (!d.moved && Math.abs(dx) < 3) return
        if (!d.moved) {
          d.moved = true
          setResizing(true)
        }
        onResize(clampWidth(d.w + dx))
      }}
      onPointerUp={() => {
        dragged.current = !!drag.current?.moved
        drag.current = null
        setResizing(false)
      }}
      onClick={() => {
        // a drag ends with a click; only a plain click toggles
        if (dragged.current) {
          dragged.current = false
          return
        }
        toggleSidebar()
      }}
    />
  )
}

function NavItem({
  href,
  active,
  icon,
  label,
  className,
}: {
  href: string
  active?: boolean
  icon: React.ReactNode
  label: string
  className?: string
}) {
  const { setOpenMobile } = useSidebar()
  return (
    <SidebarMenuItem>
      <SidebarMenuButton
        isActive={active}
        tooltip={label}
        className={`h-8 ${className ?? ""}`}
        render={
          <a
            href={href}
            aria-current={active ? "page" : undefined}
            onClick={() => setOpenMobile(false)}
          />
        }
      >
        {icon}
        <span>{label}</span>
      </SidebarMenuButton>
    </SidebarMenuItem>
  )
}
