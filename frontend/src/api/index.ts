// ============================================================================
// 前端请求层
//
// 这个文件是所有 HTTP 调用的唯一出口，页面组件不直接碰 axios。
// 集中在这里的好处：
//   - baseURL、超时、错误处理只写一次
//   - 接口路径变更时只改一处，不用满仓库搜字符串
//   - 页面拿到的已经是「业务数据」，不需要每次 res.data.data 剥两层
// ============================================================================

import axios from 'axios'

// ---------------------------------------------------------------------------
// axios 实例
//
// 为什么用 axios.create 而不是直接 import axios 用：
// 全局 axios 是共享单例，任何第三方库如果也改了它的默认配置，
// 会互相污染。自己建一个实例，配置只作用于本项目。
//
// baseURL 写成相对路径 '/api/v1' 而不是 'http://localhost:8000/api/v1'：
//   开发环境由 vite.config.ts 的 proxy 把 /api 转发到后端 8000 端口，
//   生产环境由 nginx 做同样的转发。
//   这样同一份构建产物在任何域名下都能跑，不需要按环境注入 API 地址，
//   也顺带绕开了浏览器跨域限制（请求始终是同源的）。
//
// timeout 30 秒对普通增删改查足够宽裕。
// 唯一例外是跑 AI 流程的接口，单独放宽，见下面的 processEmail。
// ---------------------------------------------------------------------------
const api = axios.create({
  baseURL: '/api/v1',
  timeout: 30000,
})

// ---------------------------------------------------------------------------
// 响应拦截器 —— 统一响应体的另一半
//
// 后端所有接口都返回 HTTP 200，把真正的业务结果放在响应体里：
//   { code: 200, message: 'ok', data: ... }
//   { code: 40001, message: '邮件不存在', data: null }
// 也就是说「业务失败」在 HTTP 层面看起来是成功的。
//
// 如果不做这层拦截，页面里每个请求都得写两重判断：
// 先 catch 网络错误，再 if (res.data.code !== 200) 判断业务错误。
// 拦截器把业务失败也转成 reject，页面就只需要一种写法：
//
//   try { const res = await fetchXxx() } catch (e) { message.error(e.message) }
//
// 无论失败原因是「参数不合法」还是「网络断了」，代码路径完全一致。
//
// 第二个参数 (err) => Promise.reject(err) 看起来是多余的（不写也是 reject），
// 但显式写出来是为了保证：网络层错误（超时、502、CORS）和业务错误
// 都以 Error 实例的形式冒出去，页面统一用 e?.message 取值。
// 注意网络错误时 axios 给的 err 不是 Error 而是 AxiosError，
// 它的 message 是 'timeout of 30000ms exceeded' 这类英文原文，
// 对用户不够友好，所以各页面的 catch 里都写了 `|| '兜底中文文案'`。
// ---------------------------------------------------------------------------
api.interceptors.response.use(
  (res) => {
    // res.data 才是后端的 Result 信封；这里返回 res.data 而不是 res，
    // 于是页面里的 `const res = await fetchEmails()` 拿到的直接是
    // { code, message, data }，再取 res.data 就是业务数据。
    // 少剥一层，页面代码干净很多。
    if (res.data.code !== 200) {
      return Promise.reject(new Error(res.data.message))
    }
    return res.data
  },
  (err) => Promise.reject(err),
)

// 导出实例本身，供极少数需要绕开封装的场景使用（比如上传文件时改 header）。
// 目前所有页面都用下面的具名函数，不直接用它。
export default api

// ---------------------------------------------------------------------------
// 邮件
// ---------------------------------------------------------------------------

// 邮件列表。params 可选，透传给后端的查询参数：
// status（状态筛选）、page / page_size（分页，默认第 1 页 20 条）。
// 类型用 Record<string, unknown> 而不是 any：
// axios 的 params 会做 URL 序列化，unknown 能防止误传函数、Date 之类的怪值。
export const fetchEmails = (params?: Record<string, unknown>) =>
  api.get('/emails', { params })

// 单封邮件详情。后端会 join 出最新草稿，额外带 draft_id / draft_content。
export const fetchEmail = (id: string) => api.get(`/emails/${id}`)

