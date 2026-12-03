/* 用 miniprogram-ci 把构建产物上传为小程序"开发版本" (提审仍在公众平台手动点)。
 * CI (.github/workflows/miniapp.yml) 和本地共用这一份。
 *
 * 本地用法 (仓库根目录, 先 npm run build:mp-weixin):
 *   npm install --prefix /tmp/mpci miniprogram-ci@2.1.31
 *   NODE_PATH=/tmp/mpci/node_modules WX_PRIVATE_KEY_PATH=~/Downloads/private.<appid>.key \
 *     node .github/scripts/upload-miniapp.cjs
 *
 * 环境变量:
 *   WX_PRIVATE_KEY_PATH  必填, 上传密钥文件 (公众平台 -> 开发管理 -> 开发设置 -> 小程序代码上传)
 *   WX_APPID             默认取 miniapp/src/manifest.json
 *   MP_VERSION           默认取 manifest.json 的 versionName
 *   MP_DESC              版本备注, 默认取最近一条 commit
 *   MP_PROJECT_PATH      默认 miniapp/dist/build/mp-weixin
 */
const fs = require('fs')
const path = require('path')
const { execFileSync } = require('child_process')
const ci = require('miniprogram-ci')

const root = path.resolve(__dirname, '..', '..')
const manifest = JSON.parse(fs.readFileSync(path.join(root, 'miniapp/src/manifest.json'), 'utf8'))

const appid = process.env.WX_APPID || manifest.appid
const projectPath = path.resolve(root, process.env.MP_PROJECT_PATH || 'miniapp/dist/build/mp-weixin')
const keyPath = process.env.WX_PRIVATE_KEY_PATH
const version = process.env.MP_VERSION || manifest.versionName
const desc = process.env.MP_DESC || execFileSync('git', ['log', '-1', '--format=%h %s'], { cwd: root }).toString().trim()

function fail(msg) {
  console.error(`!! ${msg}`)
  process.exit(2)
}

if (!keyPath || !fs.existsSync(keyPath)) fail('缺少上传密钥: 请设置 WX_PRIVATE_KEY_PATH 指向 private.<appid>.key')
if (!fs.existsSync(path.join(projectPath, 'app.json'))) fail(`${projectPath} 里没有 app.json, 先在 miniapp/ 跑 npm run build:mp-weixin`)

const project = new ci.Project({
  appid,
  type: 'miniProgram',
  projectPath,
  privateKeyPath: keyPath,
  ignores: ['node_modules/**/*'],
})

ci.upload({
  project,
  version,
  desc,
  // 与 dist/build/mp-weixin/project.config.json 里开发者工具上传时的设置对齐 (es6 / postcss / minified)
  setting: { es6: true, minify: true, autoPrefixWXSS: true },
  onProgressUpdate: process.env.MP_VERBOSE ? console.log : () => {},
})
  .then((result) => {
    console.log(`uploaded dev version ${version} (${desc})`)
    console.log(JSON.stringify(result))
  })
  .catch((err) => {
    // miniprogram-ci 的错误信息常常是一段 JSON (errCode / errMsg), 原样打出来便于排查
    console.error('!! upload failed:', err && err.message ? err.message : err)
    process.exit(1)
  })
