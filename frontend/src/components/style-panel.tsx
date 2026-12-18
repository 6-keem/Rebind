import * as React from "react"
import { PlusIcon, XIcon } from "lucide-react"

import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion"
import { Button } from "@/components/ui/button"
import { Progress } from "@/components/ui/progress"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
} from "@/components/ui/combobox"
import { Spinner } from "@/components/ui/spinner"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { toast } from "@/components/ui/toast"
import {
  currentValues,
  findRule,
  ruleFor,
  SELECTORS,
  type SelectorSpec,
} from "@/lib/css-probe"
import {
  api,
  type Book,
  type BookStatus,
  type BookStyle,
  type Theme,
} from "@/lib/api"
import { t } from "@/lib/i18n"

const EXAMPLES = [
  {
    label: t("판형과 여백"),
    css: "@page {\n  size: 148mm 210mm;\n  margin: 20mm 16mm;\n}",
  },
  {
    label: t("본문 글자 크기"),
    css: "body {\n  font-size: 10.5pt;\n  line-height: 1.6;\n}",
  },
  {
    label: t("제목 색"),
    css: "h2, h3,\n.opener .op-num {\n  color: #1f4e79;\n}",
  },
]

const EMPTY: BookStyle = { theme: "", css: "" }

export function StylePanel({
  book,
  translated,
  preview,
  applying,
  status,
  onClose,
  onPreview,
  onReset,
  onApplied,
  frameDoc,
}: {
  book: Book
  /** styling the translation: each edition has its own style */
  translated: boolean
  preview: boolean
  applying: boolean
  status?: BookStatus
  onClose: () => void
  onPreview: () => void
  onReset: () => void
  onApplied: (style: BookStyle) => void
  /** the rendered book, to read the values selectors currently get */
  frameDoc: () => Document | null | undefined
}) {
  const saved = (translated ? book.translation?.style : book.style) ?? EMPTY
  const [themes, setThemes] = React.useState<Theme[] | null>(null)
  const [themesFailed, setThemesFailed] = React.useState(false)
  const [draft, setDraft] = React.useState<BookStyle>(saved)
  const [busy, setBusy] = React.useState(false)
  const lastCss = React.useRef(saved.css)
  const textarea = React.useRef<HTMLTextAreaElement>(null)

  React.useEffect(() => {
    api
      .themes()
      .then((t) => {
        setThemes(t)
        // no saved theme yet: start from the first preset
        setDraft((d) => (d.theme || !t[0] ? d : { ...d, theme: t[0].id }))
      })
      .catch(() => setThemesFailed(true))
  }, [])

  // no saved theme yet means the first preset
  const savedTheme = saved.theme || themes?.[0]?.id || ""
  const dirty =
    draft.theme !== savedTheme ||
    draft.css !== saved.css ||
    (draft.font ?? "") !== (saved.font ?? "") ||
    !!draft.dark !== !!saved.dark
  const lang = (translated ? book.translation?.lang : book.lang) ?? "en"

  const insert = (css: string) => {
    setDraft((d) => ({
      ...d,
      css: d.css.trim()
        ? `${d.css.replace(/\s+$/, "")}\n\n${css}\n`
        : `${css}\n`,
    }))
    requestAnimationFrame(() => {
      const el = textarea.current
      if (!el) return
      el.focus()
      el.scrollTop = el.scrollHeight
    })
  }

  // select the first value in css[from..to] so typing replaces it
  const focusRule = (css: string, [from, to]: [number, number]) => {
    requestAnimationFrame(() => {
      const el = textarea.current
      if (!el) return
      const rule = css.slice(from, to)
      const m = /:\s*([^;\n]*);/.exec(rule)
      const a = m ? from + m.index + m[0].indexOf(m[1]) : from
      el.focus()
      el.setSelectionRange(a, m ? a + m[1].length : to)
      // bring the selection into view
      const line = css.slice(0, a).split("\n").length
      const lh = parseFloat(getComputedStyle(el).lineHeight) || 20
      el.scrollTop = Math.max(0, (line - 3) * lh)
    })
  }

  // a selector from the list: jump to its rule, or add one with the current values
  const pick = (spec: SelectorSpec) => {
    const found = findRule(draft.css, spec.sel)
    if (found) return focusRule(draft.css, found)
    const rule = ruleFor(spec, currentValues(frameDoc(), spec))
    const base = draft.css.replace(/\s+$/, "")
    const css = base ? `${base}\n\n${rule}\n` : `${rule}\n`
    setDraft((d) => ({ ...d, css }))
    const from = css.length - rule.length - 1
    focusRule(css, [from, from + rule.length])
  }

  // every change shows at once: the frame reloads with the unsaved style (draft=1) shortly after
  // the last edit; Apply saves it and typesets the book, Revert drops it
  const live = React.useRef({ onPreview, onReset, preview })
  React.useEffect(() => {
    live.current = { onPreview, onReset, preview }
  })
  React.useEffect(() => {
    const timer = setTimeout(
      () => {
        if (!dirty) {
          if (live.current.preview) live.current.onReset()
          return
        }
        api.saveDraft(book.id, draft, translated).then(
          () => live.current.onPreview(),
          (e: Error) =>
            toast.add({
              type: "error",
              title: t("미리보기를 만들지 못했습니다"),
              description: e.message,
            })
        )
      },
      // typing CSS: wait for a pause; picking a theme or font: right away
      draft.css !== lastCss.current ? 700 : 0
    )
    lastCss.current = draft.css
    return () => clearTimeout(timer)
  }, [draft, dirty, book.id, translated])

  const apply = async () => {
    setBusy(true)
    try {
      await api.saveStyle(book.id, draft, translated)
      onApplied(draft)
    } catch (e) {
      toast.add({
        type: "error",
        title: t("적용하지 못했습니다"),
        description: (e as Error).message,
      })
    } finally {
      setBusy(false)
    }
  }

  const pct = Math.round((status?.progress ?? 0) * 100)

  return (
    <aside
      aria-label={t("스타일")}
      className="flex w-96 shrink-0 flex-col border-l bg-background"
    >
      <div className="flex h-12 shrink-0 items-center justify-between border-b px-4">
        <h2 className="text-sm font-semibold">
          {t("스타일")}
          {/* which edition this styles: the other one keeps its own */}
          {!!book.translation?.parts.length && (
            <span className="ml-1.5 font-normal text-muted-foreground">
              · {translated ? t("번역본") : t("원문")}
            </span>
          )}
        </h2>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={t("닫기")}
          onClick={onClose}
        >
          <XIcon />
        </Button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="grid gap-6 p-4">
          <section className="grid gap-3">
            <h3 className="text-eyebrow text-subtle-foreground">{t("테마")}</h3>
            {themes === null ? (
              themesFailed ? (
                <p className="text-sm text-muted-foreground">
                  {t("테마 목록을 불러오지 못했습니다")}
                </p>
              ) : (
                <Spinner className="text-muted-foreground" />
              )
            ) : (
              <Select
                value={draft.theme}
                onValueChange={(v) =>
                  v && setDraft((d) => ({ ...d, theme: v as string }))
                }
                items={themes.map((th) => ({
                  value: th.id,
                  label: t(th.name),
                }))}
              >
                <SelectTrigger aria-label={t("테마")} className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {themes.map((th) => (
                    <SelectItem key={th.id} value={th.id}>
                      {/* built-in theme names come from the server in Korean */}
                      <span className="grid gap-0.5">
                        <span>{t(th.name)}</span>
                        {th.description && (
                          <span className="text-xs text-muted-foreground">
                            {t(th.description)}
                          </span>
                        )}
                      </span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
            <label className="flex items-center justify-between gap-3 text-sm">
              {t("어두운 페이지")}
              <Switch
                checked={!!draft.dark}
                onCheckedChange={(dark) => setDraft((d) => ({ ...d, dark }))}
              />
            </label>
          </section>

          <section className="grid gap-3">
            <h3 className="text-eyebrow text-subtle-foreground">{t("글꼴")}</h3>
            <FontPicker
              label={t("글꼴")}
              lang={lang}
              value={draft.font ?? ""}
              onChange={(font) => setDraft((d) => ({ ...d, font }))}
            />
          </section>

          <section className="grid gap-3">
            <div className="flex items-baseline justify-between">
              <h3 className="text-eyebrow text-subtle-foreground">
                {t("사용자 CSS")}
              </h3>
              {dirty && (
                <span className="text-xs text-subtle-foreground">
                  {t("저장 안 됨")}
                </span>
              )}
            </div>
            <Textarea
              ref={textarea}
              aria-label={t("사용자 CSS")}
              value={draft.css}
              onChange={(e) => setDraft((d) => ({ ...d, css: e.target.value }))}
              spellCheck={false}
              placeholder="body { font-size: 10pt; }"
              className="max-h-96 min-h-40 overflow-y-auto font-mono leading-relaxed"
            />
            <div className="grid gap-1">
              <span className="text-xs text-muted-foreground">
                {t("예시 넣기")}
              </span>
              <div className="flex flex-wrap gap-1.5">
                {EXAMPLES.map((ex) => (
                  <Button
                    key={ex.label}
                    variant="secondary"
                    size="xs"
                    onClick={() => insert(ex.css)}
                  >
                    <PlusIcon />
                    {ex.label}
                  </Button>
                ))}
              </div>
            </div>
          </section>

          <Accordion>
            <AccordionItem value="selectors">
              <AccordionTrigger>{t("쓸 수 있는 선택자")}</AccordionTrigger>
              <AccordionContent>
                <p className="mb-2 text-xs text-muted-foreground">
                  {t(
                    "누르면 지금 값이 들어간 규칙을 사용자 CSS에 넣습니다. 이미 있으면 그 규칙으로 갑니다."
                  )}
                </p>
                <ul className="-mx-2 grid">
                  {SELECTORS.map((spec) => {
                    const added = !!findRule(draft.css, spec.sel)
                    return (
                      <li key={spec.sel}>
                        <button
                          type="button"
                          onClick={() => pick(spec)}
                          className="grid w-full gap-0.5 rounded-lg px-2 py-1.5 text-left transition-colors outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50"
                        >
                          <span className="flex items-center gap-2 font-mono text-xs">
                            {spec.sel}
                            {added && (
                              <span className="font-sans text-subtle-foreground">
                                · {t("추가됨")}
                              </span>
                            )}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            {spec.label}
                          </span>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </AccordionContent>
            </AccordionItem>
          </Accordion>
        </div>
      </div>

      <div className="grid shrink-0 gap-3 border-t p-4">
        {(applying || (status && status.state !== "ready")) && (
          <div className="grid gap-1.5">
            <div className="flex justify-between gap-4 text-xs text-muted-foreground">
              <span className="truncate">
                {status?.message
                  ? t(status.message, status.message_vars ?? undefined)
                  : t("조판 대기")}
              </span>
              <span className="tabular-nums">{pct}%</span>
            </div>
            <Progress value={pct} />
          </div>
        )}
        <div className="flex items-center gap-2">
          <Button
            variant="ghost"
            size="sm"
            disabled={!dirty && !preview}
            onClick={() => {
              setDraft({ ...saved, theme: savedTheme })
              onReset()
            }}
          >
            {t("되돌리기")}
          </Button>
          <div className="flex-1" />
          <Button
            size="sm"
            disabled={busy || applying || (!dirty && !preview)}
            onClick={apply}
          >
            {(busy || applying) && <Spinner />}
            {t("적용")}
          </Button>
        </div>
      </div>
    </aside>
  )
}

type FontItem = { value: string; label: string }

/** Any installed font that can set the language, searchable; "" = the theme's. */
function FontPicker({
  label,
  lang,
  value,
  onChange,
}: {
  label: string
  lang: string
  value: string
  onChange: (family: string) => void
}) {
  const [fonts, setFonts] = React.useState<FontItem[]>([])
  React.useEffect(() => {
    api
      .fonts(lang)
      .then((list) =>
        setFonts(list.map((f) => ({ value: f.family, label: f.label })))
      )
      .catch(() => setFonts([]))
  }, [lang])
  const items: FontItem[] = [{ value: "", label: t("테마 기본") }, ...fonts]
  // a saved font that is no longer installed still shows by name
  const selected = items.find((f) => f.value === value) ?? {
    value,
    label: value,
  }

  return (
    <Combobox
      items={items}
      value={selected}
      onValueChange={(v) => onChange((v as FontItem | null)?.value ?? "")}
      itemToStringLabel={(f: FontItem) => f.label}
      isItemEqualToValue={(a: FontItem, b: FontItem) => a.value === b.value}
    >
      <ComboboxInput
        aria-label={label}
        placeholder={t("글꼴 검색")}
        className="w-full"
      />
      <ComboboxContent>
        <ComboboxEmpty>{t("맞는 글꼴이 없습니다")}</ComboboxEmpty>
        <ComboboxList>
          {(f: FontItem) => (
            <ComboboxItem key={f.value} value={f}>
              <span
                className="truncate"
                style={f.value ? { fontFamily: `"${f.value}"` } : undefined}
              >
                {f.label}
              </span>
            </ComboboxItem>
          )}
        </ComboboxList>
      </ComboboxContent>
    </Combobox>
  )
}
