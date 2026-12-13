-- 给已经存在、但缺少字段注释的表补 COMMENT。
-- 新库走 create_all 时，注释会随模型一起写入，不必再跑本脚本。
-- 用法：mysql -u email -p email_ai < scripts/add_column_comments.sql

ALTER TABLE emails COMMENT = '邮件主表，IMAP 同步下来的原始邮件';
ALTER TABLE emails
  MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '主键 UUID',
  MODIFY COLUMN uid VARCHAR(64) NOT NULL COMMENT '163 邮箱的 IMAP UID，同步时按此去重',
  MODIFY COLUMN subject VARCHAR(512) NULL COMMENT '邮件主题',
  MODIFY COLUMN sender VARCHAR(256) NULL COMMENT '发件人原文，可能是「显示名 <地址>」格式，投递前需 parseaddr',
  MODIFY COLUMN recipients TEXT NULL COMMENT '收件人列表，多个以英文逗号分隔存储',
  MODIFY COLUMN body_text TEXT NULL COMMENT '纯文本正文，意图识别与草稿生成的输入',
  MODIFY COLUMN body_html TEXT NULL COMMENT 'HTML 正文，仅留档展示用',
  MODIFY COLUMN received_at DATETIME NULL COMMENT '邮件接收时间，取自 IMAP Date 头',
  MODIFY COLUMN status VARCHAR(20) NULL COMMENT '状态机: pending/processing/draft_ready/reviewed/sent/rejected/ignored',
  MODIFY COLUMN intent VARCHAR(50) NULL COMMENT '识别意图: doc_search/bug_track/general/unknown，未处理时为 NULL',
  MODIFY COLUMN intent_confidence FLOAT NULL COMMENT '意图置信度，取值 0~1',
  MODIFY COLUMN created_at DATETIME NULL COMMENT '记录创建时间(UTC)',
  MODIFY COLUMN updated_at DATETIME NULL COMMENT '记录最后更新时间(UTC)';

ALTER TABLE drafts COMMENT = 'AI 生成的回复草稿';
ALTER TABLE drafts
  MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '主键 UUID',
  MODIFY COLUMN email_id VARCHAR(36) NOT NULL COMMENT '关联 emails.id，一封邮件可有多条草稿（重新处理产生）',
  MODIFY COLUMN content TEXT NULL COMMENT '回复草稿正文',
  MODIFY COLUMN model_used VARCHAR(50) NULL COMMENT '生成该草稿所用的模型名',
  MODIFY COLUMN tokens_used INTEGER NULL COMMENT '本次生成消耗的 token 数',
  MODIFY COLUMN context_sources JSON NULL COMMENT '引用的上下文来源（文档搜索/BUG 跟踪命中结果），JSON 结构',
  MODIFY COLUMN version INTEGER NULL COMMENT '草稿版本号，每次人工修改 +1',
  MODIFY COLUMN created_at DATETIME NULL COMMENT '创建时间(UTC)，同一邮件下按此倒序取最新草稿';

ALTER TABLE reviews COMMENT = '人工审核记录，与 drafts 一对一';
ALTER TABLE reviews
  MODIFY COLUMN id VARCHAR(36) NOT NULL COMMENT '主键 UUID',
  MODIFY COLUMN draft_id VARCHAR(36) NOT NULL COMMENT '关联 drafts.id，唯一约束保证一条草稿只有一条审核记录',
  MODIFY COLUMN reviewer VARCHAR(128) NULL COMMENT '审核人标识',
  MODIFY COLUMN action VARCHAR(20) NULL COMMENT '审核动作: approved/rejected/modified；NULL 表示待审核',
  MODIFY COLUMN modified_content TEXT NULL COMMENT '审核时人工修改后的正文，未改动则为 NULL',
  MODIFY COLUMN comment TEXT NULL COMMENT '审核意见 / 拒绝理由',
  MODIFY COLUMN reviewed_at DATETIME NULL COMMENT '审核完成时间(UTC)，重新打开待审核时会置回 NULL';
