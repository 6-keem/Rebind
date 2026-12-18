// Copy third-party web assets from node_modules into web/vendor/ (served at /static/vendor/).
import { cpSync, mkdirSync, readdirSync, rmSync } from "node:fs"
import { resolve } from "node:path"

const modules = resolve(import.meta.dirname, "../node_modules")
const out = resolve(import.meta.dirname, "../../web/vendor")

function copy(from, to) {
  mkdirSync(resolve(out, to, ".."), { recursive: true })
  cpSync(resolve(modules, from), resolve(out, to))
}

rmSync(out, { recursive: true, force: true })

copy("pagedjs/dist/paged.polyfill.js", "paged.polyfill.js")
copy("pagedjs/LICENSE.md", "pagedjs-LICENSE.md")

for (const name of ["pdf.min.mjs", "pdf.worker.min.mjs"]) copy(`pdfjs-dist/build/${name}`, `pdfjs/${name}`)
copy("pdfjs-dist/LICENSE", "pdfjs/LICENSE")

// Latin fonts: latin and latin-ext subsets, 400/600/700, normal and italic
for (const font of ["source-serif-4", "source-sans-3", "jetbrains-mono"]) {
  for (const subset of ["latin", "latin-ext"])
    for (const weight of [400, 600, 700])
      for (const style of ["normal", "italic"]) {
        const file = `${font}-${subset}-${weight}-${style}.woff2`
        copy(`@fontsource/${font}/files/${file}`, `fonts/${file}`)
      }
  copy(`@fontsource/${font}/LICENSE`, `fonts/${font}-LICENSE`)
}

// Noto Serif KR: every numbered (Korean) subset, 400/600 normal
const kr = "@fontsource/noto-serif-kr"
for (const file of readdirSync(resolve(modules, kr, "files")))
  if (/^noto-serif-kr-\d+-(400|600)-normal\.woff2$/.test(file))
    copy(`${kr}/files/${file}`, `fonts/noto-serif-kr/${file}`)
copy(`${kr}/LICENSE`, "fonts/noto-serif-kr/LICENSE")

console.log(`vendor assets copied to ${out}`)