// 触发一次 IMAP 同步，把 163 邮箱里的新邮件抓进数据库。
// limit 默认 50：一次拉太多会被 163 限流，而且解析 MIME 是 CPU 密集的同步操作。
// 注意这一步不跑 AI，同步完邮件状态是 pending，要另外点「处理」。
export const syncEmails = (limit = 50) => api.post('/emails/sync', { limit })

// 对单封邮件跑完整的 LangGraph 流程：意图识别 → 按意图取上下文 → 生成草稿
// → 落库 → 自动创建待审核记录。
//
// 超时单独放宽到 180 秒（3 分钟），而不是沿用实例的 30 秒：
// 这个流程内部要串行调两次 DeepSeek（意图识别一次、草稿生成一次），
// 每次几秒到几十秒，遇到模型排队会更久。
// 30 秒的默认值会在流程正常进行时就报超时，
// 而前端一超时用户就会以为失败了、去点第二次，
// 结果同一封邮件跑两遍、生成两份草稿。
//
// 第三个参数是 axios 的 per-request config，会覆盖实例上的 timeout。
// body 传 null：路径里已经带了 id，后端不从请求体取参数。
export const processEmail = (id: string) =>
  api.post(`/process/emails/${id}`, null, { timeout: 180000 })

// ---------------------------------------------------------------------------
// 草稿
// ---------------------------------------------------------------------------

// 草稿列表。目前前端没有独立页面用它，
// 保留这个函数是因为 /drafts 接口存在，调试时可以直接调。
export const fetchDrafts = (params?: Record<string, unknown>) =>
  api.get('/drafts', { params })

// 单条草稿详情
export const fetchDraft = (id: string) => api.get(`/drafts/${id}`)

// 保存人工修改后的草稿。后端会把 version +1，用于区分「AI 原文」和「改过的版本」。
// 只传 content 一个字段：model_used / tokens_used / context_sources 这些
// 是生成时由后端写入的，不该被前端覆盖。
export const updateDraft = (id: string, content: string) =>
  api.put(`/drafts/${id}`, { content })

// ---------------------------------------------------------------------------
// 审核
// ---------------------------------------------------------------------------

// 待审核列表（action 为空的记录）
export const fetchPendingReviews = () => api.get('/reviews/pending')

// 已拒绝列表。单独一个接口而不是给 /reviews 加 query 参数，
// 是因为审核台两个页签的字段需求一致、语义清晰，分开写路由更直观。
export const fetchRejectedReviews = () => api.get('/reviews/rejected')

// 审核通过 —— 后端会紧接着用 SMTP 真实发信，这是不可撤销的操作。
// modified_content 只在用户改过草稿时才传；
// 传 undefined 让 JSON 序列化时直接省略这个字段，
// 后端据此区分「原样通过」和「修改后通过」，不会把原样回传误判成一次人工修改。
export const approveReview = (id: string, data: { modified_content?: string; comment?: string }) =>
  api.post(`/reviews/${id}/approve`, data)

// 审核拒绝。comment 是拒绝理由，会写进 reviews.comment，
// 同时后端会把关联邮件的状态回退成 rejected，让它能被重新处理。
export const rejectReview = (id: string, comment: string) =>
  api.post(`/reviews/${id}/reject`, { comment })

// 把已拒绝的审核退回待审核队列；传 content 则同时用人工改写的正文覆盖草稿。
// 这个接口不发信，只是让这条记录重新出现在「待审核」页签里。
export const reopenReview = (id: string, data: { content?: string; comment?: string }) =>
  api.post(`/reviews/${id}/reopen`, data)

// ---------------------------------------------------------------------------
// 配置（只读）
//
// 后端只返回展示用的字段，授权码和 API Key 都不回传明文：
// 邮箱配置给服务器地址和账号，AI 配置给模型名、temperature 和
// 一个布尔量 api_key_set。这样即使页面被截图或录屏，也不会泄露密钥。
// ---------------------------------------------------------------------------

export const fetchEmailConfig = () => api.get('/config/email')
export const fetchAIConfig = () => api.get('/config/ai')
