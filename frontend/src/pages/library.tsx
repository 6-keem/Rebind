import * as React from "react"
import {
  BookIcon,
  DownloadIcon,
  EllipsisIcon,
  PencilIcon,
  PlusIcon,
  SearchIcon,
  Trash2Icon,
  UploadIcon,
} from "lucide-react"
import { cn } from "cn"

import { Page, PageHeader } from "@/components/page-header"
import { RenameDialog } from "@/components/rename-dialog"
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogAction,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
} from "@/components/ui/input-group"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { Progress } from "@/components/ui/progress"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Spinner } from "@/components/ui/spinner"
import { toast } from "@/components/ui/toast"
import {
  ACCEPT,
  BUSY,
  api,
  pdfUrl,
  type BookState,
  type BookSummary,
} from "@/lib/api"
import { t } from "@/lib/i18n"

const STATE: Record<
  BookState,
  { label: string; variant: "secondary" | "info" | "success" | "destructive" }
> = {
  queued: { label: t("대기"), variant: "secondary" },
  extracting: { label: t("분석 중"), variant: "info" },
  layout: { label: t("조판 중"), variant: "info" },
  ready: { label: t("준비됨"), variant: "success" },
  error: { label: t("오류"), variant: "destructive" },
}

type SortKey = "opened" | "edited" | "created" | "title"

const SORTS: Record<
  SortKey,
  { label: string; key?: (b: BookSummary) => number }
> = {
  opened: { label: t("최근 열람"), key: (b) => b.opened ?? b.created ?? 0 },
  edited: { label: t("최근 편집"), key: (b) => b.edited ?? 0 },
  created: { label: t("추가한 날짜"), key: (b) => b.created ?? 0 },
  title: { label: t("제목") },
}

const SORT_STORAGE = "library-sort"

function sortBooks(books: BookSummary[], sort: SortKey) {
  const key = SORTS[sort].key
  return [...books].sort((a, b) =>
    key
      ? key(b) - key(a) || (b.created ?? 0) - (a.created ?? 0)
      : a.title.localeCompare(b.title, "ko")
  )
}

