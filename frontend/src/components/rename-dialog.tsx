import * as React from "react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { toast } from "@/components/ui/toast"
import { api, type BookSummary } from "@/lib/api"
import { t } from "@/lib/i18n"

/** Edit a book's title and author. Saving typesets the book again (running heads use the title).
 *  Mount it only while open, so each opening starts from the book's current values. */
export function RenameDialog({
  book,
  open,
  onOpenChange,
  onSaved,
}: {
  book: BookSummary
  open: boolean
  onOpenChange: (open: boolean) => void
  onSaved: () => void
}) {
  const [title, setTitle] = React.useState(book.title)
  const [author, setAuthor] = React.useState(book.author ?? "")
  const [saving, setSaving] = React.useState(false)

  const changed =
    title.trim() !== book.title || author.trim() !== (book.author ?? "")

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!title.trim() || !changed) return
    setSaving(true)
    try {
      await api.rename(book.id, { title, author })
      onOpenChange(false)
      onSaved()
    } catch (err) {
      toast.add({
        type: "error",
        title: t("이름을 바꾸지 못했습니다"),
        description: (err as Error).message,
      })
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form onSubmit={save} className="grid gap-6">
          <DialogHeader>
            <DialogTitle>{t("이름 변경")}</DialogTitle>
            <DialogDescription>
              {t("저장하면 머리글과 PDF에 반영되도록 다시 조판합니다.")}
            </DialogDescription>
          </DialogHeader>
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor={`title-${book.id}`}>{t("제목")}</FieldLabel>
              <Input
                id={`title-${book.id}`}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                autoFocus
                required
              />
            </Field>
            <Field>
              <FieldLabel htmlFor={`author-${book.id}`}>{t("저자")}</FieldLabel>
              <Input
                id={`author-${book.id}`}
                value={author}
                onChange={(e) => setAuthor(e.target.value)}
              />
            </Field>
          </FieldGroup>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              {t("취소")}
            </Button>
            <Button
              type="submit"
              disabled={!title.trim() || !changed || saving}
            >
              {saving && <Spinner />}
              {t("저장")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
