import * as React from "react"
import { ArrowLeftIcon } from "lucide-react"

import { LinkButton } from "@/components/link-button"
import { ReaderDock } from "@/components/reader-dock"
import { StylePanel } from "@/components/style-panel"
import { TranslationButton } from "@/components/translation-menu"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarProvider,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar"
import { Spinner } from "@/components/ui/spinner"
import { toast } from "@/components/ui/toast"
import { api, pdfUrl, TRANSLATION_LANGS, type Book, type Part } from "@/lib/api"
import { t } from "@/lib/i18n"

// fallback page width (183mm) until the frame reports its real pages
const PAGE_W = (183 / 25.4) * 96

const bookHref = (id: string, key: string, anchor?: string) =>
  `#/book/${id}/${key}${anchor ? "/" + anchor : ""}`

export function ReaderPage({
  id,
  part,
  anchor,
}: {
  id: string
  part?: string
  anchor?: string
}) {
  const [book, setBook] = React.useState<Book | null>(null)
  const [failed, setFailed] = React.useState<string | null>(null)
  const [spread, setSpread] = React.useState(true)
  const [zoom, setZoom] = React.useState<number | null>(null)
  const [loading, setLoading] = React.useState(true)
  const [styleOpen, setStyleOpen] = React.useState(false)
  // show the imported translation instead of the original
  const [translated, setTranslated] = React.useState(false)
  // draft=1: the frame shows the unsaved style
  const [preview, setPreview] = React.useState(false)
  // bump to force the frame to load again (after a new style is applied)
  const [version, setVersion] = React.useState(0)
  // re-layout queued by Apply, polled fast until it is ready
  const [applying, setApplying] = React.useState(false)
  const applyPoll = React.useRef({ count: 0, seenBusy: false })

  const frame = React.useRef<HTMLIFrameElement>(null)
  // the PDF view has no HTML to read style values from: while the style panel is open, the part
  // is also laid out live in a hidden frame for that
  const probe = React.useRef<HTMLIFrameElement>(null)
  const stage = React.useRef<HTMLDivElement>(null)
  const fit = React.useRef(1)
  const loadedUrl = React.useRef<string | null>(null)
  const anchorRef = React.useRef(anchor)
  React.useEffect(() => {
    anchorRef.current = anchor
  }, [anchor])

  // ---------------------------------------------------------------- data
  React.useEffect(() => {
    api
      .book(id)
      .then(setBook)
      .catch((e: Error) => setFailed(e.message))
  }, [id])

  // recently opened ordering in the library
  React.useEffect(() => {
    api.opened(id).catch(() => {})
  }, [id])

  const ready = book?.status?.state === "ready"
  React.useEffect(() => {
    if (!book || (ready && !applying)) return
    const timer = setTimeout(
      async () => {
        let fresh: Book
        try {
          fresh = await api.book(id)
        } catch {
          setBook((b) => (b ? { ...b } : b)) // retry on the next tick
          return
        }
        setBook(fresh)
        if (!applying) return
        const p = applyPoll.current
        p.count += 1
        const state = fresh.status?.state
        if (state === "error") {
          setApplying(false)
          toast.add({
            type: "error",
            title: t("조판하지 못했습니다"),
            description:
              fresh.status?.message &&
              t(fresh.status.message, fresh.status.message_vars ?? undefined),
          })
        } else if (state !== "ready") {
          p.seenBusy = true
        } else if (p.seenBusy || p.count >= 3) {
          setApplying(false)
          setPreview(false)
          setVersion((v) => v + 1)
          toast.add({ type: "success", title: t("새 스타일을 적용했습니다") })
        }
      },
      applying ? 1500 : 4000
    )
    return () => clearTimeout(timer)
  }, [book, ready, applying, id])

  const tr = book?.translation
  const hasTr = !!tr?.parts.length

  // check.py --deliver hands a finished translation to the app, which imports it on its own;
  // while a translation folder exists, look for that and switch to the translation when it lands
  const exported = !!tr?.exported
  // the last import already known (undefined until the book loads): only newer ones are news
  const reportAt = React.useRef<number | undefined>(undefined)
  React.useEffect(() => {
    if (book && reportAt.current === undefined)
      reportAt.current = book.translation?.report?.at ?? 0
  }, [book])
  React.useEffect(() => {
    if (!exported || !ready) return
    const timer = setInterval(async () => {
      if (document.visibilityState !== "visible") return
      const fresh = await api.book(id).catch(() => null)
      if (!fresh) return
      setBook(fresh)
      const report = fresh.translation?.report
      if (
        !report ||
        report.at === reportAt.current ||
        reportAt.current === undefined
      )
        return
      reportAt.current = report.at
      const n = report.imported.length
      if (n) {
        setTranslated(true)
        toast.add({
          type: "success",
          title: t("번역본 {n}개 장을 가져왔습니다", { n }),
        })
      } else {
        toast.add({ type: "error", title: t("가져온 장이 없습니다") })
      }
    }, 5000)
    return () => clearInterval(timer)
  }, [exported, ready, id])
  const showTr = translated && hasTr
  // the book as shown: with the translation, its titles, headings and page numbers
  const view = React.useMemo(
    () =>
      book && showTr && tr?.book_parts
        ? {
            ...book,
            title: tr.title ?? book.title,
            parts: tr.book_parts,
            layout: tr.layout,
          }
        : book,
    [book, showTr, tr]
  )
  const layout = view?.layout
  const parts = React.useMemo(
    () =>
      view?.parts.filter((p) => p.kind !== "toc" || layout?.parts?.toc) ?? [],
    [view, layout]
  )
  const key =
    part ||
    (parts.find((p) => p.kind === "chapter") ?? parts[0])?.key ||
    undefined
  const index = parts.findIndex((p) => p.key === key)
  // closing the style panel drops a style that wasn't applied: what's shown is what the PDF has
  const closeStyle = (open: boolean) => {
    setStyleOpen(open)
    if (!open && preview) {
      setPreview(false)
      setVersion((v) => v + 1)
    }
  }
  // the PDF of the saved style (not offered while it is being replaced or a draft is shown)
  const hasPdf = showTr ? !!tr?.has_pdf : !!book?.has_pdf

  // ---------------------------------------------------------------- frame
  const applyView = React.useCallback(() => {
    const doc = frame.current?.contentDocument
    if (!doc?.body) return
    doc.body.classList.toggle("spread", spread)
    const page = doc.querySelector(".pagedjs_page")
    const w = (page && parseFloat(getComputedStyle(page).width)) || PAGE_W
    const avail = (frame.current?.clientWidth ?? 800) - 40
    fit.current = Math.max(
      0.3,
      Math.min(2.5, avail / (w * (spread ? 2 : 1) + 4))
    )
    const z = zoom ?? fit.current
    // scale with a transform, not CSS zoom: zoom shrinks the computed font sizes, and WebKit (the
    // macOS app) then enforces its minimum font size and reflows the text larger than the PDF has it
    const root = doc.documentElement
    root.style.zoom = ""
    root.style.setProperty("--view-zoom", String(z))
    const box = doc.querySelector<HTMLElement>(".pagedjs_pages")
    if (box) {
      const width = spread ? w * 2 + 2 : w
      Object.assign(box.style, {
        width: `${width}px`,
        transformOrigin: "0 0",
        transform: `scale(${z})`,
        marginLeft: `${Math.max(0, (root.clientWidth - width * z) / 2)}px`,
        // the layout box keeps its unscaled size: make the scroll area match the scaled one,
        // with room below the last page so the floating dock never covers it
        marginRight: `${Math.max(0, width * (z - 1))}px`,
        marginBottom: `${box.offsetHeight * (z - 1) + 96}px`,
      })
    }
    // the desk around the paper follows the app theme; pages stay white
    if (stage.current) {
      doc.documentElement.style.background = getComputedStyle(
        stage.current
      ).backgroundColor
    }
  }, [spread, zoom])

  React.useEffect(applyView, [applyView])

  React.useEffect(() => {
    const ro = new ResizeObserver(() => applyView())
    if (stage.current) ro.observe(stage.current)
    const mo = new MutationObserver(() => applyView())
    mo.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["class"],
    })
    return () => {
      ro.disconnect()
      mo.disconnect()
    }
  }, [applyView])

  // trackpad pinch: Chromium sends ctrl+wheel, WebKit (the macOS app) gesture events.
  // Listen on the stage and inside the frame (re-attached on every frame load).
  React.useEffect(() => {
    const el = frame.current
    if (!el) return
    const scale = (f: number) =>
      setZoom((z) => Math.min(3, Math.max(0.25, (z ?? fit.current) * f)))
    let last = 1
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey) return
      e.preventDefault()
      scale(Math.exp(-e.deltaY * 0.01))
    }
    type Gesture = Event & { scale: number }
    const onGestureStart = (e: Event) => {
      e.preventDefault()
      last = 1
    }
    const onGesture = (e: Event) => {
      e.preventDefault()
      const s = (e as Gesture).scale
      scale(s / last)
      last = s
    }
    // keyed by document: the frame's window object survives navigations, its listeners don't
    const attached = new Set<object>()
    const targets: EventTarget[] = []
    const attach = (t: EventTarget | null | undefined, key: object | null) => {
      if (!t || !key || attached.has(key)) return
      attached.add(key)
      targets.push(t)
      t.addEventListener("wheel", onWheel as EventListener, { passive: false })
      t.addEventListener("gesturestart", onGestureStart)
      t.addEventListener("gesturechange", onGesture)
    }
    const onLoad = () => attach(el.contentWindow, el.contentDocument)
    attach(stage.current, stage.current)
    onLoad()
    el.addEventListener("load", onLoad)
    return () => {
      el.removeEventListener("load", onLoad)
      for (const t of targets) {
        t.removeEventListener("wheel", onWheel as EventListener)
        t.removeEventListener("gesturestart", onGestureStart)
        t.removeEventListener("gesturechange", onGesture)
      }
    }
  }, [])

  const scrollTo = React.useCallback((target?: string) => {
    if (!target) return
    frame.current?.contentDocument
      ?.getElementById(target)
      ?.scrollIntoView({ block: "start" })
  }, [])

  // load the part, or just scroll when only the anchor changed
  React.useEffect(() => {
    const win = frame.current?.contentWindow
    if (!key || !win) return
    // the typeset PDF (what is downloaded); an unapplied style can only be shown laid out live
    const mode = preview ? "render" : "view"
    const q = [
      preview && "draft=1",
      showTr && "translated=1",
      version && `v=${version}`,
    ]
      .filter(Boolean)
      .join("&")
    const url = `/books/${id}/${mode}/${encodeURIComponent(key)}${q ? "?" + q : ""}`
    if (loadedUrl.current === url) {
      scrollTo(anchor)
      return
    }
    loadedUrl.current = url
    setLoading(true)
    // replace: keep frame loads out of the browser history
    win.location.replace(url + (anchor ? "#" + anchor : ""))
  }, [id, key, anchor, preview, showTr, version, scrollTo])

  React.useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (e.source !== frame.current?.contentWindow) return
      const m = e.data || {}
      if (m.type === "rendered") {
        setLoading(false)
        applyView()
        const a = anchorRef.current
        if (a) {
          frame.current?.contentDocument
            ?.getElementById(a)
            ?.scrollIntoView({ block: "center" })
        }
      } else if (m.type === "goto") {
        location.hash = bookHref(id, m.part, m.id)
      }
    }
    addEventListener("message", onMessage)
    return () => removeEventListener("message", onMessage)
  }, [applyView, id])

  // ---------------------------------------------------------------- render
  if (failed) {
    return (
      <div className="grid h-full place-items-center p-6">
        <div className="grid justify-items-center gap-3 text-center">
          <p className="text-title">{t("책을 열지 못했습니다")}</p>
          <p className="text-sm text-muted-foreground">{failed}</p>
          <LinkButton variant="outline" href="#/">
            <ArrowLeftIcon />
            {t("보관함")}
          </LinkButton>
        </div>
      </div>
    )
  }

  const zoomBy = (f: number) =>
    setZoom((z) => Math.min(3, Math.max(0.25, (z ?? fit.current) * f)))

  return (
    <SidebarProvider
      className="h-full min-h-0"
      style={{ "--sidebar-width": "19rem" } as React.CSSProperties}
    >
      <Sidebar variant="inset">
        <SidebarHeader className="gap-3 pt-3">
          <div className="flex items-center justify-between">
            <LinkButton variant="ghost" size="sm" className="w-fit" href="#/">
              <ArrowLeftIcon />
              {t("보관함")}
            </LinkButton>
            <SidebarTrigger aria-label={t("목차 닫기")} />
          </div>
          {book && (
            <div className="grid gap-0.5 px-2">
              <div className="text-title">{view?.title}</div>
              {book.author && (
                <div className="text-xs text-muted-foreground">
                  {book.author}
                </div>
              )}
            </div>
          )}
        </SidebarHeader>
        <SidebarContent>
          <SidebarGroup>
            <SidebarGroupLabel className="text-eyebrow text-subtle-foreground">
              {t("목차")}
            </SidebarGroupLabel>
            <SidebarMenu>
              {book &&
                parts.map((p) => (
                  <TocPart
                    key={p.key}
                    book={view ?? book}
                    part={p}
                    current={p.key === key}
                    onSame={scrollTo}
                  />
                ))}
            </SidebarMenu>
          </SidebarGroup>
        </SidebarContent>
      </Sidebar>

      <SidebarInset className="min-h-0 min-w-0 overflow-hidden">
        <header className="flex h-12 shrink-0 items-center gap-2 border-b px-3">
          <OpenTocButton />
          <div className="min-w-0 flex-1 truncate text-sm font-medium">
            {parts[index]?.title}
          </div>
          {preview && <Badge variant="warning">{t("미리보기")}</Badge>}
          {book && (
            <TranslationButton
              book={book}
              onImported={() => {
                setTranslated(true)
                api.book(id).then(
                  (b) => {
                    // imported by hand: the dialog shows the report, no toast for it
                    reportAt.current = b.translation?.report?.at ?? 0
                    setBook(b)
                  },
                  () => {}
                )
              }}
            />
          )}
        </header>

        {/* the style panel shows the same progress at its foot */}
        {book && !ready && !styleOpen && (
          <div className="border-b px-3 py-2">
            <Alert variant="info" className="py-2">
              <AlertTitle className="flex justify-between gap-4">
                <span>
                  {applying
                    ? t("새 스타일로 조판 중입니다")
                    : t("전체 조판 중입니다")}
                </span>
                <span className="truncate font-normal text-muted-foreground tabular-nums">
                  {book.status?.message &&
                    t(
                      book.status.message,
                      book.status.message_vars ?? undefined
                    )}
                  {book.status?.progress != null &&
                    ` ${Math.round(book.status.progress * 100)}%`}
                </span>
              </AlertTitle>
              <AlertDescription>
                {t("쪽 번호와 PDF는 끝나면 확정됩니다")}
              </AlertDescription>
            </Alert>
          </div>
        )}

        <div className="flex min-h-0 flex-1">
          <div ref={stage} className="relative min-w-0 flex-1 bg-muted">
            <iframe
              ref={frame}
              title="book"
              className="absolute inset-0 size-full border-0"
            />
            {styleOpen && key && (
              <iframe
                ref={probe}
                title="style probe"
                aria-hidden
                tabIndex={-1}
                src={`/books/${id}/render/${encodeURIComponent(key)}${showTr ? "?translated=1" : ""}`}
                className="pointer-events-none invisible absolute top-0 left-0 h-[1000px] w-[1400px] border-0"
              />
            )}
            {loading && (
              <div className="absolute inset-0 grid place-items-center bg-muted/80 backdrop-blur-sm">
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Spinner />
                  {t("조판 중")}
                </div>
              </div>
            )}
            <ReaderDock
              onPrev={
                index > 0
                  ? () => (location.hash = bookHref(id, parts[index - 1].key))
                  : undefined
              }
              onNext={
                index >= 0 && index < parts.length - 1
                  ? () => (location.hash = bookHref(id, parts[index + 1].key))
                  : undefined
              }
              spread={spread}
              onSpread={setSpread}
              zoom={zoom}
              onZoomBy={zoomBy}
              onFit={() => setZoom(null)}
              styleOpen={styleOpen}
              onStyleOpen={closeStyle}
              pdfHref={
                hasPdf && !preview && !applying ? pdfUrl(id, showTr) : null
              }
              pdfNote={
                applying
                  ? t("새 스타일로 조판하는 중입니다")
                  : preview
                    ? t("적용하지 않은 스타일은 PDF에 들어가지 않습니다")
                    : null
              }
              translation={
                hasTr && tr
                  ? {
                      name: TRANSLATION_LANGS[tr.lang],
                      lang: tr.lang,
                      on: showTr,
                      onChange: (on: boolean) => {
                        // an unapplied style belongs to the edition it was made for
                        if (preview) {
                          setPreview(false)
                          setVersion((v) => v + 1)
                        }
                        setTranslated(on)
                      },
                    }
                  : null
              }
            />
          </div>
          {styleOpen && book && (
            <StylePanel
              // a fresh panel per edition: each has its own saved style and draft
              key={showTr ? "tr" : "orig"}
              translated={showTr}
              frameDoc={() =>
                frame.current?.contentDocument?.querySelector(
                  ".pagedjs_page_content"
                )
                  ? frame.current.contentDocument
                  : probe.current?.contentDocument
              }
              book={book}
              preview={preview}
              applying={applying}
              status={book.status}
              onClose={() => closeStyle(false)}
              onPreview={() => {
                setPreview(true)
                setVersion((v) => v + 1)
              }}
              onReset={() => {
                // just applied: the saved style now equals the draft, but its PDF isn't made yet;
                // keep laying it out live until the new PDF is ready
                if (preview && !applying) {
                  setPreview(false)
                  setVersion((v) => v + 1)
                }
              }}
              onApplied={(style) => {
                applyPoll.current = { count: 0, seenBusy: false }
                setBook((b) =>
                  !b
                    ? b
                    : showTr && b.translation
                      ? { ...b, translation: { ...b.translation, style } }
                      : { ...b, style }
                )
                setApplying(true)
              }}
            />
          )}
        </div>
      </SidebarInset>
    </SidebarProvider>
  )
}

