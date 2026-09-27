import { useEffect, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Col, Descriptions, Empty, Input, message, Row, Space, Tag, Typography } from "antd";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { readKnownOwnedHandoffs, rememberOwnedHandoff } from "../../api/support-storage";
import { useIdentity } from "../../app/identity-context";
import { ConversationMessage } from "../../components/conversation/ConversationMessage";
import { QueryState } from "../../components/QueryState";
import { HandoffOperations } from "./HandoffOperations";
import {
  useAcceptSupportHandoff,
  useSendSupportHumanMessage,
  useSupportHandoff,
  useSupportHandoffMessages,
  useSupportHandoffs,
  supportHandoffQueryKeys,
} from "../../hooks/queries";
import type {
  AfterSalesStatus,
  AfterSalesType,
  ConversationStatus,
  HandoffReason,
  HandoffDetailRead,
  HandoffStatus,
  OrderStatus,
  SupportHandoffSummary,
} from "../../types/api";

const handoffStatusLabels: Record<HandoffStatus, string> = {
  PENDING: "等待接单",
  PROCESSING: "当前处理中",
  CLOSED: "已关闭",
};

const handoffReasonLabels: Record<HandoffReason, string> = {
  USER_REQUEST: "用户请求人工",
  MANUAL_REVIEW: "需人工核实",
  AGENT_CANNOT_RESOLVE: "智能客服无法解决",
  KNOWLEDGE_INSUFFICIENT: "知识不足",
  TOOL_FAILURE: "工具执行失败",
  SYSTEM_ERROR: "系统异常",
};

const conversationStatusLabels: Record<ConversationStatus, string> = {
  AGENT_ACTIVE: "智能客服处理中",
  HANDOFF_PENDING: "等待人工客服接入",
  HUMAN_ACTIVE: "人工客服处理中",
  CLOSED: "会话已结束",
};

const orderStatusLabels: Record<OrderStatus, string> = {
  PENDING_PAYMENT: "待付款",
  PAID: "已付款",
  SHIPPED: "已发货",
  DELIVERED: "已签收",
  COMPLETED: "已完成",
  CANCELLED: "已取消",
};

const afterSalesTypeLabels: Record<AfterSalesType, string> = {
  REFUND: "退款",
  EXCHANGE: "换货",
  RETURN_REFUND: "退货退款",
  WARRANTY_SERVICE: "质保服务",
};

const afterSalesStatusLabels: Record<AfterSalesStatus, string> = {
  PENDING: "待处理",
  PROCESSING: "处理中",
  COMPLETED: "已完成",
  REJECTED: "已拒绝",
  CANCELLED: "已取消",
};

function formatDate(value: string | null | undefined) {
  return value ? new Date(value).toLocaleString("zh-CN") : "—";
}

function formatMoney(value: number | string) {
  const amount = Number(value);
  return Number.isFinite(amount) ? `¥${amount.toFixed(2)}` : String(value);
}

function afterSalesStatusLabel(item: NonNullable<HandoffDetailRead["related_after_sales_case"]>) {
  if (item.type === "WARRANTY_SERVICE" && item.status === "PENDING") return "等待人工审核";
  return afterSalesStatusLabels[item.status];
}

function warrantyDecisionLabel(item: NonNullable<HandoffDetailRead["related_after_sales_case"]>) {
  if (item.type !== "WARRANTY_SERVICE") return item.warranty_resolution ?? "—";
  if (item.status === "PENDING") return "等待人工审核";
  if (item.status === "PROCESSING" && item.warranty_resolution === "REPAIR") {
    return "已决定进入维修处理";
  }
  if (item.status === "PROCESSING" && item.warranty_resolution === "REPLACEMENT") {
    return "已决定进入换新处理";
  }
  if (item.status === "REJECTED" && item.warranty_resolution === null) {
    return "质保申请未通过";
  }
  return item.warranty_resolution ?? "—";
}

