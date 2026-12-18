import { Page, PageHeader } from "@/components/page-header"
import { ThemeSelect } from "@/components/theme-switch"
import { UpdateSettings } from "@/components/update-settings"
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldSeparator,
  FieldTitle,
} from "@/components/ui/field"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { TRANSLATION_LANGS } from "@/lib/api"
import { lang, setLang, t, type Lang } from "@/lib/i18n"

const LANGS = Object.entries(TRANSLATION_LANGS) as [Lang, string][]

export function SettingsPage() {
  return (
    <Page>
      <PageHeader title={t("설정")} />
      <FieldGroup>
        <Field orientation="responsive" className="items-center">
          <FieldContent>
            <FieldTitle>{t("언어")}</FieldTitle>
            <FieldDescription>
              {t("메뉴와 안내 문구를 표시할 언어입니다")}
            </FieldDescription>
          </FieldContent>
          <Select
            value={lang}
            onValueChange={(v) => v && v !== lang && setLang(v as Lang)}
            items={LANGS.map(([value, label]) => ({ value, label }))}
          >
            <SelectTrigger aria-label={t("언어")} className="min-w-36">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {/* each language under its own name */}
              {LANGS.map(([code, name]) => (
                <SelectItem
                  key={code}
                  value={code}
                  lang={code === "zh" ? "zh-Hans" : code}
                >
                  {name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <FieldSeparator />
        <Field orientation="responsive" className="items-center">
          <FieldContent>
            <FieldTitle>{t("테마")}</FieldTitle>
            <FieldDescription>
              {t("화면을 밝게, 어둡게, 또는 시스템 설정에 맞춰 표시합니다")}
            </FieldDescription>
          </FieldContent>
          <ThemeSelect />
        </Field>
        <FieldSeparator />
        <UpdateSettings />
      </FieldGroup>
    </Page>
  )
}
