import { Alert, Button, Card, Descriptions, Space, Tag, Typography } from "antd";
import type { ConfirmationRead } from "../../types/api";

const statusLabels: Record<ConfirmationRead["status"], string> = {
  PENDING: "等待你的确认",
  EXECUTED: "已确认",
  CANCELLED: "已取消",
  FAILED: "执行失败",
};

const statusColors: Record<ConfirmationRead["status"], string> = {
  PENDING: "orange",
  EXECUTED: "green",
  CANCELLED: "default",
  FAILED: "red",
};

const toolLabels: Record<string, string> = {
  create_self_service_case: "创建普通售后申请",
  submit_warranty_service: "提交质保服务并转人工",
};

const argumentLabels: Record<string, string> = {
  order_item_id: "订单商品项 ID",
  after_sales_type: "售后类型",
  reason: "申请原因",
  handoff_summary: "转人工说明",
};

const afterSalesTypeLabels: Record<string, string> = {
  REFUND: "退款",
  EXCHANGE: "换货",
  RETURN_REFUND: "退货退款",
  WARRANTY_SERVICE: "质保服务",
};

function formatArgument(key: string, value: unknown): string {
  if (key === "after_sales_type" && typeof value === "string") {
    return afterSalesTypeLabels[value] ?? value;
  }
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value);
}

export function ConfirmationCard({
  confirmation,
  busyAction = null,
  actionsDisabled = false,
  actionError,
  onConfirm,
  onCancel,
}: {
  confirmation: ConfirmationRead;
  busyAction?: "confirm" | "cancel" | null;
  actionsDisabled?: boolean;
  actionError?: string | null;
  onConfirm?: () => void;
  onCancel?: () => void;
}) {
  const isPending = confirmation.status === "PENDING";

  return (
    <Card
      className="confirmation-card"
      title={isPending ? "待确认操作" : "操作结果"}
      extra={<Tag color={statusColors[confirmation.status]}>{statusLabels[confirmation.status]}</Tag>}
    >
      <Typography.Paragraph className="confirmation-summary">
        {confirmation.summary}
      </Typography.Paragraph>
      <Descriptions size="small" column={1} bordered>
        <Descriptions.Item label="操作">
          {toolLabels[confirmation.tool_name] ?? confirmation.tool_name}
        </Descriptions.Item>
        {Object.entries(confirmation.arguments).map(([key, value]) => (
          <Descriptions.Item key={key} label={argumentLabels[key] ?? key}>
            {formatArgument(key, value)}
          </Descriptions.Item>
        ))}
      </Descriptions>
      {confirmation.status === "FAILED" ? (
        <Alert
          className="confirmation-result-alert"
          showIcon
          type="error"
          message="操作执行失败"
          description="没有自动重试。若仍需办理，请通过智能客服重新发起，并再次确认新的操作。"
        />
      ) : null}
      {actionError ? (
        <Alert
          className="confirmation-result-alert"
          showIcon
          type="error"
          message="操作未能完成"
          description={actionError}
        />
      ) : null}
      {isPending ? (
        <>
          <Typography.Text type="secondary" className="confirmation-explicit-note">
            只有点击下方按钮才会授权；聊天文字不会直接执行这项操作。
          </Typography.Text>
          <Space className="confirmation-actions">
            <Button
              type="primary"
              loading={busyAction === "confirm"}
              disabled={busyAction !== null || actionsDisabled}
              onClick={onConfirm}
            >
              确认操作
            </Button>
            <Button
              loading={busyAction === "cancel"}
              disabled={busyAction !== null || actionsDisabled}
              onClick={onCancel}
            >
              取消操作
            </Button>
          </Space>
        </>
      ) : null}
    </Card>
  );
}
