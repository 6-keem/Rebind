import * as React from "react"
import { DownloadIcon, RefreshCwIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldTitle,
} from "@/components/ui/field"
import { Spinner } from "@/components/ui/spinner"
import { Switch } from "@/components/ui/switch"
import { toast } from "@/components/ui/toast"
import { api, type UpdateInfo } from "@/lib/api"
import { t } from "@/lib/i18n"

export const AUTO_UPDATE_KEY = "rebind.autoUpdateCheck"
export const SKIPPED_KEY = "rebind.skippedVersion"

/** Settings rows: current version, manual check, auto-check on launch. */
export function UpdateSettings() {
  const [version, setVersion] = React.useState<string | null>(null)
  const [info, setInfo] = React.useState<UpdateInfo | null>(null)
  const [checking, setChecking] = React.useState(false)
  const [auto, setAuto] = React.useState(
    () => localStorage.getItem(AUTO_UPDATE_KEY) !== "false"
  )
  const [skipped, setSkipped] = React.useState(() =>
    localStorage.getItem(SKIPPED_KEY)
  )

  React.useEffect(() => {
    api.version().then(
      (v) => setVersion(v.version),
      () => {}
    )
  }, [])

  const check = async () => {
    setChecking(true)
    try {
      setInfo(await api.checkUpdate())
    } catch (e) {
      toast.add({
        type: "error",
        title: t("업데이트를 확인하지 못했습니다"),
        description: (e as Error).message,
      })
    } finally {
      setChecking(false)
    }
  }

  const skip = (v: string | null) => {
    setSkipped(v)
    if (v) localStorage.setItem(SKIPPED_KEY, v)
    else localStorage.removeItem(SKIPPED_KEY)
  }

  const fresh = info?.available && skipped !== info.latest
  const note =
    info && !info.configured
      ? ` · ${t("배포처 미설정")}`
      : info && !info.available
        ? ` · ${t("최신 버전")}`
        : info?.available && !fresh
          ? ` · ${t("{version} 건너뜀", { version: info.latest! })}`
          : ""

  return (
    <>
      <Field orientation="responsive" className="items-center">
        <FieldContent>
          <FieldTitle>{t("버전")}</FieldTitle>
          <FieldDescription>
            Rebind {version ?? "…"}
            {note}
          </FieldDescription>
        </FieldContent>
        {fresh ? (
          <div className="flex gap-1">
            <Button variant="ghost" onClick={() => skip(info.latest!)}>
              {t("건너뛰기")}
            </Button>
            <Button
              title={info.notes || undefined}
              disabled={!info.url}
              onClick={() =>
                api.downloadUpdate().catch((e: Error) =>
                  toast.add({
                    type: "error",
                    title: t("다운로드를 열지 못했습니다"),
                    description: e.message,
                  })
                )
              }
            >
              <DownloadIcon />
              {t("{version} 받기", { version: info.latest! })}
            </Button>
          </div>
        ) : (
          <Button variant="outline" onClick={check} disabled={checking}>
            {checking ? <Spinner /> : <RefreshCwIcon />}
            {t("업데이트 확인")}
          </Button>
        )}
      </Field>

      <Field orientation="horizontal" className="items-center">
        <FieldContent>
          <FieldTitle>{t("시작할 때 업데이트 확인")}</FieldTitle>
          <FieldDescription>
            {t("새 버전이 있으면 알려 줍니다. 설치는 직접 고릅니다")}
          </FieldDescription>
        </FieldContent>
        <Switch
          checked={auto}
          onCheckedChange={(on) => {
            setAuto(on)
            localStorage.setItem(AUTO_UPDATE_KEY, String(on))
          }}
          aria-label={t("시작할 때 업데이트 확인")}
        />
      </Field>
    </>
  )
}
