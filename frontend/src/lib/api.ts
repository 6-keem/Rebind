import { lang as uiLang, t } from "@/lib/i18n"

export type BookState = "queued" | "extracting" | "layout" | "ready" | "error"

export type BookSummary = {
  id: string
  title: string
  author?: string
  state: BookState
  progress?: number
  /** Korean UI string (an i18n key); message_vars fill its {placeholders} */
  message?: string
  message_vars?: MessageVars | null
  filename?: string
  created?: number
  format?: string
  has_pdf?: boolean
  /** cover image URL, null when the book has none yet */
  cover?: string | null
  /** epoch seconds */
  opened?: number | null
  edited?: number | null
  /** when it was moved to the trash */
  trashed?: number | null
}

export type MessageVars = Record<string, string | number>

export type Heading = {
  id: string
  level: number
  num: string | null
  text: string
}

export type Part = {
  key: string
  kind: "cover" | "front" | "preface" | "toc" | "chapter" | "back" | "index"
  title: string
  num: number | null
  headings?: Heading[]
}

export type Layout = {
  parts?: Record<
    string,
    { start: number; style: string; pages: number; label: string }
  >
  anchors?: Record<string, { part: string; page: number; label: string }>
}

export type BookStyle = {
  theme: string
  css: string
  /** installed font family for the body text; "" = the theme's */
  font?: string
  /** light text on dark pages; diagrams are inverted, photos kept */
  dark?: boolean
}

export type BookStatus = {
  state?: BookState
  progress?: number
  /** Korean UI string (an i18n key); message_vars fill its {placeholders} */
  message?: string
  message_vars?: MessageVars | null
}

export type Book = {
  id: string
  title: string
  /** language of the original, when the converter knows it */
  lang?: string
  author?: string
  parts: Part[]
  layout?: Layout
  status?: BookStatus
  style?: BookStyle
  has_pdf?: boolean
  translation?: Translation | null
}

/** A translation exported for / imported from Claude Code (rebind/translation.py). */
export type Translation = {
  /** keys of the parts that have a translation */
  parts: string[]
  /** folder the book was exported to, if it was */
  exported: string | null
  /** target language */
  lang: TranslationLang
  /** the last import, manual or delivered by check.py --deliver */
  report: (ImportReport & { at: number }) | null
  title: string | null
  /** the book's parts with translated titles and headings */
  book_parts: Part[] | null
  layout: Layout
  has_pdf: boolean
  /** the translation's own style (until it is styled, the original's) */
  style?: BookStyle
}

export type TranslationLang = "ko" | "en" | "ja" | "zh"
export const TRANSLATION_LANGS: Record<TranslationLang, string> = {
  ko: "한국어",
  en: "English",
  ja: "日本語",
  zh: "简体中文",
}

export type ImportReport = {
  imported: string[]
  untranslated: string[]
  missing: string[]
  /** rejected: something besides the text changed (check.py errors) */
  broken: { key: string; title: string; reason: string; errors?: string[] }[]
  /** imported, but worth a look: numbers differ, untranslated or much shorter paragraphs */
  warnings: { key: string; title: string; items: string[]; count: number }[]
}

export type Theme = { id: string; name: string; description?: string }

export const BUSY: BookState[] = ["queued", "extracting", "layout"]

export const ACCEPT = ".pdf,.epub,.html,.htm,.md,.markdown,.docx"

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init)
  if (!res.ok) {
    let detail = `${res.status}`
    try {
      const body = await res.json()
      if (typeof body?.detail === "string") detail = t(body.detail)
      // {message, vars}: a Korean template and its placeholders
      else if (typeof body?.detail?.message === "string")
        detail = t(body.detail.message, body.detail.vars)
    } catch {
      // not json
    }
    // the server's messages are Korean; known ones are translated
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
})

export type UpdateInfo = {
  current: string
  /** false until a release feed is set up on the server */
  configured: boolean
  latest?: string
  available?: boolean
  notes?: string
  url?: string | null
}

export const api = {
  books: () => request<BookSummary[]>("/api/books"),
  version: () => request<{ version: string }>("/api/version"),
  checkUpdate: () => request<UpdateInfo>("/api/update"),
  downloadUpdate: () =>
    request<unknown>("/api/update/download", { method: "POST" }),
  trash: () => request<BookSummary[]>("/api/books?trash=true"),
  book: (id: string) => request<Book>(`/api/books/${id}`),
  upload: (file: File) => {
    const fd = new FormData()
    fd.append("file", file)
    return request<{ id: string }>("/api/books", { method: "POST", body: fd })
  },
  /** moves the book to the trash */
  remove: (id: string) =>
    request<unknown>(`/api/books/${id}`, { method: "DELETE" }),
  restore: (id: string) =>
    request<unknown>(`/api/books/${id}/restore`, { method: "POST" }),
  purge: (id: string) =>
    request<unknown>(`/api/books/${id}?permanent=true`, { method: "DELETE" }),
  opened: (id: string) =>
    request<unknown>(`/api/books/${id}/opened`, { method: "POST" }),
  themes: () => request<Theme[]>("/api/themes"),
  saveStyle: (id: string, style: BookStyle, translated = false) =>
    request<unknown>(
      `/api/books/${id}/style${translated ? "?translated=1" : ""}`,
      json("PUT", style)
    ),
  saveDraft: (id: string, style: BookStyle, translated = false) =>
    request<unknown>(
      `/api/books/${id}/draft${translated ? "?translated=1" : ""}`,
      json("PUT", style)
    ),
  rename: (id: string, meta: { title: string; author: string }) =>
    request<unknown>(`/api/books/${id}/meta`, json("PUT", meta)),
  exportTranslation: (id: string, lang: TranslationLang) =>
    request<{ path: string }>(
      `/api/books/${id}/translation/export`,
      json("POST", { lang, ui_lang: uiLang })
    ),
  revealTranslation: (id: string) =>
    request<unknown>(`/api/books/${id}/translation/reveal`, { method: "POST" }),
  /** installed font families that can set text in lang */
  fonts: (lang: string) =>
    request<{ family: string; label: string }[]>(
      `/api/fonts?lang=${encodeURIComponent(lang)}`
    ),
  importTranslation: (id: string) =>
    request<ImportReport>(
      `/api/books/${id}/translation/import`,
      json("POST", { ui_lang: uiLang })
    ),
}

export const pdfUrl = (id: string, translated = false) =>
  `/books/${id}/book.pdf${
    translated ? `?translated=1&label=${encodeURIComponent(t("번역"))}` : ""
  }`