function TocPart({
  book,
  part: p,
  current,
  onSame,
}: {
  book: Book
  part: Part
  current: boolean
  onSame: (anchor?: string) => void
}) {
  const ref = React.useRef<HTMLLIElement>(null)
  React.useEffect(() => {
    if (current) ref.current?.scrollIntoView({ block: "nearest" })
  }, [current])
  const L = book.layout
  const num =
    p.kind === "chapter" && p.num != null ? String(p.num).padStart(2, "0") : ""
  const headings = current ? (p.headings ?? []) : []

  return (
    <SidebarMenuItem ref={ref}>
      <SidebarMenuButton
        isActive={current}
        render={<a href={bookHref(book.id, p.key)} title={p.title} />}
      >
        <span className="w-5 shrink-0 text-xs text-subtle-foreground tabular-nums">
          {num}
        </span>
        <span className="min-w-0 flex-1 truncate">{p.title}</span>
        <span className="shrink-0 text-xs text-subtle-foreground tabular-nums">
          {L?.parts?.[p.key]?.label ?? ""}
        </span>
      </SidebarMenuButton>
      {headings.length > 0 && (
        <SidebarMenuSub className="mr-0 pr-0">
          {headings.map((h) => {
            const href = bookHref(book.id, p.key, h.id)
            return (
              <SidebarMenuSubItem key={h.id}>
                <SidebarMenuSubButton
                  size="sm"
                  href={href}
                  title={h.text}
                  className={h.level >= 3 ? "pl-6" : undefined}
                  onClick={() => {
                    // same hash fires no hashchange, scroll directly
                    if (location.hash === href) onSame(h.id)
                  }}
                >
                  <span className="min-w-0 flex-1 truncate">
                    {h.num && (
                      <span className="mr-1.5 text-subtle-foreground tabular-nums">
                        {h.num}
                      </span>
                    )}
                    {h.text}
                  </span>
                  <span className="shrink-0 text-subtle-foreground tabular-nums">
                    {L?.anchors?.[h.id]?.label ?? ""}
                  </span>
                </SidebarMenuSubButton>
              </SidebarMenuSubItem>
            )
          })}
        </SidebarMenuSub>
      )}
    </SidebarMenuItem>
  )
}

/** Shown in the reader header only while the table of contents is closed. */
function OpenTocButton() {
  const { open, openMobile, isMobile } = useSidebar()
  if (isMobile ? openMobile : open) return null
  return <SidebarTrigger aria-label={t("목차 열기")} />
}
