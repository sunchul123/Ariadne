const fs = require('node:fs/promises')
const path = require('node:path')

// Inventory only. No file bodies or absolute paths leave this process.
async function inventory(root) {
  const folders = [[root, 0]], files = []
  const allowed = new Set(['.pdf','.docx','.pptx','.md','.txt','.py','.ipynb','.csv','.xlsx','.epub'])
  let visited = 0, truncated = false
  while (folders.length) {
    const [folder, depth] = folders.shift()
    let dir
    try { dir = await fs.opendir(folder) }
    catch (error) { if (depth === 0) throw error; truncated = true; continue }
    for await (const entry of dir) {
      if (++visited > 5000 || files.length >= 300) return {files, truncated:true}
      if (entry.isSymbolicLink() || entry.name.startsWith('.') || entry.name === 'node_modules') continue
      const full = path.join(folder,entry.name)
      if (entry.isDirectory()) {
        if (depth < 5) folders.push([full,depth+1])
        else truncated = true
      } else if (entry.isFile() && allowed.has(path.extname(entry.name).toLowerCase())) {
        files.push(path.relative(root,full))
      }
    }
  }
  return {files:files.sort((a,b)=>a.localeCompare(b,'zh-CN',{numeric:true})),truncated}
}
module.exports = { inventory }
