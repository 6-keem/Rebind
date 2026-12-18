import { MonitorIcon, MoonIcon, SunIcon } from "lucide-react"

import { useTheme } from "@/components/theme-provider"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { t } from "@/lib/i18n"
import { switchTheme } from "@/lib/theme-transition"

const THEMES = [
  { value: "light", label: t("라이트"), icon: SunIcon },
  { value: "dark", label: t("다크"), icon: MoonIcon },
  { value: "system", label: t("시스템"), icon: MonitorIcon },
] as const

/** Light / dark / system, as a dropdown. */
export function ThemeSelect() {
  const { theme, setTheme } = useTheme()
  return (
    <Select
      value={theme}
      onValueChange={(v) => v && switchTheme(v as typeof theme, setTheme)}
      items={THEMES.map(({ value, label }) => ({ value, label }))}
    >
      <SelectTrigger aria-label={t("테마")} className="min-w-36">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {THEMES.map(({ value, label, icon: Icon }) => (
          <SelectItem key={value} value={value}>
            <Icon />
            {label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
