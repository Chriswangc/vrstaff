# 开源发布检查

## 产品

- [ ] 六域导航在当前账号权限下正确显示；旧 URL 仍能打开原页面。
- [ ] 统一概览分别呈现正常、空数据、部分数据源失败与无权限。
- [ ] 登录、概览、设备、客户经营、审批与智能体流程在桌面和手机可操作。
- [ ] 键盘焦点可见，状态不只依赖颜色，减少动态效果设置生效。
- [ ] 前端类型检查、测试与构建通过。
- [ ] 包黄金集离线档、独立评审套件离线档与动作守门套件通过；`docs/baseline/review-candidates.yaml` 只作为候选，未经人工确认不写入黄金集。
- [ ] 工作树无临时文件或已退役残留（`.tmp_*`、`.playwright-mcp/`、`vrstaff_case_probe_*.json` 不入库）。

## 公开材料

- [ ] README 的产品说明与当前实现一致，能力使用已验证、需要额外配置、尚未验证三种口径。
- [ ] Gitee 入口可达；配置 GitHub 镜像地址后再显示镜像链接。
- [ ] 贡献、安全、支持、行为准则和许可证入口可达。
- [ ] 截图只包含合成演示数据，不出现真实凭据、内部域名或个人数据。

## 网站与截图

使用真实种子应用重新截图：

~~~bash
cd frontend
VRSTAFF_CAPTURE_USER=... \
VRSTAFF_CAPTURE_PASSWORD=... \
VRSTAFF_CAPTURE_URL=http://127.0.0.1:3100 \
node scripts/capture-open-source-screens.mjs
~~~

构建并检查静态站点：

~~~bash
SITE_GITHUB_URL=https://github.com/<owner>/vrstaff \
SITE_PUBLIC_URL=https://<public-host> \
node site/build.mjs
~~~

在 1440、1024、768、390 与 320 宽度检查溢出、导航、按钮、命令文本和语言入口；在真实浏览器中勾选执行证据的六个阶段。发布产物位于 site/dist。
