# VRstaff 开源站点

这个目录构建不依赖产品后端的静态站点，包含中文主页与精简英文导览。

~~~bash
node build.mjs
python3 -m http.server 4173 -d dist
~~~

默认链接指向现有 Gitee 仓库和文档。发布镜像时注入：

- SITE_GITEE_URL：主要仓库地址；
- SITE_GITHUB_URL：GitHub 镜像地址，留空时页面隐藏镜像链接；
- SITE_DOCS_URL：文档入口；
- SITE_PUBLIC_URL：公开站点地址，用于社交分享图。

页面截图来自运行中的种子应用，使用 frontend/scripts/capture-open-source-screens.mjs 重新生成。公开页不加载后端接口，也不展示虚构客户、使用量或在线模型效果。
