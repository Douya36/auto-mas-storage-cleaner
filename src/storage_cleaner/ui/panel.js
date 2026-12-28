globalThis.__AUTO_MAS_PLUGIN_MODULE__ = (function () {
  const { vue, antd = {}, icons = {} } = globalThis.__AUTO_MAS_HOST__
  const { defineComponent, h, ref, computed, onMounted } = vue
  const risks = { safe: "可直接清理", optional: "按需可选", protected: "核心受保护" }
  const states = { success: "成功任务", error: "失败 / 异常任务", orphan: "孤立残留文件", protected: "其他受保护文件" }
  const ages = [[0, "近 3 天内"], [3, "3~6 天"], [7, "7~14 天"], [15, "15~30 天"], [31, "30 天前"]]
  const order = ["native_log", "project_log", "worker_log", "failure_screenshot", "main_log",
    "orphan", "downloads", "maa_update", "maa_resource_update", "cache", "market", "past", "latest", "protected"]

  function size(bytes) {
    if (bytes < 1024) return bytes + " B"
    const unit = Math.min(4, Math.floor(Math.log(bytes) / Math.log(1024)))
    return (bytes / 1024 ** unit).toFixed(2) + " " + ["B", "KiB", "MiB", "GiB", "TiB"][unit]
  }
  function percent(n, total) {
    const value = total ? 100 * n / total : 0
    return value > 0 && value < 0.1 ? "<0.1%" : value.toFixed(1) + "%"
  }
  const sum = (rows, field = "size") => rows.reduce((n, item) => n + item[field], 0)
  const summary = rows => size(sum(rows)) + " · " + sum(rows, "count").toLocaleString() + " 个文件"
  const div = (cls, children) => h("div", { class: cls }, children)

  return defineComponent({
    name: "StorageCleanerPanel",
    props: { panel: { type: Object, required: true } },
    setup(props) {
      const report = ref(null)
      const result = ref(null)
      const busy = ref("")
      const error = ref("")
      const picked = ref(new Set())
      const tab = ref("history")
      const groups = computed(() => report.value?.groups || [])
      const selected = computed(() => groups.value.filter(g => picked.value.has(g.id)))
      const local = () => typeof props.panel.requestLocal === "function"
      const translate = (key, fallback) => {
        const value = props.panel.t?.(key)
        return value && value !== key ? value : fallback
      }
      const notice = () => translate("panel.recycleNotice", "清理将移入系统回收站，可随时还原；如需立即释放磁盘空间请清空回收站")
      onMounted(() => {
        if (!local()) error.value = "请在本机 AUTO-MAS 客户端的工具页面打开本面板。"
      })

      async function request(path, body = {}) {
        const reply = await props.panel.requestLocal("POST", path, body)
        if (reply?.ok === false) {
          throw new Error(reply.data?.detail || reply.data?.message || "请求失败，请重新扫描。")
        }
        return reply?.ok === true ? reply.data : reply
      }

      async function refresh() {
        busy.value = "正在扫描"
        const data = await request("/scan")
        data.groups.sort((a, b) => order.indexOf(a.role) - order.indexOf(b.role))
        report.value = data
        picked.value.clear()
        if (!data.groups.some(g => g.root === tab.value)) tab.value = data.groups[0]?.root || "history"
      }

      async function run(clean = false) {
        if (busy.value) return
        error.value = ""
        result.value = null
        try {
          if (clean) {
            busy.value = "正在核对"
            const plan = await request("/preview", { groups: [...picked.value] })
            if (!plan.count) {
              await refresh()
              error.value = "所选文件已变化或受保护，已更新扫描结果。"
              return
            }
            const message = [
              "本次将移入回收站 " + plan.count.toLocaleString() + " 个文件，共 " + size(plan.size) + "。",
              ...plan.impacts.map(impact => "• " + impact),
              ...plan.warnings, notice(),
            ].join("\n")
            const { confirmed } = await props.panel.confirm({
              title: "确认移入系统回收站？", message, confirmText: "移入回收站", cancelText: "取消", danger: true,
            })
            if (!confirmed) return
            busy.value = "正在移入回收站"
            result.value = await request("/clean", { files: plan.files })
            picked.value.clear()
            report.value = null
          }
          await refresh()
        } catch (e) {
          error.value = e.message === "local_tool_unavailable"
            ? "请保持本机客户端工具面板可见并重试。" : e.message || "操作失败，请重新扫描。"
        } finally {
          busy.value = ""
        }
      }

      function button(label, click, primary = false, disabled = false, icon) {
        const attrs = { onClick: click, disabled: disabled || !!busy.value }
        if (antd.Button) return h(antd.Button, { ...attrs, type: primary ? "primary" : "default" }, {
          default: () => label, ...(icon ? { icon: () => h(icon) } : {}),
        })
        return h("button", { ...attrs, type: "button", class: ["sc-button", primary && "sc-primary"] }, label)
      }

      function checkbox(rows, label) {
        const ids = rows.filter(g => g.selectable).map(g => g.id)
        const count = ids.filter(id => picked.value.has(id)).length
        const attrs = {
          checked: !!ids.length && count === ids.length,
          indeterminate: count > 0 && count < ids.length,
          disabled: !ids.length || !!busy.value,
          "aria-label": label,
          onChange: e => ids.forEach(id => e.target.checked ? picked.value.add(id) : picked.value.delete(id)),
        }
        return antd.Checkbox ? h(antd.Checkbox, attrs) : h("input", { type: "checkbox", ...attrs })
      }

      function distribution(field, labels) {
        const total = report.value.size
        const items = Object.entries(labels).map(([key, label]) => ({
          key, label, bytes: sum(groups.value.filter(g => g[field] === key)),
        }))
        return div("sc-chart", [
          h("strong", field === "root" ? "目录占比" : "风险占比"),
          div("sc-bar", items.map(i => h("span", { class: "sc-" + i.key, style: { flexGrow: i.bytes } }))),
          ...items.map(i => div("sc-line", [
            h("i", { class: "sc-dot sc-" + i.key }), i.label,
            h("span", { class: "sc-amount" }, size(i.bytes) + " · " + percent(i.bytes, total)),
          ])),
        ])
      }

      function row(g) {
        return h("div", { class: "sc-item", key: g.id }, [
          g.selectable ? checkbox([g], g.label) : h("span", { class: "sc-lock", title: "禁止清理" },
            icons.LockOutlined ? [h(icons.LockOutlined)] : "🔒"),
          div("sc-detail", [
            div("sc-line", [
              h("strong", g.label),
              h("span", { class: "sc-tag sc-" + g.risk }, g.selectable ? risks[g.risk] : "禁止清理"),
              h("span", { class: "sc-amount" }, size(g.size) + " · " + percent(g.size, report.value.size)),
            ]),
            div("sc-muted", [g.count.toLocaleString() + " 个文件 · " + g.impact]),
          ]),
        ])
      }

      function history(rows) {
        return Object.entries(states).map(([status, label]) => {
          const subset = rows.filter(g => g.status === status)
          const byAge = status === "success" || status === "error"
          if (!byAge && !subset.length) return null
          const heading = div("sc-line sc-heading", [
            h("strong", label), h("span", { class: "sc-amount" }, subset.length ? summary(subset) : "暂无记录"),
          ])
          if (!byAge) return div("sc-section", [heading, ...subset.map(row)])
          return h("section", { class: "sc-section", key: status }, [
            heading,
            ...ages.map(([start, title]) => {
              const bucket = subset.filter(g => g.age === start)
              if (!bucket.length) return null
              return h("div", { class: "sc-age", key: start }, [
                checkbox(bucket, label + " " + title + " 全选可清理项"),
                h("details", { class: "sc-detail", open: start === 0 }, [
                  h("summary", { class: "sc-summary" }, [
                    title, h("span", { class: "sc-amount" }, summary(bucket)),
                  ]),
                  ...bucket.map(row),
                ]),
              ])
            }),
          ])
        })
      }

      function content(data) {
        const rows = groups.value.filter(g => g.root === tab.value)
        return [
          div("sc-overview", [
            div("sc-total", [
              "总占用", h("strong", size(data.size)), data.count.toLocaleString() + " 个文件",
            ]),
            distribution("root", { history: "history/", data: "data/" }),
            distribution("risk", risks),
          ]),
          ...data.warnings.map(w => div("sc-warning", w)),
          div("sc-tabs", [
            button("运行日志", () => { tab.value = "history" }, tab.value === "history"),
            button("备份文件及配置文件", () => { tab.value = "data" }, tab.value === "data"),
          ]),
          div("sc-muted", tab.value === "history"
            ? "勾选日期可选中该档全部可清理项，展开即可按角色选择。各项占比按总占用计算。"
            : "各项占比按总占用计算。每个配置槽位的最新备份始终保留。"),
          tab.value === "history" ? history(rows)
            : rows.length ? div("sc-section", rows.map(row)) : div("sc-empty", "此目录暂无文件。"),
          div("sc-footer", [
            h("strong", { "aria-live": "polite" }, "预计移入回收站 " + summary(selected.value)),
            div("sc-line", [
              button("清空选择", () => picked.value.clear(), false, !selected.value.length),
              button(busy.value || "移入回收站", () => run(true), true, !selected.value.length, icons.DeleteOutlined),
            ]),
          ]),
        ]
      }

      function feedback(r) {
        return h("section", { class: "sc-feedback", role: "status" }, [
          h("strong", "已移入系统回收站 " + r.count.toLocaleString() + " 个文件，" + size(r.size) + " · 跳过 " + r.skipped.length + " 个"),
          div("sc-muted", notice()),
          ...r.warnings.map(w => div("sc-warning", w)),
          r.skipped.length ? h("details", [
            h("summary", { class: "sc-summary" }, "查看跳过原因"),
            ...r.skipped.map(s => div("sc-muted", s.path + " · " + s.reason)),
          ]) : null,
        ])
      }

      return () => div("sc-panel", [
        div("sc-heading sc-line", [
          h("strong", { class: "sc-title" }, translate("panel.title", "空间分析与清理")),
          button(report.value ? "重新扫描" : "开始扫描", () => run(), !report.value, !local(), icons.ReloadOutlined),
        ]),
        div("sc-notice", notice()),
        error.value ? h("div", { class: "sc-warning", role: "alert" }, error.value) : null,
        result.value ? feedback(result.value) : null,
        ...(report.value ? content(report.value) : [
          div("sc-empty", busy.value || "点击「开始扫描」查看 history/ 和 data/ 的空间占用。"),
        ]),
      ])
    },
  })
})()