export function LibraryPage() {
  const [books, setBooks] = React.useState<BookSummary[] | null>(null)
  const [failed, setFailed] = React.useState(false)
  const [tick, setTick] = React.useState(0)
  const refresh = React.useCallback(() => setTick((t) => t + 1), [])
  const [query, setQuery] = React.useState("")
  const [sort, setSort] = React.useState<SortKey>(() => {
    const saved = localStorage.getItem(SORT_STORAGE)
    return saved && saved in SORTS ? (saved as SortKey) : "opened"
  })
  const changeSort = (v: SortKey) => {
    setSort(v)
    localStorage.setItem(SORT_STORAGE, v)
  }

  React.useEffect(() => {
    let alive = true
    api
      .books()
      .then((b) => {
        if (!alive) return
        setBooks(b)
        setFailed(false)
      })
      .catch(() => alive && setFailed(true))
    return () => {
      alive = false
    }
  }, [tick])

  // poll while anything converts
  const busy = books?.some((b) => BUSY.includes(b.state)) ?? false
  React.useEffect(() => {
    if (!busy && !failed) return
    const t = setTimeout(refresh, 1500)
    return () => clearTimeout(t)
  }, [busy, failed, books, refresh])

  const shown = React.useMemo(() => {
    if (!books) return []
    const q = query.trim().toLowerCase()
    const hits = q
      ? books.filter(
          (b) =>
            b.title.toLowerCase().includes(q) ||
            (b.author ?? "").toLowerCase().includes(q)
        )
      : books
    return sortBooks(hits, sort)
  }, [books, query, sort])

  return (
    <Page wide>
      <PageHeader
        title={t("보관함")}
        actions={<UploadButton onUploaded={refresh} />}
      />
      <div className="grid gap-8">
        <section className="grid gap-3">
          {books === null ? (
            failed ? (
              <p className="text-sm text-destructive">
                {t("서버에 연결하지 못했습니다")}
              </p>
            ) : (
              <Spinner className="text-muted-foreground" />
            )
          ) : books.length === 0 ? (
            <p className="py-2 text-sm text-muted-foreground">
              {t("아직 올린 책이 없습니다. 오른쪽 위 ‘책 추가’로 올려 보세요")}
            </p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <InputGroup className="max-w-xs flex-1">
                  <InputGroupAddon>
                    <SearchIcon />
                  </InputGroupAddon>
                  <InputGroupInput
                    type="search"
                    placeholder={t("제목, 저자 검색")}
                    aria-label={t("책 검색")}
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </InputGroup>
                <Select
                  value={sort}
                  onValueChange={(v) => v && changeSort(v as SortKey)}
                  items={Object.entries(SORTS).map(([value, s]) => ({
                    value,
                    label: s.label,
                  }))}
                >
                  <SelectTrigger aria-label={t("정렬")} className="ml-auto">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {Object.entries(SORTS).map(([value, s]) => (
                      <SelectItem key={value} value={value}>
                        {s.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              {shown.length === 0 ? (
                <p className="py-2 text-sm text-muted-foreground">
                  {t("‘{query}’에 맞는 책이 없습니다", { query: query.trim() })}
                </p>
              ) : (
                <div className="grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-x-4 gap-y-6">
                  {shown.map((b) => (
                    <BookCard key={b.id} book={b} onChanged={refresh} />
                  ))}
                </div>
              )}
            </>
          )}
        </section>
      </div>
    </Page>
  )
}

/** "Add book" button: a popover to drop, paste or pick a file. */
function UploadButton({ onUploaded }: { onUploaded: () => void }) {
  const [open, setOpen] = React.useState(false)
  const [uploading, setUploading] = React.useState(false)

  const upload = React.useCallback(
    async (file?: File) => {
      if (!file) return
      setUploading(true)
      try {
        await api.upload(file)
        setOpen(false)
      } catch (e) {
        toast.add({
          type: "error",
          title: t("올리지 못했습니다"),
          description: (e as Error).message,
        })
      } finally {
        setUploading(false)
        onUploaded()
      }
    },
    [onUploaded]
  )

  // ⌘V / Ctrl+V a file (e.g. copied in Finder) while the popover is open
  React.useEffect(() => {
    if (!open) return
    const onPaste = (e: ClipboardEvent) => {
      const file = e.clipboardData?.files[0]
      if (!file) return
      e.preventDefault()
      upload(file)
    }
    addEventListener("paste", onPaste)
    return () => removeEventListener("paste", onPaste)
  }, [open, upload])

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<Button />}>
        <PlusIcon />
        {t("책 추가")}
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80 p-2">
        <UploadZone uploading={uploading} onFile={upload} />
      </PopoverContent>
    </Popover>
  )
}

function UploadZone({
  uploading,
  onFile,
}: {
  uploading: boolean
  onFile: (file?: File) => void
}) {
  const input = React.useRef<HTMLInputElement>(null)
  const [over, setOver] = React.useState(false)
  const paste = navigator.userAgent.includes("Mac") ? "⌘V" : "Ctrl+V"

  return (
    <Empty
      role="button"
      tabIndex={0}
      aria-label={t("파일 올리기")}
      onClick={() => !uploading && input.current?.click()}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault()
          input.current?.click()
        }
      }}
      onDragOver={(e) => {
        e.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault()
        setOver(false)
        onFile(e.dataTransfer.files[0])
      }}
      className={cn(
        "border border-dashed py-8 transition-colors outline-none hover:bg-muted/50 focus-visible:ring-3 focus-visible:ring-ring/30",
        over && "border-ring bg-muted"
      )}
    >
      <input
        ref={input}
        type="file"
        accept={ACCEPT}
        hidden
        onChange={(e) => {
          onFile(e.target.files?.[0])
          e.target.value = ""
        }}
      />
      <EmptyHeader>
        <EmptyMedia variant="icon">
          {uploading ? <Spinner /> : <UploadIcon />}
        </EmptyMedia>
        <EmptyTitle>
          {uploading ? t("올리는 중") : t("끌어다 놓거나 눌러서 고르세요")}
        </EmptyTitle>
        <EmptyDescription>
          {t("{key}로 붙여넣어도 됩니다", { key: paste })}
          <br />
          PDF, EPUB, HTML, Markdown, DOCX
        </EmptyDescription>
      </EmptyHeader>
    </Empty>
  )
}

