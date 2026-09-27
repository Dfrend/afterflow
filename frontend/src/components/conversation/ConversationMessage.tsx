import { Tag, Typography } from "antd";
import type { MessageRead, MessageSenderType } from "../../types/api";

const senderLabels: Record<MessageSenderType, string> = {
  USER: "我",
  AGENT: "智能客服",
  HUMAN: "人工客服",
  SYSTEM: "系统通知",
};

const senderColors: Record<MessageSenderType, string> = {
  USER: "blue",
  AGENT: "geekblue",
  HUMAN: "green",
  SYSTEM: "gold",
};

export function ConversationMessage({
  message,
  userLabel = "我",
}: {
  message: MessageRead;
  userLabel?: string;
}) {
  return (
    <article className={`conversation-message conversation-message-${message.sender_type.toLowerCase()}${userLabel === "用户" && message.sender_type === "USER" ? " conversation-message-support-user" : ""}`}>
      <div className="conversation-message-heading">
        <Tag color={senderColors[message.sender_type]}>
          {message.sender_type === "USER" ? userLabel : senderLabels[message.sender_type]}
        </Tag>
        <Typography.Text type="secondary">
          {new Date(message.created_at).toLocaleString("zh-CN")}
        </Typography.Text>
      </div>
      <Typography.Paragraph className="conversation-message-content">
        {message.content}
      </Typography.Paragraph>
    </article>
  );
}
