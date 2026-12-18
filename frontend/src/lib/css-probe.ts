// Reads the values a selector currently gets in the rendered book (the reader's iframe),
// so the style panel can insert a rule that only needs its values edited.

import { t } from "@/lib/i18n"

/** A selector the style panel offers, with the properties worth editing. */
export type SelectorSpec = { sel: string; label: string; props: string[] }

export const SELECTORS: SelectorSpec[] = [
  { sel: "@page", label: t("판형과 여백"), props: ["size", "margin"] },
  {
    sel: "@page :left",
    label: t("왼쪽 쪽 여백"),
    props: ["margin-left", "margin-right"],
  },
  {
    sel: "@page :right",
    label: t("오른쪽 쪽 여백"),
    props: ["margin-left", "margin-right"],
  },
  {
    sel: ":root",
    label: t("글꼴 변수"),
    props: ["--serif", "--sans", "--mono"],
  },
  {
    sel: "body",
    label: t("본문 글자 크기, 줄 간격"),
    props: ["font-size", "line-height"],
  },
  {
    sel: "body.kind-chapter",
    label: t("파트 종류별 (front, index 등)"),
    props: ["font-size", "line-height"],
  },
  {
    sel: ".opener .op-num",
    label: t("장 표지 번호"),
    props: ["font-size", "color"],
  },
  {
    sel: ".opener .op-title",
    label: t("장 표지 제목"),
    props: ["font-size", "color"],
  },
  {
    sel: ".plain-opener h1",
    label: t("장이 아닌 파트의 첫 제목"),
    props: ["font-size", "color"],
  },
  { sel: ".runhead", label: t("머리글"), props: ["font-size", "color"] },
  {
    sel: ".runhead .folio",
    label: t("쪽 번호"),
    props: ["font-size", "color"],
  },
  {
    sel: "h2",
    label: t("절 제목"),
    props: ["font-size", "color", "margin-top", "margin-bottom"],
  },
  {
    sel: "h3",
    label: t("소절 제목"),
    props: ["font-size", "color", "margin-top", "margin-bottom"],
  },
  { sel: "h2 .num", label: t("절 번호"), props: ["color"] },
  {
    sel: "p",
    label: t("문단"),
    props: ["text-indent", "margin-bottom", "text-align"],
  },
  {
    sel: "blockquote",
    label: t("인용"),
    props: ["font-size", "font-style", "margin-left"],
  },
  { sel: ".attrib", label: t("인용 출처"), props: ["font-size", "text-align"] },
  {
    sel: "aside.sidebar",
    label: t("사이드바"),
    props: ["background-color", "padding", "font-size"],
  },
  {
    sel: "aside.note",
    label: t("참고 상자"),
    props: ["background-color", "padding", "font-size"],
  },
  { sel: "figcaption", label: t("그림 캡션"), props: ["font-size", "color"] },
  {
    sel: "figcaption .label",
    label: t("캡션 번호"),
    props: ["font-weight", "color"],
  },
  { sel: "figure.table table", label: t("표"), props: ["font-size"] },
  { sel: ".example pre code", label: t("코드"), props: ["font-size"] },
  { sel: ".toc-ch", label: t("목차 장"), props: ["font-size"] },
  { sel: ".toc-row.l2", label: t("목차 절"), props: ["font-size"] },
  { sel: "ol.refs", label: t("참고문헌, 각주"), props: ["font-size"] },
]

const px = (v: string) => (v.endsWith("px") ? parseFloat(v) : NaN)
const round = (n: number, d = 1) => String(Math.round(n * 10 ** d) / 10 ** d)

/** Print-friendly units: type sizes in pt, other lengths in mm, colours in hex. */
function pretty(prop: string, value: string): string {
  const v = value.trim()
  const rgb = v.match(/^rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)$/)
  if (rgb) {
    if (rgb[4] === "0") return "transparent"
    const hex = rgb
      .slice(1, 4)
      .map((n) => Number(n).toString(16).padStart(2, "0"))
      .join("")
    return `#${hex}`
  }
  return v.replace(/-?[\d.]+px/g, (m) => {
    const n = px(m)
    if (n === 0) return "0"
    return prop === "font-size" || prop === "line-height"
      ? `${round(n * 0.75)}pt`
      : `${round((n * 25.4) / 96)}mm`
  })
}

