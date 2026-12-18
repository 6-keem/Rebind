import { flushSync } from "react-dom"

type Theme = "light" | "dark" | "system"

/** Switch theme with a circular reveal from the click point (View Transitions API, falls back to instant). */
export function switchTheme(
  next: Theme,
  setTheme: (t: Theme) => void,
  origin?: { x: number; y: number }
) {
  const dark =
    next === "dark" ||
    (next === "system" && matchMedia("(prefers-color-scheme: dark)").matches)
  const apply = () => {
    // set the class synchronously so the transition snapshots the new theme
    document.documentElement.classList.toggle("dark", dark)
    document.documentElement.classList.toggle("light", !dark)
    flushSync(() => setTheme(next))
  }

  if (
    !document.startViewTransition ||
    matchMedia("(prefers-reduced-motion: reduce)").matches
  ) {
    return apply()
  }

  const x = origin?.x ?? innerWidth / 2
  const y = origin?.y ?? innerHeight / 2
  const r = Math.hypot(
    Math.max(x, innerWidth - x),
    Math.max(y, innerHeight - y)
  )
  document.startViewTransition(apply).ready.then(() => {
    document.documentElement.animate(
      {
        clipPath: [
          `circle(0 at ${x}px ${y}px)`,
          `circle(${r}px at ${x}px ${y}px)`,
        ],
      },
      {
        duration: 550,
        easing: "cubic-bezier(0.22, 1, 0.36, 1)",
        pseudoElement: "::view-transition-new(root)",
      }
    )
  })
}