function BookCard({
  book: b,
  onChanged,
}: {
  book: BookSummary
  onChanged: () => void
}) {
  const [confirm, setConfirm] = React.useState(false)
  const [renaming, setRenaming] = React.useState(false)
  const busy = BUSY.includes(b.state)
  const readable = b.state === "ready" || b.state === "layout"
  const pct = Math.round((b.progress ?? 0) * 100)
  const st = STATE[b.state] ?? STATE.queued

  const remove = async () => {
    setConfirm(false)
    try {
      await api.remove(b.id)
    } catch (e) {
      toast.add({
        type: "error",
        title: t("휴지통으로 옮기지 못했습니다"),
        description: (e as Error).message,
      })
    }
    onChanged()
  }

  const body = (
    <Card
      className={cn(
        "h-full gap-0 py-0 transition-[box-shadow] duration-200 motion-reduce:transition-none",
        readable && "group-hover/book:ring-foreground/25"
      )}
    >
      <div className="relative aspect-square overflow-hidden bg-muted">
        {b.cover ? (
          <img
            src={`${b.cover}?v=${b.edited ?? ""}`}
            alt=""
            loading="lazy"
            className={cn(
              "size-full object-cover object-top transition-transform duration-300 motion-reduce:transition-none",
              readable && "motion-safe:group-hover/book:scale-[1.03]"
            )}
          />
        ) : (
          <div className="flex size-full flex-col items-center justify-center gap-3 p-4 text-center text-muted-foreground">
            <BookIcon className="size-8 opacity-60" />
            <span className="line-clamp-3 text-sm wrap-anywhere">
              {b.title}
            </span>
          </div>
        )}
        {/* progress sits over the cover so a busy card is the same size as a finished one */}
        {busy && (
          <div className="absolute inset-x-0 bottom-0 grid grid-cols-[minmax(0,1fr)] gap-1.5 bg-background/85 p-3 backdrop-blur">
            <div className="flex min-w-0 justify-between gap-2 text-xs text-muted-foreground">
              <span className="min-w-0 truncate">
                {b.message && t(b.message, b.message_vars ?? undefined)}
              </span>
              <span className="shrink-0 tabular-nums">{pct}%</span>
            </div>
            <Progress value={pct} />
          </div>
        )}
      </div>
      <div className="grid gap-1 p-3">
        {/* fixed two title lines and an author line: the title and author only
            arrive once analysis finishes, and must not resize the card */}
        <div
          className="line-clamp-2 min-h-[2lh] font-medium wrap-anywhere"
          title={b.title}
        >
          {b.title}
        </div>
        <div className="min-h-[1lh] truncate text-sm text-muted-foreground">
          {b.author}
        </div>
        {b.state === "error" && (
          <>
            <Badge variant={st.variant} className="mt-1">
              {st.label}
            </Badge>
            <p className="line-clamp-3 text-xs break-all text-destructive">
              {b.message && t(b.message, b.message_vars ?? undefined)}
            </p>
          </>
        )}
      </div>
    </Card>
  )

  return (
    <div
      className={cn(
        "group/book relative transition-transform duration-200 motion-reduce:transition-none",
        readable && "motion-safe:hover:-translate-y-1"
      )}
    >
      {readable ? (
        <a
          href={`#/book/${b.id}`}
          aria-label={b.title}
          className="block h-full rounded-[min(var(--radius-4xl),24px)] outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          {body}
        </a>
      ) : (
        <div aria-disabled className="h-full">
          {body}
        </div>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger
          render={
            <Button
              variant="secondary"
              size="icon-sm"
              aria-label={t("더 보기")}
              className="absolute top-2 right-2 bg-background/80 opacity-0 backdrop-blur transition-opacity group-focus-within/book:opacity-100 group-hover/book:opacity-100 focus-visible:opacity-100 data-popup-open:opacity-100 pointer-coarse:opacity-100"
            />
          }
        >
          <EllipsisIcon />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-auto">
          {/* title and author exist once analysis has finished */}
          <DropdownMenuItem
            disabled={b.state === "queued" || b.state === "extracting"}
            onClick={() => setRenaming(true)}
          >
            <PencilIcon />
            {t("이름 변경")}
          </DropdownMenuItem>
          <DropdownMenuItem
            disabled={!b.has_pdf}
            render={<a href={pdfUrl(b.id)} download />}
          >
            <DownloadIcon />
            {t("PDF 다운로드")}
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            variant="destructive"
            onClick={() => setConfirm(true)}
          >
            <Trash2Icon />
            {t("휴지통으로 이동")}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {renaming && (
        <RenameDialog
          book={b}
          open
          onOpenChange={setRenaming}
          onSaved={onChanged}
        />
      )}
      <AlertDialog open={confirm} onOpenChange={setConfirm}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("휴지통으로 옮길까요?")}</AlertDialogTitle>
            <AlertDialogDescription>
              {t(
                "‘{title}’을 휴지통으로 옮깁니다. 휴지통에서 되돌릴 수 있습니다.",
                { title: b.title }
              )}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("취소")}</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={remove}>
              {t("휴지통으로 이동")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