/** Build `compound compound …` (descendant combinators only) as nested elements. */
function build(
  doc: Document,
  sel: string
): { root: Element; leaf: Element } | null {
  let root: Element | null = null
  let leaf: Element | null = null
  for (const part of sel.trim().split(/\s+/)) {
    const m = part.match(/^([a-z][a-z0-9]*)?((?:\.[\w-]+)*)$/i)
    if (!m) return null
    const el = doc.createElement(m[1] || "div")
    for (const c of m[2].split(".").filter(Boolean)) el.classList.add(c)
    if (leaf) leaf.appendChild(el)
    else root = el
    leaf = el
  }
  return root && leaf ? { root, leaf } : null
}

/** The values `spec`'s properties have now, or null where they can't be read. */
export function currentValues(
  doc: Document | null | undefined,
  spec: SelectorSpec
): Record<string, string | null> {
  const out: Record<string, string | null> = Object.fromEntries(
    spec.props.map((p) => [p, null])
  )
  // the PDF view (pdfview.js) has no laid-out HTML to read values from
  if (!doc?.body || !doc.querySelector(".pagedjs_page_content")) return out

  // page boxes: Paged.js exposes the resolved size and margins as variables
  if (spec.sel.startsWith("@page")) {
    const page =
      doc.querySelector(
        spec.sel.includes(":left")
          ? ".pagedjs_left_page"
          : ".pagedjs_right_page"
      ) ?? doc.querySelector(".pagedjs_page")
    const root = getComputedStyle(doc.documentElement)
    const cs = page ? getComputedStyle(page) : root
    const v = (name: string) => cs.getPropertyValue(`--pagedjs-${name}`).trim()
    const size = `${root.getPropertyValue("--pagedjs-width").trim()} ${root.getPropertyValue("--pagedjs-height").trim()}`
    for (const p of spec.props) {
      if (p === "size") out[p] = size.trim() || null
      else if (p === "margin")
        out[p] =
          ["margin-top", "margin-right", "margin-bottom", "margin-left"]
            .map(v)
            .join(" ")
            .trim() || null
      else out[p] = v(p) || null
    }
    return out
  }

  if (spec.sel === ":root") {
    const cs = getComputedStyle(doc.documentElement)
    for (const p of spec.props) out[p] = cs.getPropertyValue(p).trim() || null
    return out
  }

  // body.kind-x only matches when the shown part is of that kind
  if (spec.sel.startsWith("body")) {
    if (!doc.body.matches(spec.sel)) return out
    const cs = getComputedStyle(doc.body)
    for (const p of spec.props) out[p] = pretty(p, cs.getPropertyValue(p))
    return out
  }

  // an element on the page if there is one, else a hidden stand-in inside the page content
  let el = doc.querySelector(spec.sel)
  let probe: Element | null = null
  if (!el) {
    const built = build(doc, spec.sel)
    const host = doc.querySelector(".pagedjs_page_content > div") ?? doc.body
    if (built) {
      probe = built.root
      ;(probe as HTMLElement).style.cssText =
        "position:absolute;visibility:hidden;pointer-events:none"
      host.appendChild(probe)
      el = built.leaf
    }
  }
  if (el) {
    const cs = getComputedStyle(el)
    for (const p of spec.props) out[p] = pretty(p, cs.getPropertyValue(p))
  }
  probe?.remove()
  return out
}

/** `sel {\n  prop: value;\n}` with the current values (blank where unknown). */
export function ruleFor(
  spec: SelectorSpec,
  values: Record<string, string | null>
) {
  const body = spec.props.map((p) => `  ${p}: ${values[p] ?? ""};`).join("\n")
  return `${spec.sel} {\n${body}\n}`
}

/** Where `sel { … }` already is in css, as [start, end] of the whole rule. */
export function findRule(css: string, sel: string): [number, number] | null {
  const esc = sel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+")
  const m = new RegExp(`(^|[}\\s])(${esc})\\s*\\{`, "m").exec(css)
  if (!m) return null
  const start = m.index + m[1].length
  const close = css.indexOf("}", m.index + m[0].length)
  return [start, close === -1 ? css.length : close + 1]
}
