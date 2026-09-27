import { useMemo } from "react";
import { Button, Card, Empty, Space, Table, Tag, Typography } from "antd";
import type { TableProps } from "antd";
import { Link } from "react-router-dom";
import { useIdentity } from "../../app/identity-context";
import { QueryState } from "../../components/QueryState";
import { useSupportHandoffs } from "../../hooks/queries";
import type { HandoffReason, HandoffStatus, SupportHandoffSummary } from "../../types/api";

const reasonLabels: Record<HandoffReason, string> = {
  USER_REQUEST: "用户请求人工",
  MANUAL_REVIEW: "需人工核实",
  AGENT_CANNOT_RESOLVE: "智能客服无法解决",
  KNOWLEDGE_INSUFFICIENT: "知识不足",
  TOOL_FAILURE: "工具执行失败",
  SYSTEM_ERROR: "系统异常",
};

const statusLabels: Record<HandoffStatus, string> = {
  PENDING: "等待接单",
  PROCESSING: "当前处理中",
  CLOSED: "已关闭",
};

function formatDate(value: string) {
  return new Date(value).toLocaleString("zh-CN");
}

export function HandoffsPage() {
  const { supportAgentId } = useIdentity();
  const handoffsQuery = useSupportHandoffs(supportAgentId, supportAgentId !== null);
  const visibleHandoffs = useMemo(
    () => (handoffsQuery.data ?? []).filter((handoff) =>
      handoff.status === "PENDING" ||
      (handoff.status === "PROCESSING" && handoff.support_agent_id === supportAgentId),
    ),
    [handoffsQuery.data, supportAgentId],
  );

  const columns: TableProps<SupportHandoffSummary>["columns"] = [
    {
      title: "Ticket",
      dataIndex: "ticket_id",
      render: (ticketId: number) => <Typography.Text strong>#{ticketId}</Typography.Text>,
    },
    {
      title: "状态",
      dataIndex: "status",
      render: (status: HandoffStatus) => (
        <Tag color={status === "PENDING" ? "orange" : "blue"}>{statusLabels[status]}</Tag>
      ),
    },
    {
      title: "原因",
      dataIndex: "reason",
      render: (reason: HandoffReason) => reasonLabels[reason],
    },
    {
      title: "摘要",
      dataIndex: "summary",
      render: (summary: string) => <Typography.Paragraph ellipsis={{ rows: 2 }} className="handoff-summary">{summary}</Typography.Paragraph>,
    },
    {
      title: "关联商品 / 售后",
      key: "related",
      render: (_, handoff) => (
        <Space direction="vertical" size={0}>
          <Typography.Text>{handoff.related_order_item_id === null ? "无关联商品" : `商品项 #${handoff.related_order_item_id}`}</Typography.Text>
          <Typography.Text type="secondary">{handoff.related_after_sales_case_id === null ? "无关联售后" : `Case #${handoff.related_after_sales_case_id}`}</Typography.Text>
        </Space>
      ),
    },
    {
      title: "创建时间",
      dataIndex: "created_at",
      render: formatDate,
    },
    {
      title: "操作",
      key: "action",
      render: (_, handoff) => <Link to={`/support/handoffs/${handoff.ticket_id}`}>查看详情</Link>,
    },
  ];

  return (
    <Card
      className="page-card"
      title="Handoff 工作台"
      extra={<Button onClick={() => void handoffsQuery.refetch()} loading={handoffsQuery.isFetching}>刷新队列</Button>}
    >
      <QueryState
        loading={handoffsQuery.isPending && handoffsQuery.data === undefined}
        error={handoffsQuery.data === undefined ? handoffsQuery.error : null}
        onRetry={() => void handoffsQuery.refetch()}
      >
        {visibleHandoffs.length === 0 ? (
          <Empty description="当前没有待接单或由你处理的工单" />
        ) : (
          <Table<SupportHandoffSummary>
            rowKey="ticket_id"
            columns={columns}
            dataSource={visibleHandoffs}
            pagination={{ pageSize: 10, showSizeChanger: false }}
            scroll={{ x: 1000 }}
          />
        )}
      </QueryState>
    </Card>
  );
}
