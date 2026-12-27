const {app, BrowserWindow, protocol, session, dialog, ipcMain, safeStorage, Menu} = require('electron')
const fs = require('node:fs')
const path = require('node:path')
const {randomBytes} = require('node:crypto')
const {Engine} = require('./engine.cjs')
const {inventory} = require('./folder.cjs')
const productName = require('./package.json').productName
app.setName(productName)

function boot(stage) {
  if(!process.env.LUMINA_BOOT_LOG) return
  try { fs.appendFileSync(process.env.LUMINA_BOOT_LOG,new Date().toISOString()+' '+stage+'\n') }
  catch { /* Diagnostics must never prevent startup. */ }
}
boot('main entry')
const home = process.env.LUMINA_DESKTOP_HOME || path.join(app.getPath('appData'),'Lumina Agent')
fs.mkdirSync(home,{recursive:true})
app.setPath('userData', home)
app.setPath('sessionData', home)
app.setAppUserModelId('Lumina.Agent')
protocol.registerSchemesAsPrivileged([{scheme:'lumina', privileges:{
  standard:true, secure:true, supportFetchAPI:true, corsEnabled:true
}}])
const ui = path.join(__dirname,'ui')
const types = {'.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml','.png':'image/png',
  '.woff2':'font/woff2','.woff':'font/woff','.ttf':'font/ttf','.html':'text/html; charset=utf-8'}
const csp = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'"
let win, engine, ready
function secret() {
  const key = path.join(home,'master.key')
  if (!safeStorage.isEncryptionAvailable() ||
      (process.platform === 'linux' && safeStorage.getSelectedStorageBackend() === 'basic_text'))
    throw new Error('系统密钥存储不可用，无法安全保存模型配置。')
  if (!fs.existsSync(key)) {
    if (fs.existsSync(path.join(home,'data','study.db'))) throw new Error('缺少本机密钥，请恢复 master.key。')
    fs.writeFileSync(key,safeStorage.encryptString(randomBytes(48).toString('hex')),{flag:'wx',mode:0o600})
  }
  return safeStorage.decryptString(fs.readFileSync(key))
}
function trusted(url) {
  const u = new URL(url)
  return u.protocol === 'lumina:' && u.host === 'app' && !u.username && !u.password
}
async function route(request) {
  if (!trusted(request.url)) return new Response(null,{status:403})
  const url = new URL(request.url)
  if (url.pathname.startsWith('/api/')) {
    try {
      await ready
      return await engine.request(request,url)
    } catch {
      return Response.json({message:'无法连接本地学习服务，请重新启动 Ariadne。'},{status:503})
    }
  }
  const name = url.pathname.slice(1)
  const asset = /^assets\/[a-zA-Z0-9_.-]+$/.test(name)
  const file = asset ? name : 'index.html'
  const mime = types[path.extname(file)]
  if (!mime || request.method !== 'GET') return new Response(null,{status:404})
  try {
    return new Response(await fs.promises.readFile(path.join(ui,file)),{headers:{
      'content-type':mime, 'content-security-policy':csp,'x-content-type-options':'nosniff'
    }})
  } catch { return new Response(null,{status:404}) }
}

