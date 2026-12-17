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
  received_at: string | null
  status: EmailStatus
  intent: IntentType | null
  intent_confidence: number
  created_at: string
  draft_id?: string | null
  draft_content?: string | null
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

export interface EmailConfig {
  imap_host: string
  imap_port: number
  imap_user: string
  smtp_host: string
  smtp_port: number
  smtp_user: string
}

export interface AIConfig {
  deepseek_model: string
  deepseek_api_base: string
  deepseek_temperature: number
  api_key_set: boolean
}

export interface ResultBody<T> {
  code: number
  message: string
  data: T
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

export function formatTime(value?: string | null) {
  if (!value) return '—'
  const parsed = dayjs(value)
  return parsed.isValid() ? parsed.format('YYYY-MM-DD HH:mm') : '—'
}

export function errorText(error: unknown, fallback = '操作失败') {
  return error instanceof Error && error.message ? error.message : fallback
}
