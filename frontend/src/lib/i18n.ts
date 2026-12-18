import { en } from "@/lib/i18n/en"
import { ja } from "@/lib/i18n/ja"
import { zh } from "@/lib/i18n/zh"

export type Lang = "ko" | "en" | "ja" | "zh"

const KEY = "rebind.lang"

function detect(): Lang {
  const saved = localStorage.getItem(KEY)
  if (saved === "ko" || saved === "en" || saved === "ja" || saved === "zh")
    return saved
  const nav = navigator.language.toLowerCase()
  if (nav.startsWith("ja")) return "ja"
  if (nav.startsWith("zh")) return "zh"
  if (nav.startsWith("ko")) return "ko"
  return "en"
}

/** fixed until reload: setLang reloads the page */
export const lang: Lang = detect()

const dict: Record<string, string> | null =
  lang === "en" ? en : lang === "ja" ? ja : lang === "zh" ? zh : null

/** The Korean source string is the key; falls back to it when untranslated. */
export function t(ko: string, vars?: Record<string, string | number>): string {
  let s = dict?.[ko] ?? ko
  // English plurals: "{n} books" -> "1 book"
  if (lang === "en" && vars?.n === 1) s = s.replace(/\{n\} (\w+?)s\b/, "{n} $1")
  if (!vars) return s
  return s.replace(/\{(\w+)\}/g, (m, k: string) =>
    k in vars ? String(vars[k]) : m
  )
}

export function setLang(l: Lang) {
  localStorage.setItem(KEY, l)
  location.reload()
}

document.documentElement.lang = lang