function overlay(dark) {
  return {color:'#00000000',symbolColor:dark?'#eef3fa':'#19212c',height:40}
}
async function start() {
  boot('electron ready')
  const data = path.join(home,'data')
  const key = secret()
  boot('key available')
  const root = path.resolve(__dirname,'..')
  const python = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'
  engine = new Engine(path.join(root,python),[path.join(root,'xx_backend/desktop_rpc.py'),data])
  ready = engine.call('initialize',{secret:key})
  ready.then(()=>boot('engine ready')).catch(() => {
    boot('engine failed')
    dialog.showErrorBox('Ariadne','学习服务初始化失败。请检查安装文件与数据目录。')
  })
  protocol.handle('lumina', route)
  session.defaultSession.setPermissionRequestHandler((_wc,_permission,answer)=>answer(false))
  session.defaultSession.setPermissionCheckHandler(()=>false)
  Menu.setApplicationMenu(null)
  win = new BrowserWindow({
    icon: path.join(__dirname,'lumina.ico'),
    width:1320,height:866,minWidth:920,minHeight:650,show:false,backgroundColor:'#f7fbf1',
    title:productName,titleBarStyle:'hidden',titleBarOverlay:overlay(false),
    webPreferences:{preload:path.join(__dirname,'preload.cjs'),nodeIntegration:false,
      contextIsolation:true,sandbox:true,webSecurity:true,backgroundThrottling:true}
  })
  boot('window created')
  win.webContents.on('did-fail-load',(_event,code,_reason,_url,mainFrame)=>{
    if(mainFrame)boot('page load failed '+code)
  })
  win.webContents.on('preload-error',()=>boot('preload failed'))
  win.webContents.on('render-process-gone',(_event,details)=>{
    boot('renderer stopped '+details.reason+' '+details.exitCode)
    if(!win.isDestroyed() && details.reason!=='clean-exit'){
      dialog.showErrorBox('Ariadne','界面进程意外退出。请查看程序目录中的 startup.log。')
      app.quit()
    }
  })
  win.webContents.setWindowOpenHandler(()=>({action:'deny'}))
  win.webContents.on('will-navigate',(event,url)=>{if (!trusted(url)) event.preventDefault()})
  win.webContents.on('will-attach-webview',event=>event.preventDefault())
  const valid = e => e.senderFrame === win.webContents.mainFrame && trusted(e.senderFrame.url)
  ipcMain.on('desktop-command',(e,command)=>{
    if(!valid(e))return
    const wc=win.webContents
    if(['undo','redo','cut','copy','paste','selectAll'].includes(command))wc[command]()
    if(command==='close')win.close()
    if(command==='fullscreen')win.setFullScreen(!win.isFullScreen())
    if(command==='about')dialog.showMessageBox(win,{title:'关于 '+productName,message:productName,detail:'本地学习工作区 · '+app.getVersion(),buttons:['好']})
  })
  ipcMain.on('appearance',(e,dark)=>{if (valid(e) && process.platform !== 'darwin') win.setTitleBarOverlay(overlay(dark))})
  ipcMain.handle('inspect-folder',async e=>{
    if (!valid(e)) throw new Error('Invalid frame')
    const selection = await dialog.showOpenDialog(win,{title:'选择学习资料目录',properties:['openDirectory']})
    return selection.canceled ? null : inventory(selection.filePaths[0])
  })
  win.webContents.on('before-input-event',(event,input)=>{
    if (input.type !== 'keyDown' || !(input.control || input.meta) || input.alt || input.isAutoRepeat) return
    const key = input.key.toLowerCase()
    if (['n','k','b',','].includes(key)) {
      event.preventDefault()
      win.webContents.send('shortcut',key)
    }
  })
  win.once('ready-to-show',()=>{
    boot('first paint')
    win.show()
  })
  await win.loadURL('lumina://app/home')
  boot('page loaded')
  if(!win.isVisible()) win.show()
  setTimeout(async()=>{
    if(win.isDestroyed())return
    const mounted=await win.webContents.executeJavaScript("!!document.querySelector('.desk,.signin')").catch(()=>false)
    boot(mounted?'interface mounted':'interface not mounted')
    if(!mounted && !win.isDestroyed())dialog.showErrorBox('Ariadne','界面未能加载。请查看程序目录中的 startup.log。')
  },8000)
}
if (!app.requestSingleInstanceLock()) {boot('other instance detected');app.quit()}
else {
  app.on('second-instance',()=>{if(win){win.restore();win.show();win.focus()}})
  app.on('window-all-closed',()=>app.quit())
  app.on('before-quit',()=>engine?.close())
  app.whenReady().then(start).catch(err=>{
    boot('startup failed '+(err.code || err.name))
    dialog.showErrorBox('Ariadne 启动失败',err.message)
    engine?.close()
    app.exit(1)
  })
}
