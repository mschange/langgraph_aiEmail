import axios, { type AxiosError, type AxiosRequestConfig } from 'axios'
import dayjs from 'dayjs'

export type EmailStatus =
  | 'pending'
  | 'processing'
  | 'draft_ready'
  | 'reviewed'
  | 'sent'
  | 'rejected'
  | 'ignored'

export type IntentType = 'doc_search' | 'bug_track' | 'general' | 'unknown'

export interface EmailDTO {
  id: string
  uid: string
  subject: string
  sender: string
  reply_to: string
  recipients: string[] | string
  body_text: string
  body_html?: string
  received_at: string | null
  status: EmailStatus
  intent: IntentType | null
  intent_confidence: number
  created_at: string
  updated_at?: string
  draft_id?: string | null
  draft_content?: string | null
}

export interface ContextSource {
  type?: string
  id?: string
  title?: string
  snippet?: string
}

export interface DraftDTO {
  id: string
  email_id: string
  content: string
  model_used: string
  tokens_used: number
  context_sources: ContextSource[] | null
  version: number
  created_at: string
}

export interface ReviewDTO {
  id: string
  draft_id: string
  reviewer: string
  action: 'approved' | 'rejected' | 'modified' | null
  modified_content: string | null
  comment: string
  reviewed_at: string | null
}

export interface EmailDetail {
  email: EmailDTO
  draft: DraftDTO | null
  review: ReviewDTO | null
}

export interface ReviewListItem {
  review: ReviewDTO
  draft: DraftDTO
  email: EmailDTO
}

export interface ReviewQueueItem {
  id: string
  draft_id: string
  reviewer: string
  action: 'approved' | 'rejected' | 'modified' | null
  comment: string
  reviewed_at: string | null
  draft_content: string | null
  email_subject: string | null
  email_sender: string | null
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface SyncResult {
  fetched: number
  created: number
  skipped: number
}

export interface PipelineResult {
  email_id: string
  status: string
  intent: string | null
  intent_confidence: number
  draft_id: string
  review_id: string
}

export interface EmailConfig {
  imap_host: string
  imap_port: number
  imap_user: string
  imap_folder: string
  imap_password_configured: boolean
  smtp_host: string
  smtp_port: number
  smtp_user: string
  smtp_from: string
  smtp_password_configured: boolean
}

export interface AIConfig {
  provider: string
  base_url: string
  model: string
  api_key_configured: boolean
}

export const EMAIL_STATUS: Record<EmailStatus, { text: string; color: string }> = {
  pending: { text: '待处理', color: 'default' },
  processing: { text: '处理中', color: 'processing' },
  draft_ready: { text: '待审核', color: 'gold' },
  reviewed: { text: '已审核', color: 'cyan' },
  sent: { text: '已发送', color: 'success' },
  rejected: { text: '已拒绝', color: 'error' },
  ignored: { text: '已忽略', color: 'default' },
}

export const INTENT_TYPE: Record<IntentType, { text: string; color: string }> = {
  doc_search: { text: '文档搜索', color: 'blue' },
  bug_track: { text: 'BUG 跟踪', color: 'volcano' },
  general: { text: '一般咨询', color: 'green' },
  unknown: { text: '未识别', color: 'default' },
}

type Notice = { error: (content: string) => void }

let notice: Notice | null = null

export function bindMessage(api: Notice) {
  notice = api
}

const http = axios.create({
  baseURL: '/api/v1',
  timeout: 30000,
})

http.interceptors.response.use(
  (response) => response,
  (error: AxiosError<{ message?: string }>) => {
    notice?.error(error.response?.data?.message || error.message || '网络错误')
    return Promise.reject(error)
  },
)

async function request<T>(config: AxiosRequestConfig): Promise<T> {
  const response = await http.request<{ code: number; message: string; data: T }>(config)
  if (response.data.code !== 200) {
    notice?.error(response.data.message || '请求失败')
    throw response.data
  }
  return response.data.data
}

export function formatTime(value?: string | null) {
  if (!value) return '—'
  const parsed = dayjs(value)
  return parsed.isValid() ? parsed.format('YYYY-MM-DD HH:mm') : '—'
}

export function listEmails(params: { status?: string; page: number; page_size: number }) {
  return request<EmailDTO[]>({ url: '/emails', method: 'GET', params })
}

export function getEmail(id: string) {
  return request<EmailDTO>({ url: `/emails/${id}`, method: 'GET' })
}

export function syncEmails(limit = 20) {
  return request<EmailDTO[]>({ url: '/emails/sync', method: 'POST', data: { limit } })
}

export function processEmail(id: string) {
  return request<PipelineResult>({
    url: `/process/emails/${id}`,
    method: 'POST',
    timeout: 120000,
  })
}

export function updateDraft(id: string, content: string) {
  return request<null>({ url: `/drafts/${id}`, method: 'PUT', data: { content } })
}

export function listPendingReviews() {
  return request<ReviewQueueItem[]>({ url: '/reviews/pending', method: 'GET' })
}

export function listRejectedReviews() {
  return request<ReviewQueueItem[]>({ url: '/reviews/rejected', method: 'GET' })
}

export function approveReview(id: string, body: { modified_content?: string | null; comment?: string }) {
  return request<null>({
    url: `/reviews/${id}/approve`,
    method: 'POST',
    data: body,
    timeout: 60000,
  })
}

export function rejectReview(id: string, body: { comment: string }) {
  return request<null>({ url: `/reviews/${id}/reject`, method: 'POST', data: body })
}

export function reopenReview(id: string, content: string) {
  return request<EmailDetail>({ url: `/reviews/${id}/reopen`, method: 'POST', data: { content } })
}

export function getEmailConfig() {
  return request<EmailConfig>({ url: '/config/email', method: 'GET' })
}

export function getAIConfig() {
  return request<AIConfig>({ url: '/config/ai', method: 'GET' })
}
