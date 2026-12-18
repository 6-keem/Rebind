import * as React from "react"

export function PageHeader({
  title,
  eyebrow,
  actions,
  children,
}: {
  title: React.ReactNode
  eyebrow?: React.ReactNode
  actions?: React.ReactNode
  children?: React.ReactNode
}) {
  return (
    <header className="grid gap-4 pb-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          {eyebrow && (
            <div className="mb-2 text-eyebrow text-subtle-foreground">
              {eyebrow}
            </div>
          )}
          <h1 className="text-heading-lg">{title}</h1>
        </div>
        {actions && (
          <div className="flex flex-wrap items-center gap-2">{actions}</div>
        )}
      </div>
      {children}
    </header>
  )
}

/** Standard page frame: width, gutters and the page enter animation. */
export function Page({
  wide,
  children,
}: {
  wide?: boolean
  children: React.ReactNode
}) {
  return (
    <div
      className={`mx-auto w-full animate-fade-up px-5 pt-6 pb-16 sm:px-6 ${wide ? "" : "max-w-6xl"}`}
    >
      {children}
    </div>
  )
}
