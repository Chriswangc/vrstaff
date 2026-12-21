/**
 * 构建 VRstaff 独立开源站点。
 *
 * 站点只读取静态文件，不依赖产品后端。仓库、镜像和公开地址由环境变量注入；
 * 字体从已安装的前端依赖复制到产物中，公开页面运行时不依赖 CDN。
 */

import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = dirname(fileURLToPath(import.meta.url))
const repoRoot = join(root, '..')
const dist = join(root, 'dist')

const config = {
  gitee: process.env.SITE_GITEE_URL || 'https://gitee.com/chris-wanganta/vrstaff',
  github: process.env.SITE_GITHUB_URL || '',
  docs: process.env.SITE_DOCS_URL || 'https://gitee.com/chris-wanganta/vrstaff/tree/master/docs',
  publicUrl: process.env.SITE_PUBLIC_URL || 'http://localhost:4173',
}

function escapeHtml(value) {
  return String(value)
    .replaceAll('&', '&amp;')
    .replaceAll('"', '&quot;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
}

function render(source, language) {
  const english = language === 'en'
  const githubRun = config.github
    ? '<a class="button button-quiet" href="' + escapeHtml(config.github) + '" target="_blank" rel="noreferrer">' + (english ? 'GitHub mirror' : 'GitHub 镜像') + '</a>'
    : ''
  const githubFooter = config.github
    ? '<a href="' + escapeHtml(config.github) + '" target="_blank" rel="noreferrer">GitHub</a>'
    : ''
  return source
    .replaceAll('{{GITEE_URL}}', escapeHtml(config.gitee))
    .replaceAll('{{GITHUB_RUN_LINK}}', githubRun)
    .replaceAll('{{GITHUB_FOOTER_LINK}}', githubFooter)
    .replaceAll('{{DOCS_URL}}', escapeHtml(config.docs))
    .replaceAll('{{PUBLIC_URL}}', escapeHtml(config.publicUrl.replace(/\/$/, '')))
}

function copyIfPresent(source, target) {
  if (existsSync(source)) cpSync(source, target, { recursive: true })
}

rmSync(dist, { recursive: true, force: true })
mkdirSync(join(dist, 'en'), { recursive: true })
mkdirSync(join(dist, 'assets', 'fonts'), { recursive: true })

for (const [source, target] of [
  ['zh.html', 'index.html'],
  ['en.html', 'en/index.html'],
]) {
  const html = render(readFileSync(join(root, 'templates', source), 'utf8'), source === 'en.html' ? 'en' : 'zh')
  writeFileSync(join(dist, target), html)
}

cpSync(join(root, 'assets', 'site.css'), join(dist, 'assets', 'site.css'))
cpSync(join(root, 'assets', 'site.js'), join(dist, 'assets', 'site.js'))
copyIfPresent(join(root, 'assets', 'screens'), join(dist, 'assets', 'screens'))
copyIfPresent(join(root, 'assets', 'brand-mark.svg'), join(dist, 'assets', 'brand-mark.svg'))

const noto = join(repoRoot, 'frontend', 'node_modules', '@fontsource-variable', 'noto-sans-sc')
const mono = join(repoRoot, 'frontend', 'node_modules', '@fontsource', 'dm-mono')
if (!existsSync(noto) || !existsSync(mono)) {
  throw new Error('缺少字体依赖，请先在 frontend 目录运行 npm install')
}
cpSync(join(noto, 'wght.css'), join(dist, 'assets', 'fonts', 'noto-sans-sc.css'))
cpSync(join(noto, 'files'), join(dist, 'assets', 'fonts', 'files'), { recursive: true })
for (const weight of ['400', '500']) {
  const name = 'dm-mono-latin-' + weight + '-normal.woff2'
  cpSync(join(mono, 'files', name), join(dist, 'assets', 'fonts', name))
}

console.log('[site] built ' + config.gitee + (config.github ? ' + ' + config.github : ''))
