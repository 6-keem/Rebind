import * as React from "react"
import { BookIcon, RotateCcwIcon, Trash2Icon } from "lucide-react"

import { Page, PageHeader } from "@/components/page-header"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Item,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemTitle,
} from "@/components/ui/item"
import { Spinner } from "@/components/ui/spinner"
import { toast } from "@/components/ui/toast"
import { api, type BookSummary } from "@/lib/api"
import { lang, t } from "@/lib/i18n"

const when = (t?: number | null) =>
  t
    ? new Date(t * 1000).toLocaleDateString(lang, {
        year: "numeric",
        month: "short",
        day: "numeric",
      })
    : ""

export function TrashPage() {
  const [books, setBooks] = React.useState<BookSummary[] | null>(null)
  const [failed, setFailed] = React.useState(false)
  const [selected, setSelected] = React.useState<Set<string>>(new Set())
  // ids waiting for the permanent-delete confirmation
  const [purging, setPurging] = React.useState<string[] | null>(null)
  const [working, setWorking] = React.useState(false)

  const load = React.useCallback(() => {
    api
      .trash()
      .then((b) => {
        setBooks(b.sort((x, y) => (y.trashed ?? 0) - (x.trashed ?? 0)))
        setFailed(false)
        // drop selections of books that are gone
        setSelected(
          (s) => new Set(b.map((x) => x.id).filter((id) => s.has(id)))
        )
      })
      .catch(() => setFailed(true))
  }, [])
  React.useEffect(load, [load])

  const run = async (
    ids: string[],
    action: (id: string) => Promise<unknown>,
    done: string,
    fail: string
  ) => {
    setWorking(true)
    const results = await Promise.allSettled(ids.map(action))
    const failures = results.filter((r) => r.status === "rejected").length
    setWorking(false)
    if (failures) {
      toast.add({ type: "error", title: t(fail, { n: failures }) })
    } else {
      toast.add({ type: "success", title: t(done, { n: ids.length }) })
    }
    load()
  }

  const restore = (ids: string[]) =>
    run(ids, api.restore, "{n}권을 되돌렸습니다", "{n}권을 되돌리지 못했습니다")
  const purge = (ids: string[]) =>
    run(
      ids,
      api.purge,
      "{n}권을 영구 삭제했습니다",
      "{n}권을 삭제하지 못했습니다"
    )

  const all = books ?? []
  const chosen = [...selected]
  const allChecked = all.length > 0 && selected.size === all.length

  return (
    <Page>
      <PageHeader
        title={t("휴지통")}
        actions={
          all.length > 0 && (
            <Button
              variant="destructive"
              disabled={working}
              onClick={() => setPurging(all.map((b) => b.id))}
            >
              <Trash2Icon />
              {t("휴지통 비우기")}
            </Button>
          )
        }
      />
      {books === null ? (
        failed ? (
          <p className="text-sm text-destructive">
            {t("서버에 연결하지 못했습니다")}
          </p>
        ) : (
          <Spinner className="text-muted-foreground" />
        )
      ) : all.length === 0 ? (
        <p className="py-2 text-sm text-muted-foreground">
          {t("휴지통이 비어 있습니다")}
        </p>
      ) : (
        <div className="grid gap-3">
          <div className="flex min-h-9 flex-wrap items-center gap-3 px-4">
            <Checkbox
              aria-label={t("모두 선택")}
              checked={allChecked}
              indeterminate={selected.size > 0 && !allChecked}
              onCheckedChange={(c) =>
                setSelected(new Set(c ? all.map((b) => b.id) : []))
              }
            />
            <span className="text-sm text-muted-foreground">
              {selected.size > 0
                ? t("{n}권 선택됨", { n: selected.size })
                : t("모두 선택")}
            </span>
            {selected.size > 0 && (
              <div className="ml-auto flex gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={working}
                  onClick={() => restore(chosen)}
                >
                  <RotateCcwIcon />
                  {t("되돌리기")}
                </Button>
                <Button
                  variant="destructive"
                  size="sm"
                  disabled={working}
                  onClick={() => setPurging(chosen)}
                >
                  <Trash2Icon />
                  {t("영구 삭제")}
                </Button>
              </div>
            )}
          </div>
          <ItemGroup className="gap-2">
            {all.map((b) => {
              const checked = selected.has(b.id)
              const toggle = () =>
                setSelected((s) => {
                  const n = new Set(s)
                  if (n.has(b.id)) n.delete(b.id)
                  else n.add(b.id)
                  return n
                })
              return (
                <Item
                  key={b.id}
                  variant="outline"
                  className="cursor-pointer data-[checked=true]:bg-muted/60"
                  data-checked={checked}
                  onClick={toggle}
                >
                  <Checkbox
                    aria-label={b.title}
                    checked={checked}
                    onClick={(e) => e.stopPropagation()}
                    onCheckedChange={toggle}
                  />
                  <ItemMedia className="h-14 w-10 overflow-hidden rounded-md bg-muted">
                    {b.cover ? (
                      <img
                        src={`${b.cover}?v=${b.edited ?? ""}`}
                        alt=""
                        loading="lazy"
                        className="size-full object-cover"
                      />
                    ) : (
                      <BookIcon className="size-4 text-muted-foreground" />
                    )}
                  </ItemMedia>
                  <ItemContent className="min-w-0">
                    <ItemTitle className="min-w-0 truncate">
                      {b.title}
                    </ItemTitle>
                    <ItemDescription className="truncate">
                      {[
                        b.author,
                        when(b.trashed) &&
                          t("{date}에 삭제", { date: when(b.trashed) }),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </ItemDescription>
                  </ItemContent>
                </Item>
              )
            })}
          </ItemGroup>
        </div>
      )}

      <AlertDialog
        open={purging !== null}
        onOpenChange={(o) => !o && setPurging(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {purging?.length === all.length
                ? t("휴지통을 비울까요?")
                : t("{n}권을 영구 삭제할까요?", { n: purging?.length ?? 0 })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {t("삭제한 책은 되돌릴 수 없습니다.")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("취소")}</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                const ids = purging ?? []
                setPurging(null)
                purge(ids)
              }}
            >
              {t("영구 삭제")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Page>
  )
}
