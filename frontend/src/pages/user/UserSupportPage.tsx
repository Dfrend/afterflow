import { useEffect, useRef, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Empty, Input, Space, Spin, Typography } from "antd";
import { ApiError } from "../../api/client";
import { useIdentity } from "../../app/identity-context";
import { ConfirmationCard } from "../../components/conversation/ConfirmationCard";
import { ConversationMessage } from "../../components/conversation/ConversationMessage";
import {
  ConversationStatus as ConversationStatusTag,
  ConversationStatusNotice,
} from "../../components/conversation/ConversationStatus";
import { QueryState } from "../../components/QueryState";
import {
  useConversation,
  useConversationMessages,
  useConversations,
  useCancelConfirmation,
  useConfirmation,
  useConfirmConfirmation,
  useCreateConversation,
  usePendingConfirmation,
  useSendConversationMessage,
  conversationQueryKeys,
} from "../../hooks/queries";
import type { ConversationRead, ConversationStatus } from "../../types/api";

const conversationStatusFallback: ConversationStatus = "AGENT_ACTIVE";

export function UserSupportPage() {
  const { userId } = useIdentity();
  const queryClient = useQueryClient();
  const conversationsQuery = useConversations(userId, userId !== null);
  const createConversation = useCreateConversation(userId);
  const confirmPending = useConfirmConfirmation(userId);
  const cancelPending = useCancelConfirmation(userId);
  const attemptedUsers = useRef(new Set<number>());
  const [draft, setDraft] = useState("");
  const [actionConfirmationId, setActionConfirmationId] = useState<number | null>(null);

  const activeConversation =
    conversationsQuery.data?.find(({ status }) => status !== "CLOSED") ?? null;
  const latestConversation = conversationsQuery.data?.reduce<ConversationRead | null>(
    (latest, candidate) =>
      latest === null || Date.parse(candidate.updated_at) > Date.parse(latest.updated_at)
        ? candidate
        : latest,
    null,
  ) ?? null;
  const listedConversation = activeConversation ?? latestConversation;
  const conversationId = listedConversation?.id ?? null;
  const conversationQuery = useConversation(
    userId,
    conversationId,
    conversationId !== null,
    listedConversation ?? undefined,
  );
  const conversation = conversationQuery.data ?? listedConversation;
  const isHumanStage =
    conversation?.status === "HANDOFF_PENDING" || conversation?.status === "HUMAN_ACTIVE";
  const messagesQuery = useConversationMessages(
    userId,
    conversationId,
    conversationId !== null,
    isHumanStage,
  );
  const pendingConfirmationQuery = usePendingConfirmation(
    userId,
    conversationId,
    conversationId !== null,
  );
  const actionConfirmationQuery = useConfirmation(
    userId,
    actionConfirmationId,
    actionConfirmationId !== null && (confirmPending.isError || cancelPending.isError),
  );
  const sendMessage = useSendConversationMessage(userId, conversationId);
  const pendingConfirmation = pendingConfirmationQuery.data?.confirmation ?? null;
  const confirmation =
    pendingConfirmation ??
    confirmPending.data?.confirmation ??
    cancelPending.data ??
    actionConfirmationQuery.data ??
    null;

  function actionErrorMessage(error: unknown): string {
    return error instanceof ApiError
      ? error.message
      : "服务暂时无法完成操作，请查看最新状态后再试。";
  }

  const confirmationActionError = confirmation && actionConfirmationId === confirmation.id
    ? confirmPending.isError
      ? actionErrorMessage(confirmPending.error)
      : cancelPending.isError
        ? actionErrorMessage(cancelPending.error)
        : null
    : null;

  useEffect(() => {
    const updated = conversationQuery.data;
    if (userId === null || updated === undefined) return;
    queryClient.setQueryData<ConversationRead[]>(
      conversationQueryKeys.list(userId),
      (current) => current?.map((item) =>
        item.id === updated.id ? { ...item, status: updated.status, updated_at: updated.updated_at, closed_at: updated.closed_at } : item,
      ),
    );
  }, [conversationQuery.data, queryClient, userId]);

  function handleConfirm() {
    if (
      !pendingConfirmation ||
      pendingConfirmationQuery.isFetching ||
      pendingConfirmationQuery.isError ||
      conversationId === null
    ) {
      return;
    }
    setActionConfirmationId(pendingConfirmation.id);
    confirmPending.mutate({
      confirmationId: pendingConfirmation.id,
      conversationId,
    });
  }

  function handleCancel() {
    if (
      !pendingConfirmation ||
      pendingConfirmationQuery.isFetching ||
      pendingConfirmationQuery.isError ||
      conversationId === null
    ) {
      return;
    }
    setActionConfirmationId(pendingConfirmation.id);
    cancelPending.mutate({
      confirmationId: pendingConfirmation.id,
      conversationId,
    });
  }

  useEffect(() => {
    if (
      userId === null ||
      !conversationsQuery.isSuccess ||
      conversationsQuery.isFetching ||
      (conversationsQuery.data?.length ?? 0) > 0 ||
      attemptedUsers.current.has(userId)
    ) {
      return;
    }

    // Guard the side effect against StrictMode's development effect replay and
    // repeated renders while the create request is in flight.
    attemptedUsers.current.add(userId);
    createConversation.mutate();
  }, [
    conversationsQuery.isFetching,
    conversationsQuery.isSuccess,
    conversationsQuery.data?.length,
    createConversation.mutate,
    userId,
  ]);

  function retryCreateConversation() {
    if (userId === null) return;
    attemptedUsers.current.delete(userId);
    createConversation.reset();
    void conversationsQuery.refetch();
  }

  function startNewConversation() {
    if (createConversation.isPending) return;
    createConversation.reset();
    createConversation.mutate();
  }

  function handleSend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = draft.trim();
    if (!content || !canSend) return;
    sendMessage.mutate(content, {
      onSuccess: () => setDraft(""),
    });
  }

  const canSend =
    (conversation?.status === "AGENT_ACTIVE" ||
      conversation?.status === "HANDOFF_PENDING" ||
      conversation?.status === "HUMAN_ACTIVE") &&
    conversationQuery.data !== undefined &&
    messagesQuery.data !== undefined &&
    !sendMessage.isPending;

  if (userId === null) {
    return <Alert showIcon type="warning" message="请先选择开发用户身份。" />;
  }

  if (conversationsQuery.isPending && conversationsQuery.data === undefined) {
    return (
      <Card className="page-card" title="智能客服">
        <Spin tip="正在恢复会话…"><div style={{ minHeight: 100 }} /></Spin>
      </Card>
    );
  }

  if (conversationsQuery.isError && conversationsQuery.data === undefined) {
    return (
      <Card className="page-card" title="智能客服">
        <QueryState
          loading={false}
          error={conversationsQuery.error}
          onRetry={() => void conversationsQuery.refetch()}
        >
          <Empty description="无法读取会话" />
        </QueryState>
      </Card>
    );
  }

  if (listedConversation === null) {
    if (createConversation.isError) {
      return (
        <Card className="page-card" title="智能客服">
          <Alert
            showIcon
            type="error"
            message="无法创建智能客服会话"
            description={createConversation.error instanceof ApiError
              ? createConversation.error.message
              : "请检查网络后重试。"}
            action={<Button onClick={retryCreateConversation}>重新读取并重试</Button>}
          />
        </Card>
      );
    }

    return (
      <Card className="page-card" title="智能客服">
        <Spin tip={createConversation.isPending ? "正在创建会话…" : "正在准备会话…"}>
          <div style={{ minHeight: 100 }} />
        </Spin>
      </Card>
    );
  }

  const displayedStatus = conversation?.status ?? conversationStatusFallback;

  return (
    <Space direction="vertical" size="middle" className="conversation-page">
      <Card
        className="page-card"
        title="智能客服"
        extra={<ConversationStatusTag status={displayedStatus} />}
      >
        <Typography.Text type="secondary">
          会话 #{conversationId} · 页面会按服务端状态恢复当前会话
        </Typography.Text>
        {conversationQuery.isError ? (
          <Alert
            className="conversation-detail-error"
            showIcon
            type={isHumanStage ? "warning" : "error"}
            message={isHumanStage ? "人工会话状态暂时无法刷新" : "无法读取最新会话状态"}
            description={isHumanStage
              ? "本次刷新失败，页面会继续尝试获取最新状态。"
              : conversationQuery.error instanceof ApiError
                ? conversationQuery.error.message
                : "请重新加载会话状态。"}
            action={<Button onClick={() => void conversationQuery.refetch()}>重新加载</Button>}
          />
        ) : null}
      </Card>

      {isHumanStage && messagesQuery.isError ? (
        <Alert
          showIcon
          type="warning"
          message="人工会话消息暂时无法刷新"
          description="页面会继续尝试获取新消息，你仍可以继续留言。"
          action={<Button onClick={() => void messagesQuery.refetch()}>立即刷新</Button>}
        />
      ) : null}

      <Card className="conversation-history-card" title="消息历史">
        <div className="conversation-message-list" aria-live="polite">
          <QueryState
            loading={messagesQuery.isPending && messagesQuery.data === undefined}
            error={messagesQuery.data === undefined ? messagesQuery.error : null}
            onRetry={() => void messagesQuery.refetch()}
          >
            {messagesQuery.data?.length ? (
              messagesQuery.data.map((message) => (
                <ConversationMessage key={message.id} message={message} />
              ))
            ) : (
              <Empty description="开始发送消息，与智能客服交流" />
            )}
          </QueryState>
        </div>
      </Card>

      {pendingConfirmationQuery.isError ? (
        <Alert
          showIcon
          type="error"
          message="无法读取待确认操作"
          description={pendingConfirmationQuery.error instanceof ApiError
            ? pendingConfirmationQuery.error.message
            : "请重新加载服务端状态。"}
          action={
            <Button onClick={() => void pendingConfirmationQuery.refetch()}>
              重新加载
            </Button>
          }
        />
      ) : null}

      {confirmation ? (
        <ConfirmationCard
          confirmation={confirmation}
          busyAction={confirmPending.isPending
            ? "confirm"
            : cancelPending.isPending
              ? "cancel"
              : null}
          actionsDisabled={
            pendingConfirmationQuery.isFetching ||
            pendingConfirmationQuery.isError ||
            pendingConfirmation?.id !== confirmation.id
          }
          actionError={confirmationActionError}
          onConfirm={handleConfirm}
          onCancel={handleCancel}
        />
      ) : null}

      <ConversationStatusNotice status={displayedStatus} />

      {sendMessage.isPending && displayedStatus === "AGENT_ACTIVE" ? (
        <Alert showIcon type="info" message="智能客服正在处理…" />
      ) : null}

      {sendMessage.isError ? (
        <Alert
          showIcon
          type="warning"
          message={displayedStatus === "AGENT_ACTIVE"
            ? "智能助手暂时无法完成回复，请稍后重试。"
            : "消息发送状态暂时无法确认。"}
          description={displayedStatus === "AGENT_ACTIVE"
            ? "消息历史已重新同步；当前输入已保留且未自动重复提交，请先查看历史再决定是否发送。"
            : "消息历史已重新同步；当前输入已保留且未自动重复提交，请先检查消息是否已保存。"}
        />
      ) : null}

      {displayedStatus !== "CLOSED" ? (
        <Card className="page-card" title="发送消息">
          <form className="conversation-composer" onSubmit={handleSend}>
            <Input.TextArea
              aria-label="输入消息"
              autoSize={{ minRows: 3, maxRows: 8 }}
              disabled={!canSend}
              placeholder="输入需要咨询的问题"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
            />
            <Button
              type="primary"
              htmlType="submit"
              disabled={!canSend || !draft.trim()}
              loading={sendMessage.isPending}
            >
              发送
            </Button>
          </form>
        </Card>
      ) : null}

      {displayedStatus === "CLOSED" ? (
        <Card className="page-card" title="服务已结束">
          {createConversation.isError ? (
            <Alert
              showIcon
              type="error"
              className="conversation-detail-error"
              message="无法开始新的咨询"
              description={createConversation.error instanceof ApiError
                ? createConversation.error.message
                : "请检查连接后重试。"}
            />
          ) : null}
          <Button
            type="primary"
            loading={createConversation.isPending}
            disabled={createConversation.isPending}
            onClick={startNewConversation}
          >
            开始新的咨询
          </Button>
        </Card>
      ) : null}
    </Space>
  );
}