export function HandoffDetailPage() {
  const { ticketId: ticketIdParam } = useParams();
  const value = Number(ticketIdParam);
  const ticketId = Number.isInteger(value) && value > 0 ? value : null;
  const { supportAgentId } = useIdentity();
  const [acceptFailed, setAcceptFailed] = useState(false);
  const [acceptRefreshPending, setAcceptRefreshPending] = useState(false);
  const [messageDraft, setMessageDraft] = useState("");
  const [blockedAccess, setBlockedAccess] = useState<{
    supportAgentId: number;
    ticketId: number;
  } | null>(null);
  const [knownOwnedState, setKnownOwnedState] = useState(() => ({
    supportAgentId,
    ticketIds: readKnownOwnedHandoffs(supportAgentId),
  }));
  const queryClient = useQueryClient();
  const queueQuery = useSupportHandoffs(supportAgentId, supportAgentId !== null);
  const queueTicket = queueQuery.data?.find(({ ticket_id }) => ticket_id === ticketId);
  const visibleToCurrentAgent = Boolean(
    queueTicket &&
      (queueTicket.status === "PENDING" ||
        (queueTicket.status === "PROCESSING" && queueTicket.support_agent_id === supportAgentId)),
  );
  const accessBlocked = Boolean(
    blockedAccess && blockedAccess.supportAgentId === supportAgentId && blockedAccess.ticketId === ticketId,
  );
  const knownOwnedTicketIds = knownOwnedState.supportAgentId === supportAgentId
    ? knownOwnedState.ticketIds
    : readKnownOwnedHandoffs(supportAgentId);
  const isKnownOwnedTicket = ticketId !== null && knownOwnedTicketIds.includes(ticketId);
  const acceptHandoff = useAcceptSupportHandoff(supportAgentId);
  const detailQuery = useSupportHandoff(
    supportAgentId,
    ticketId,
    (visibleToCurrentAgent || isKnownOwnedTicket) && !acceptRefreshPending &&
      !acceptHandoff.isError && !accessBlocked,
  );
  const detail = detailQuery.data;
  const canUseHumanChat = Boolean(
    detail && detail.status === "PROCESSING" && detail.conversation_status === "HUMAN_ACTIVE" &&
      detail.support_agent_id === supportAgentId,
  );
  const messagesQuery = useSupportHandoffMessages(
    supportAgentId,
    ticketId,
    visibleToCurrentAgent && canUseHumanChat && !accessBlocked,
  );
  const sendHumanMessage = useSendSupportHumanMessage(supportAgentId, ticketId);
  const hasLostAccess = (error: unknown) =>
    error instanceof ApiError && [401, 403, 404].includes(error.status);
  const permissionLost = accessBlocked || hasLostAccess(detailQuery.error) ||
    hasLostAccess(messagesQuery.error) || hasLostAccess(sendHumanMessage.error);
  const messagesById = new Map((detail?.messages ?? []).map((item) => [item.id, item]));
  if (canUseHumanChat) {
    for (const item of messagesQuery.data ?? []) messagesById.set(item.id, item);
  }
  const displayedMessages = [...messagesById.values()].sort((a, b) => a.sequence_no - b.sequence_no);

  useEffect(() => {
    if (!permissionLost || supportAgentId === null || ticketId === null) return;
    setBlockedAccess({ supportAgentId, ticketId });
    void queryClient.invalidateQueries({
      queryKey: supportHandoffQueryKeys.queue(supportAgentId),
    });
  }, [permissionLost, queryClient, supportAgentId, ticketId]);

  useEffect(() => {
    if (knownOwnedState.supportAgentId !== supportAgentId) {
      setKnownOwnedState({ supportAgentId, ticketIds: readKnownOwnedHandoffs(supportAgentId) });
    }
  }, [knownOwnedState.supportAgentId, supportAgentId]);

  useEffect(() => {
    if (
      !detail || supportAgentId === null || detail.support_agent_id !== supportAgentId ||
      (detail.status !== "PROCESSING" && detail.status !== "CLOSED")
    ) return;
    if (knownOwnedTicketIds.includes(detail.ticket_id)) return;
    const ticketIds = rememberOwnedHandoff(supportAgentId, detail.ticket_id);
    setKnownOwnedState({ supportAgentId, ticketIds });
  }, [detail, knownOwnedTicketIds, supportAgentId]);

  const queueConflict = acceptFailed &&
    queueQuery.data !== undefined &&
    !queueQuery.isError &&
    !queueQuery.isFetching &&
    !visibleToCurrentAgent;

  if (ticketId === null) {
    return <Card className="page-card" title="Handoff 详情"><Empty description="工单编号无效" /></Card>;
  }

  if (queueQuery.isPending && queueQuery.data === undefined) {
    return (
      <Card className="page-card" title={`Handoff #${ticketId}`}>
        <QueryState loading error={null} onRetry={() => void queueQuery.refetch()}><></></QueryState>
      </Card>
    );
  }

  if (queueQuery.data === undefined && queueQuery.isError) {
    return (
      <Card className="page-card" title={`Handoff #${ticketId}`}>
        <QueryState loading={false} error={queueQuery.error} onRetry={() => void queueQuery.refetch()}><></></QueryState>
      </Card>
    );
  }

  if (queueConflict) {
    return (
      <Card className="page-card" title={`Handoff #${ticketId}`}>
        <Space direction="vertical" size="middle">
          <Typography.Text>该工单已被其他客服接管，已刷新当前客服的工单队列。</Typography.Text>
          <Link to="/support/handoffs">返回 Handoff 队列</Link>
        </Space>
      </Card>
    );
  }

  if (!visibleToCurrentAgent && !isKnownOwnedTicket) {
    return (
      <Card className="page-card" title={`Handoff #${ticketId}`}>
        <Space direction="vertical" size="middle">
          <Typography.Text>该工单当前不在你的可见队列中。</Typography.Text>
          <Button onClick={() => void queueQuery.refetch()} loading={queueQuery.isFetching}>刷新队列</Button>
          <Link to="/support/handoffs">返回 Handoff 队列</Link>
        </Space>
      </Card>
    );
  }

  if (permissionLost && detail === undefined) {
    return (
      <Card className="page-card" title={`Handoff #${ticketId}`}>
        <Space direction="vertical" size="middle">
          <Typography.Text type="warning">当前客服已无法读取此工单，已停止详情操作并刷新队列。</Typography.Text>
          <Link to="/support/handoffs">返回 Handoff 队列</Link>
        </Space>
      </Card>
    );
  }

  const acceptError = acceptFailed
    ? acceptHandoff.error instanceof ApiError
      ? acceptHandoff.error.message
      : "接单失败，请查看工单队列中的最新状态。"
    : null;

  return (
    <Space direction="vertical" size="middle" className="full-width">
      <Card
        className="page-card"
        title={`Handoff #${ticketId}`}
        extra={<Link to="/support/handoffs">返回队列</Link>}
      >
        <QueryState
          loading={detailQuery.isPending && detail === undefined}
          error={detail === undefined ? detailQuery.error : null}
          onRetry={() => void detailQuery.refetch()}
        >
          {detail ? (
            permissionLost ? (
              <Alert
                type="warning"
                showIcon
                message="当前工单处理权限已失效"
                description={(
                  <Space direction="vertical">
                    <span>已停止消息操作并刷新工单队列，请返回队列确认当前可处理的工单。</span>
                    <Link to="/support/handoffs">返回 Handoff 队列</Link>
                  </Space>
                )}
              />
            ) : <Row gutter={[16, 16]}>
              <Col xs={24} xl={15}>
                <Card size="small" title="Conversation 历史">
                  <div className="handoff-message-history" aria-live="polite">
                    {displayedMessages.length > 0 ? (
                      displayedMessages.map((message) => (
                          <ConversationMessage key={message.id} message={message} userLabel="用户" />
                        ))
                    ) : <Empty description="暂无已保存的会话消息" />}
                  </div>
                  {canUseHumanChat && messagesQuery.isError ? (
                    <Alert
                      className="section-alert"
                      type="warning"
                      showIcon
                      message="消息读取失败"
                      description={messagesQuery.error instanceof ApiError
                        ? messagesQuery.error.message
                        : "暂时无法读取会话消息，请稍后重试。"}
                      action={(
                        <Button
                          size="small"
                          onClick={() => {
                            void Promise.all([messagesQuery.refetch(), detailQuery.refetch()]);
                          }}
                        >
                          重新读取
                        </Button>
                      )}
                    />
                  ) : null}
                  {canUseHumanChat ? (
                    <form
                      className="support-message-composer"
                      onSubmit={(event: FormEvent<HTMLFormElement>) => {
                        event.preventDefault();
                        const content = messageDraft.trim();
                        if (!content || sendHumanMessage.isPending) return;
                        sendHumanMessage.reset();
                        void sendHumanMessage.mutateAsync(content).then(() => {
                          setMessageDraft("");
                          message.success("消息已发送");
                        }).catch(() => {
                          // The mutation refreshes messages, detail, and queue; never retry a write automatically.
                        });
                      }}
                    >
                      <Input.TextArea
                        value={messageDraft}
                        onChange={(event) => setMessageDraft(event.target.value)}
                        placeholder="输入人工客服消息"
                        autoSize={{ minRows: 2, maxRows: 5 }}
                        disabled={sendHumanMessage.isPending || permissionLost}
                        aria-label="人工客服消息"
                      />
                      <Space className="support-message-actions">
                        {sendHumanMessage.isPending ? (
                          <Typography.Text type="secondary">正在发送…</Typography.Text>
                        ) : null}
                        <Button
                          type="primary"
                          htmlType="submit"
                          loading={sendHumanMessage.isPending}
                          disabled={!messageDraft.trim() || permissionLost}
                        >
                          发送
                        </Button>
                      </Space>
                    </form>
                  ) : detail.status === "CLOSED" || detail.conversation_status === "CLOSED" ? (
                    <Alert className="section-alert" type="info" showIcon message="人工会话已结束" />
                  ) : null}
                  {canUseHumanChat && sendHumanMessage.isError && !permissionLost ? (
                    <Alert
                      className="section-alert"
                      type="error"
                      showIcon
                      message="消息发送失败"
                      description={sendHumanMessage.error instanceof ApiError
                        ? `${sendHumanMessage.error.message} 已重新读取服务端状态；请确认消息未发送后再手动重试。`
                        : "消息未能确认发送结果。已重新读取服务端状态；请确认后再手动重试。"}
                    />
                  ) : null}
                </Card>
              </Col>
              <Col xs={24} xl={9}>
                <Space direction="vertical" size="middle" className="full-width">
                  <Card size="small" title="业务上下文">
                    <Descriptions column={1} size="small" bordered>
                      <Descriptions.Item label="Handoff 状态">
                        <Tag color={detail.status === "PENDING" ? "orange" : "blue"}>
                          {handoffStatusLabels[detail.status]}
                        </Tag>
                      </Descriptions.Item>
                      <Descriptions.Item label="Conversation 状态">
                        {conversationStatusLabels[detail.conversation_status]}
                      </Descriptions.Item>
                      <Descriptions.Item label="原因">{handoffReasonLabels[detail.reason]}</Descriptions.Item>
                      <Descriptions.Item label="摘要">
                        <Typography.Paragraph className="confirmation-summary">{detail.summary}</Typography.Paragraph>
                      </Descriptions.Item>
                      <Descriptions.Item label="创建时间">{formatDate(detail.created_at)}</Descriptions.Item>
                      <Descriptions.Item label="接单时间">{formatDate(detail.accepted_at)}</Descriptions.Item>
                      <Descriptions.Item label="当前客服">{detail.support_agent?.name ?? "尚未分配"}</Descriptions.Item>
                      {detail.resolution_summary ? (
                        <Descriptions.Item label="处理结果摘要">{detail.resolution_summary}</Descriptions.Item>
                      ) : null}
                      {detail.closed_at ? (
                        <Descriptions.Item label="关闭时间">{formatDate(detail.closed_at)}</Descriptions.Item>
                      ) : null}
                    </Descriptions>
                  </Card>

                  <Card size="small" title="关联商品">
                    {detail.related_order_item ? (
                      <Descriptions column={1} size="small" bordered>
                        <Descriptions.Item label="商品项 ID">{detail.related_order_item.id}</Descriptions.Item>
                        <Descriptions.Item label="商品">{detail.related_order_item.product.name}</Descriptions.Item>
                        <Descriptions.Item label="品牌">{detail.related_order_item.product.brand ?? "—"}</Descriptions.Item>
                        <Descriptions.Item label="型号">{detail.related_order_item.product.model ?? "—"}</Descriptions.Item>
                        <Descriptions.Item label="数量">{detail.related_order_item.quantity}</Descriptions.Item>
                        <Descriptions.Item label="单价">{formatMoney(detail.related_order_item.unit_price)}</Descriptions.Item>
                      </Descriptions>
                    ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无关联商品" />}
                  </Card>

                  <Card size="small" title="关联订单">
                    {detail.related_order ? (
                      <Descriptions column={1} size="small" bordered>
                        <Descriptions.Item label="订单 ID">{detail.related_order.id}</Descriptions.Item>
                        <Descriptions.Item label="状态">{orderStatusLabels[detail.related_order.status]}</Descriptions.Item>
                        <Descriptions.Item label="创建时间">{formatDate(detail.related_order.created_at)}</Descriptions.Item>
                        <Descriptions.Item label="支付时间">{formatDate(detail.related_order.paid_at)}</Descriptions.Item>
                        <Descriptions.Item label="发货时间">{formatDate(detail.related_order.shipped_at)}</Descriptions.Item>
                        <Descriptions.Item label="签收时间">{formatDate(detail.related_order.delivered_at)}</Descriptions.Item>
                      </Descriptions>
                    ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无关联订单" />}
                  </Card>

                  <Card size="small" title="关联售后">
                    {detail.related_after_sales_case ? (
                      <Descriptions column={1} size="small" bordered>
                        <Descriptions.Item label="Case ID">{detail.related_after_sales_case.id}</Descriptions.Item>
                        <Descriptions.Item label="类型">{afterSalesTypeLabels[detail.related_after_sales_case.type]}</Descriptions.Item>
                        <Descriptions.Item label="状态">{afterSalesStatusLabel(detail.related_after_sales_case)}</Descriptions.Item>
                        <Descriptions.Item label="原因">
                          <Typography.Paragraph className="confirmation-summary">{detail.related_after_sales_case.reason}</Typography.Paragraph>
                        </Descriptions.Item>
                        <Descriptions.Item label="质保处理决定">{warrantyDecisionLabel(detail.related_after_sales_case)}</Descriptions.Item>
                        <Descriptions.Item label="创建时间">{formatDate(detail.related_after_sales_case.created_at)}</Descriptions.Item>
                      </Descriptions>
                    ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无关联售后" />}
                  </Card>

                  {detail.status === "PROCESSING" && detail.conversation_status === "HUMAN_ACTIVE" ? (
                    <HandoffOperations detail={detail} supportAgentId={supportAgentId} />
                  ) : <Card size="small" title="操作">
                    {acceptError ? (
                      <Typography.Paragraph type="danger">
                        接单失败：{acceptError}
                      </Typography.Paragraph>
                    ) : null}
                    {detail.status === "PENDING" ? (
                      <Button
                        type="primary"
                        loading={acceptHandoff.isPending}
                        disabled={acceptHandoff.isPending}
                        onClick={async () => {
                          setAcceptFailed(false);
                          acceptHandoff.reset();
                          const detailKey = supportHandoffQueryKeys.detail(supportAgentId, ticketId);
                          setAcceptRefreshPending(true);
                          await queryClient.cancelQueries({ queryKey: detailKey });
                          try {
                            await acceptHandoff.mutateAsync(ticketId);
                          } catch {
                            setAcceptFailed(true);
                            await queryClient.invalidateQueries({
                              queryKey: supportHandoffQueryKeys.queue(supportAgentId),
                            });
                            const refreshedTicket = queryClient
                              .getQueryData<SupportHandoffSummary[]>(
                                supportHandoffQueryKeys.queue(supportAgentId),
                              )
                              ?.find(({ ticket_id: id }) => id === ticketId);
                            if (
                              refreshedTicket?.status === "PROCESSING" &&
                              refreshedTicket.support_agent_id === supportAgentId
                            ) {
                              await queryClient.invalidateQueries({
                                queryKey: detailKey,
                                refetchType: "none",
                              });
                              acceptHandoff.reset();
                              setAcceptFailed(false);
                            }
                          } finally {
                            setAcceptRefreshPending(false);
                          }
                        }}
                      >
                        接单
                      </Button>
                    ) : detail.status === "PROCESSING" && detail.conversation_status === "HUMAN_ACTIVE" ? (
                      <Typography.Text type="secondary">人工会话进行中。此阶段由客服与用户直接交流，智能客服不会参与。</Typography.Text>
                    ) : detail.status === "PROCESSING" ? (
                      <Typography.Text type="secondary">工单正在处理中，当前 Conversation 状态为 {conversationStatusLabels[detail.conversation_status]}。</Typography.Text>
                    ) : (
                      <Typography.Text type="secondary">工单已关闭，当前为只读状态。</Typography.Text>
                    )}
                  </Card>}
                </Space>
              </Col>
            </Row>
          ) : null}
        </QueryState>
      </Card>
    </Space>
  );
}
