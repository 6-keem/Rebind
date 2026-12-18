import { cn } from "@/lib/utils"

/** The app icon (desktop/icon.svg), drawn in the theme's colours. */
export function Logo({ className }: { className?: string }) {
  return (
    <svg
      viewBox="64 64 896 896"
      aria-hidden
      className={cn("size-6", className)}
    >
      <rect
        x="64"
        y="64"
        width="896"
        height="896"
        rx="200"
        className="fill-foreground"
      />
      <path
        d="M300 300 q212 -60 212 40 v420 q0 -100 -212 -40 z"
        className="fill-background"
      />
      <path
        d="M724 300 q-212 -60 -212 40 v420 q0 -100 212 -40 z"
        className="fill-background/80"
      />
    </svg>
  )
}
