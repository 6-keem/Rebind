import * as React from "react"
import {
  CheckCircle2Icon,
  FolderOpenIcon,
  LanguagesIcon,
  TriangleAlertIcon,
  XCircleIcon,
} from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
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
  api,
  TRANSLATION_LANGS,
  type Book,
  type ImportReport,
  type TranslationLang,
} from "@/lib/api"
import { lang as uiLang, t } from "@/lib/i18n"

const folderLabel = navigator.userAgent.includes("Windows")
  ? t("폴더 열기")
  : t("Finder에서 열기")

const LANGS = Object.entries(TRANSLATION_LANGS) as [TranslationLang, string][]
const langAttr = (code: string) => (code === "zh" ? "zh-Hans" : code)

/**
 * Translation round trip in one dialog: make a folder with the chapters and a CLAUDE.md,
 * the user translates it with their own Claude Code (check.py validates each file as it
 * goes), then import validates again and stores the chapters that pass.
 */
export function TranslationButton({
  book,
  onImported,
}: {
  book: Book
  onImported: () => void
}) {
  const tr = book.translation
  const [open, setOpen] = React.useState(false)
  const [lang, setLang] = React.useState<TranslationLang>(
    tr?.lang ?? (uiLang in TRANSLATION_LANGS ? uiLang : "ko")
  )
  // the folder for the chosen language, once made
  const [folder, setFolder] = React.useState<string | null>(
    tr?.exported ?? null
  )
  const [folderLang, setFolderLang] = React.useState(tr?.lang ?? null)
  const [busy, setBusy] = React.useState<"export" | "import" | null>(null)
  const [manual, setManual] = React.useState<ImportReport | null>(null)
  const report = manual ?? tr?.report ?? null
  const ready = !!folder && folderLang === lang

  const fail = (title: string) => (e: Error) =>
    toast.add({ type: "error", title, description: e.message })

  const reveal = () =>
    api.revealTranslation(book.id).catch(fail(t("폴더를 열지 못했습니다")))

  const makeFolder = async () => {
    setBusy("export")
    try {
      const { path } = await api.exportTranslation(book.id, lang)
      setFolder(path)
      setFolderLang(lang)
      setManual(null)
    } catch (e) {
      fail(t("번역 폴더를 만들지 못했습니다"))(e as Error)
    } finally {
      setBusy(null)
    }
  }

  const doImport = async () => {
    setBusy("import")
    try {
      const r = await api.importTranslation(book.id)
      setManual(r)
      if (r.imported.length) onImported()
    } catch (e) {
      fail(t("가져오지 못했습니다"))(e as Error)
    } finally {
      setBusy(null)
    }
  }

  const titleOf = (key: string) =>
    book.parts.find((p) => p.key === key)?.title ?? key

  return (
    <>
      <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>
        <LanguagesIcon />
        {t("번역")}
      </Button>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{t("번역")}</DialogTitle>
          </DialogHeader>

          <div className="grid gap-3 text-sm">
            <div className="flex items-center gap-2">
              <Select
                value={lang}
                onValueChange={(v) => v && setLang(v as TranslationLang)}
                items={LANGS.map(([value, label]) => ({ value, label }))}
              >
                <SelectTrigger aria-label={t("번역할 언어")} className="flex-1">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {LANGS.map(([code, name]) => (
                    <SelectItem key={code} value={code} lang={langAttr(code)}>
                      {name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Button
                variant="outline"
                onClick={makeFolder}
                disabled={busy !== null}
              >
                {busy === "export" && <Spinner />}
                {ready ? t("폴더 다시 만들기") : t("폴더 만들기")}
              </Button>
            </div>

            {ready ? (
              <>
                <button
                  type="button"
                  onClick={reveal}
                  title={folderLabel}
                  className="flex min-w-0 items-center gap-2 text-left text-xs text-muted-foreground hover:text-foreground"
                >
                  <FolderOpenIcon className="size-3.5 shrink-0" />
                  <span className="truncate">{folder}</span>
                </button>
                <p className="text-muted-foreground">
                  {t(
                    "이 폴더에서 Claude Code에 “CLAUDE.md대로 번역해줘”라고 하세요. 끝나면 자동으로 가져옵니다."
                  )}
                </p>
              </>
            ) : (
              <p className="text-muted-foreground">
                {t("번역할 파일과 지침이 담긴 폴더를 만듭니다.")}
              </p>
            )}
            {tr?.parts.length && tr.lang !== lang ? (
              <p className="text-xs text-muted-foreground">
                {t(
                  "다른 언어로 가져오면 지금 있는 {lang} 번역본을 대신합니다",
                  {
                    lang: TRANSLATION_LANGS[tr.lang],
                  }
                )}
              </p>
            ) : null}
          </div>

          {report && <Report report={report} titleOf={titleOf} />}

          <DialogFooter>
            <Button
              variant="outline"
              onClick={doImport}
              disabled={!ready || busy !== null}
            >
              {busy === "import" && <Spinner />}
              {t("폴더에서 다시 가져오기")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** What the import did, chapter by chapter, with the check's errors and warnings. */
function Report({
  report,
  titleOf,
}: {
  report: ImportReport
  titleOf: (key: string) => string
}) {
  return (
    <div className="grid max-h-72 gap-3 overflow-y-auto border-t pt-4 text-sm">
      <p className="flex items-center gap-2 font-medium">
        {report.imported.length ? (
          <CheckCircle2Icon className="size-4 text-success" />
        ) : (
          <XCircleIcon className="size-4 text-muted-foreground" />
        )}
        {report.imported.length
          ? t("{n}개 장을 가져왔습니다. 번역본을 조판하고 있습니다.", {
              n: report.imported.length,
            })
          : t("가져온 장이 없습니다")}
      </p>

      {report.broken.map((b) => (
        <div key={b.key} className="grid gap-1">
          <p className="flex items-center gap-2 font-medium text-destructive">
            <XCircleIcon className="size-4" />
            {t("가져오지 않음: {title}", { title: b.title })}
          </p>
          <ul className="grid gap-0.5 pl-6 text-xs text-muted-foreground">
            {(b.errors ?? [b.reason]).map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      ))}
      {report.broken.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {t(
            "Claude Code에 이 장을 check.py 오류가 없도록 고쳐 달라고 한 뒤 다시 가져오세요."
          )}
        </p>
      )}

      {report.warnings.map((w) => (
        <details key={w.key} className="grid gap-1">
          <summary className="flex cursor-pointer items-center gap-2">
            <TriangleAlertIcon className="size-4 text-warning" />
            {t("확인 필요: {title} (경고 {n}개)", {
              title: w.title,
              n: w.count,
            })}
          </summary>
          <ul className="mt-1 grid gap-0.5 pl-6 text-xs text-muted-foreground">
            {w.items.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
        </details>
      ))}

      {report.untranslated.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {t("원문 그대로인 장: {list}", {
            list: report.untranslated.map(titleOf).join(", "),
          })}
        </p>
      )}
      {report.missing.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {t("아직 번역 파일이 없는 장 {n}개 (원문으로 보여 줍니다)", {
            n: report.missing.length,
          })}
        </p>
      )}
    </div>
  )
}
