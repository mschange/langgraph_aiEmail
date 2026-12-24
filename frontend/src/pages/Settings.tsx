// ============================================================================
// 系统配置页
//
// 展示后端当前生效的邮箱配置和 AI 配置，全部只读。
//
// 为什么是只读：后端的 settings 是 pydantic-settings 的模块级单例，
// 进程启动时从环境变量和 .env 读取一次就固定了。
// 就算加上写入接口把值存进数据库，运行中的单例也不会重新加载，
// 改了不生效反而更危险（用户以为改了、实际还在用旧授权码发信）。
// 所以这一页的定位是「让你确认当前跑的是哪套配置」，
// 真要改配置就改 backend/.env 然后重启后端。
//
// 敏感信息的处理原则：授权码和 API Key 一律不回传明文。
// 后端只返回一个布尔量 api_key_set 表示「配了没有」，
// 前端据此渲染绿色/红色标签——既能一眼看出配置是否完整，
// 又不会把密钥显示在浏览器里（也就不会进截图、进录屏、进浏览器插件）。
// ============================================================================

import { useEffect, useState } from 'react'
import { Card, Descriptions, Tag, message } from 'antd'
import { fetchEmailConfig, fetchAIConfig } from '../api'
import './Settings.less'

export default function Settings() {
  // 两份配置分开存，而不是合成一个对象：
  // 两个请求是并行的，谁先回来谁先渲染，
  // 合并成一个 state 就必须等两个都到齐才能显示，白白慢一半。
  const [emailCfg, setEmailCfg] = useState<any>(null)
  const [aiCfg, setAiCfg] = useState<any>(null)

  // -------------------------------------------------------------------------
  // 并行拉取两份配置。
  //
  // 这里用两个独立的 .then 而不是 Promise.all：
  // 两份数据互不依赖，各自 setState 即可，不需要凑在一起解构。
  //
  // 每个 .then 后面都挂了 .catch —— 这一点很重要：
  // 未处理的 Promise rejection 在浏览器里只会打一行控制台警告，
  // 页面上什么都不会发生，用户看到的是永远停在「加载中...」。
  // 加了 catch 之后至少会弹出错误提示，用户知道是接口挂了而不是页面卡了。
  //
  // 依赖数组为空：配置是进程级的静态值，进页面读一次就够，
  // 不需要跟着任何状态变化重新拉取。
  // -------------------------------------------------------------------------
  useEffect(() => {
    fetchEmailConfig()
      .then((res: any) => setEmailCfg(res.data))
      .catch((e: any) => message.error(e?.message || '读取邮箱配置失败'))
    fetchAIConfig()
      .then((res: any) => setAiCfg(res.data))
      .catch((e: any) => message.error(e?.message || '读取 AI 配置失败'))
  }, [])

  return (
    // 配置页内容不长，整块自己滚动即可，不参与页面级滚动
    <div className="settings-page">
      <h2 className="settings-page__title">系统配置</h2>

      <Card title="邮箱配置" className="settings-page__card">
        {/* 三元判断而不是 Card 的 loading 属性：
            loading 会渲染成骨架屏，而这里只有一张 Descriptions，
            骨架屏的高度跟实际内容差得远，切换时会明显跳动。
            直接显示「加载中...」占位，高度更接近最终状态。 */}
        {emailCfg ? (
          // column={2} 两列排布。服务器和用户配对显示，
          // 这样「imap.163.com:993」和它的登录账号在同一行，便于核对。
          <Descriptions column={2} bordered>
            <Descriptions.Item label="IMAP 服务器">
              {emailCfg.imap_host}:{emailCfg.imap_port}
            </Descriptions.Item>
            {/* 只显示账号不显示授权码。账号本身不算敏感（就是邮箱地址），
                而授权码等价于邮箱密码，泄露就能读全部邮件。 */}
            <Descriptions.Item label="IMAP 用户">{emailCfg.imap_user}</Descriptions.Item>
            <Descriptions.Item label="SMTP 服务器">
              {emailCfg.smtp_host}:{emailCfg.smtp_port}
            </Descriptions.Item>
            <Descriptions.Item label="SMTP 用户">{emailCfg.smtp_user}</Descriptions.Item>
          </Descriptions>
        ) : (
          <div className="settings-page__loading">加载中...</div>
        )}
      </Card>

      <Card title="AI 配置">
        {aiCfg ? (
          <Descriptions column={2} bordered>
            <Descriptions.Item label="模型">{aiCfg.deepseek_model}</Descriptions.Item>
            {/* temperature 直接显示数字。它影响生成草稿的随机性：
                越高越发散、越低越保守。邮件回复这种场景通常调低一些更稳。 */}
            <Descriptions.Item label="Temperature">{aiCfg.deepseek_temperature}</Descriptions.Item>
            <Descriptions.Item label="API Key">
              {/* 后端只给布尔量，不给密钥明文。
                  红色「未配置」是一个很有用的诊断信号：
                  DeepSeek 调用失败时先看这里，能立刻区分
                  「压根没配 key」和「配了但 key 失效/余额不足」。 */}
              <Tag color={aiCfg.api_key_set ? 'green' : 'red'}>
                {aiCfg.api_key_set ? '已配置' : '未配置'}
              </Tag>
            </Descriptions.Item>
          </Descriptions>
        ) : (
          <div className="settings-page__loading">加载中...</div>
        )}
      </Card>
    </div>
  )
}
