import * as React from "react"
import {
  ChevronLeftIcon,
  ChevronRightIcon,
  DownloadIcon,
  MinusIcon,
  PaletteIcon,
  PlusIcon,
} from "lucide-react"

import { LinkButton } from "@/components/link-button"
import { Button } from "@/components/ui/button"
import { ButtonGroup } from "@/components/ui/button-group"
import { Separator } from "@/components/ui/separator"
import { Toggle } from "@/components/ui/toggle"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { t } from "@/lib/i18n"

/** Floating toolbar at the bottom of the reading stage. */
export function ReaderDock({
  onPrev,
  onNext,
  spread,
  onSpread,
  zoom,
  onZoomBy,
  onFit,
  styleOpen,
  onStyleOpen,
  pdfHref,
  pdfNote,
  translation,
}: {
  onPrev?: () => void
  onNext?: () => void
  spread: boolean
  onSpread: (spread: boolean) => void
  zoom: number | null
  onZoomBy: (f: number) => void
  onFit: () => void
  styleOpen: boolean
  onStyleOpen: (open: boolean) => void
  /** null while no PDF is available */
  pdfHref: string | null
  /** why the PDF can't be downloaded right now */
  pdfNote?: string | null
  /** original / translation switch, when the book has a translation */
  translation: {
    name: string
    lang: string
    on: boolean
    onChange: (on: boolean) => void
  } | null
}) {
  const sep = <Separator orientation="vertical" className="my-1" />
  return (
    <div className="pointer-events-none absolute inset-x-0 bottom-4 flex justify-center px-3">
      <div
        role="toolbar"
        aria-label={t("보기 도구")}
        className="pointer-events-auto flex max-w-full [scrollbar-width:none] items-center gap-1.5 overflow-x-auto rounded-full border bg-background/90 p-1.5 shadow-md backdrop-blur"
      >
        <ButtonGroup>
          <Tip label={t("이전 장")}>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={t("이전 장")}
              disabled={!onPrev}
              onClick={onPrev}
            >
              <ChevronLeftIcon />
            </Button>
          </Tip>
          <Tip label={t("다음 장")}>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={t("다음 장")}
              disabled={!onNext}
              onClick={onNext}
            >
              <ChevronRightIcon />
            </Button>
          </Tip>
        </ButtonGroup>
        {sep}
        <DockSelect
          label={t("보기 방식")}
          value={spread ? "spread" : "single"}
          onChange={(v) => onSpread(v === "spread")}
          options={[
            { value: "spread", label: t("양면") },
            { value: "single", label: t("한 면") },
          ]}
        />
        {sep}
        <ButtonGroup>
          <Tip label={t("축소")}>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={t("축소")}
              onClick={() => onZoomBy(1 / 1.15)}
            >
              <MinusIcon />
            </Button>
          </Tip>
          <Tip label={t("화면에 맞춤")}>
            <Button
              variant="ghost"
              size="sm"
              className="w-14 tabular-nums"
              aria-label={t("화면에 맞춤")}
              onClick={onFit}
            >
              {zoom == null ? t("맞춤") : `${Math.round(zoom * 100)}%`}
            </Button>
          </Tip>
          <Tip label={t("확대")}>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={t("확대")}
              onClick={() => onZoomBy(1.15)}
            >
              <PlusIcon />
            </Button>
          </Tip>
        </ButtonGroup>
        {translation && (
          <>
            {sep}
            <DockSelect
              label={t("원문/번역")}
              value={translation.on ? "tr" : "orig"}
              onChange={(v) => translation.onChange(v === "tr")}
              options={[
                { value: "orig", label: t("원문") },
                {
                  value: "tr",
                  label: translation.name,
                  lang:
                    translation.lang === "zh" ? "zh-Hans" : translation.lang,
                },
              ]}
            />
          </>
        )}
        {sep}
        <Toggle size="sm" pressed={styleOpen} onPressedChange={onStyleOpen}>
          <PaletteIcon />
          {t("스타일")}
        </Toggle>
        {sep}
        <Tip label={pdfNote ?? t("PDF 내보내기")}>
          <LinkButton
            size="sm"
            className="rounded-full"
            href={pdfHref ?? ""}
            download
            disabled={!pdfHref}
            aria-label={t("PDF 내보내기")}
          >
            <DownloadIcon />
            PDF
          </LinkButton>
        </Tip>
      </div>
    </div>
  )
}

function Tip({
  label,
  children,
}: {
  label: string
  children: React.ReactElement
}) {
  return (
    <Tooltip>
      <TooltipTrigger render={children} />
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}

/** A compact dropdown that sits flat in the dock like its buttons. */
function DockSelect({
  label,
  value,
  onChange,
  options,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  options: { value: string; label: string; lang?: string }[]
}) {
  return (
    <Select
      value={value}
      onValueChange={(v) => v && onChange(v as string)}
      items={options.map(({ value, label }) => ({ value, label }))}
    >
      <SelectTrigger
        size="sm"
        aria-label={label}
        className="rounded-full bg-transparent hover:bg-accent"
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value} lang={o.lang}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
