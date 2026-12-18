// Hooks for the desktop app (desktop/src-tauri). In a plain browser none of this is used.
import { toast } from "@/components/ui/toast"
import { AUTO_UPDATE_KEY, SKIPPED_KEY } from "@/components/update-settings"
import { api } from "@/lib/api"
import { t } from "@/lib/i18n"

declare global {
  interface Window {
    // injected by Tauri into the app window
    __TAURI_INTERNALS__?: {
      invoke: (cmd: string, args?: Record<string, unknown>) => Promise<unknown>
    }
    // called by the desktop app when a download has been saved
    __rebindDownloaded?: (d: { id: number; name: string }) => void
  }
}

export function setupDesktop() {
  const tauri = window.__TAURI_INTERNALS__
  if (!tauri) return
  // the tab bar takes the title bar's place next to the window buttons (index.css)
  if (navigator.userAgent.includes("Mac")) {
    const root = document.documentElement
    root.classList.add("desktop-mac")
    // full screen hides the window buttons (ask the window: on a notched Mac it stops below the
    // notch, so it is never as tall as the screen)
    const fullscreen = () =>
      void tauri
        .invoke("is_fullscreen")
        .then((on) => root.classList.toggle("fullscreen", on === true))
    fullscreen()
    // resize events come during the full screen animation, before the window reports the new
    // state, so look again once it has settled
    let settle: number | undefined
    window.addEventListener("resize", () => {
      fullscreen()
      clearTimeout(settle)
      settle = window.setTimeout(fullscreen, 800)
    })
  }
  const folder = navigator.userAgent.includes("Windows")
    ? t("폴더에서 보기")
    : t("Finder에서 보기")
  window.__rebindDownloaded = ({ id, name }) => {
    toast.add({
      type: "success",
      title: t("PDF를 저장했습니다"),
      description: `${t("다운로드 폴더")} · ${name}`,
      actionProps: {
        children: folder,
        onClick: () => void tauri.invoke("reveal_download", { id }),
      },
    })
  }
}

/** On launch, tell the user about a new version (unless turned off or that version skipped). */
export function checkUpdateOnLaunch() {
  if (localStorage.getItem(AUTO_UPDATE_KEY) === "false") return
  api.checkUpdate().then(
    (u) => {
      if (!u.available || u.latest === localStorage.getItem(SKIPPED_KEY)) return
      toast.add({
        title: t("Rebind {version} 업데이트가 있습니다", {
          version: u.latest!,
        }),
        actionProps: {
          children: t("자세히"),
          onClick: () => (location.hash = "#/settings"),
        },
      })
    },
    () => {}
  )
}
