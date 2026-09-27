import { Alert, Tag } from "antd";
import type { ConversationStatus as ConversationStatusValue } from "../../types/api";

const statusLabels: Record<ConversationStatusValue, string> = {
  AGENT_ACTIVE: "智能客服",
  HANDOFF_PENDING: "等待人工客服接入",
  HUMAN_ACTIVE: "人工客服已接入",
  CLOSED: "本次服务已结束",
};

const statusColors: Record<ConversationStatusValue, string> = {
  AGENT_ACTIVE: "blue",
  HANDOFF_PENDING: "orange",
  HUMAN_ACTIVE: "green",
  CLOSED: "default",
};

export function ConversationStatus({ status }: { status: ConversationStatusValue }) {
  return <Tag color={statusColors[status]}>{statusLabels[status]}</Tag>;
}

export function ConversationStatusNotice({
  status,
}: {
  status: ConversationStatusValue;
}) {
  if (status === "HANDOFF_PENDING") {
    return (
      <Alert
        showIcon
        type="info"
        message="正在等待人工客服接入"
        description="等待期间你可以继续留言；客服接入后会在这里回复。"
      />
    );
  }
  if (status === "HUMAN_ACTIVE") {
    return (
      <Alert
        showIcon
        type="info"
        message="人工客服已接入"
        description="你可以继续留言，人工客服的回复会显示在消息历史中。"
      />
    );
  }
  if (status === "CLOSED") {
    return <Alert showIcon type="warning" message="本次服务已结束" />;
  }
  return null;
}
