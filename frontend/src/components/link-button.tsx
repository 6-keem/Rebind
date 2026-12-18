import * as React from "react"

import { Button } from "@/components/ui/button"

/** Button that navigates; a plain disabled button when it can't. */
export function LinkButton({
  href,
  download,
  disabled,
  ...props
}: React.ComponentProps<typeof Button> & {
  href: string
  download?: boolean
}) {
  if (disabled) return <Button disabled {...props} />
  return (
    <Button
      nativeButton={false}
      render={<a href={href} download={download || undefined} />}
      {...props}
    />
  )
}
