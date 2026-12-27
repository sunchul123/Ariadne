const { spawn } = require('node:child_process')
const { createInterface } = require('node:readline')

class Engine {
  constructor(command, args) {
    this.queue = new Map()
    this.sequence = 0
    this.proc = spawn(command, args, {
      windowsHide: true, stdio: ['pipe', 'pipe', 'inherit'],
      env: { ...process.env, PYTHONUTF8: '1' }
    })
    const failed = () => {
      this.closed = true
      for (const waiter of this.queue.values()) waiter.reject(new Error('学习服务已退出，请重新启动 Ariadne'))
      this.queue.clear()
    }
    this.proc.once('error', failed)
    this.proc.once('exit', failed)
    this.proc.stdin.on('error', failed)
    createInterface({input:this.proc.stdout}).on('line', line => {
      let message
      try { message = JSON.parse(line) } catch { this.proc.kill(); return }
      const waiter = this.queue.get(message.id)
      if (!waiter) return
      this.queue.delete(message.id)
      if (message.error) waiter.reject(new Error(message.error.message))
      else waiter.resolve(message.result)
    })
  }
  call(method, params) {
    if (this.closed || this.proc.stdin.writableEnded) return Promise.reject(new Error('学习服务不可用'))
    if (this.queue.size >= 48) return Promise.reject(new Error('学习服务繁忙'))
    const id = ++this.sequence
    return new Promise((resolve,reject) => {
      const timer = setTimeout(() => {
        this.queue.delete(id)
        reject(new Error('本地服务超时'))
      }, 65000)
      this.queue.set(id, {
        resolve(value) { clearTimeout(timer); resolve(value) },
        reject(err) { clearTimeout(timer); reject(err) }
      })
      this.proc.stdin.write(JSON.stringify({jsonrpc:'2.0', id, method, params}) + '\n')
    })
  }
  async request(req, url) {
    const headers = {}
    for (const key of ['content-type','authorization']) {
      if (req.headers.has(key)) headers[key] = req.headers.get(key)
    }
    const data = Buffer.from(await req.arrayBuffer())
    if (data.length > 21 * 1024 * 1024) return Response.json({message:'文件不能超过 20 MB'}, {status:413})
    const res = await this.call('api.request', {
      path:url.pathname + url.search, verb:req.method, headers, body:data.toString('base64')
    })
    return new Response(res.status === 204 ? null : Buffer.from(res.body,'base64'), {
      status:res.status, headers:{'content-type':res.mime, 'cache-control':'no-store'}
    })
  }
  close() {
    if (this.closed) return
    this.proc.stdin.end()
    setTimeout(() => { if (!this.closed) this.proc.kill() }, 4000).unref()
  }
}
module.exports = { Engine }
