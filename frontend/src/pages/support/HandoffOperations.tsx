import { useMemo, useState } from "react";
import { Alert, Button, Card, Form, Input, message, Modal, Space, Typography } from "antd";
import { ApiError } from "../../api/client";
import { useSupportHandoffActions } from "../../hooks/queries";
import type { HandoffDetailRead, HandoffReason, WarrantyResolution } from "../../types/api";

type ActionName =
  | "manual-approve"
  | "manual-reject"
  | "warranty-repair"
  | "warranty-replacement"
  | "warranty-reject"
  | "close";

interface ActionFormValues {
  reason?: string;
  review_note?: string;
  resolution_summary?: string;
}

interface ActionDescription {
  title: string;
  field: keyof ActionFormValues;
  label: string;
  placeholder: string;
  maxLength: number;
  warning?: string;
}

const descriptions: Record<ActionName, ActionDescription> = {
  "manual-approve": {
    title: "核实通过并创建待审质保申请",
    field: "reason",
    label: "核实说明",
    placeholder: "填写资格核实结果和质保申请说明",
    maxLength: 1000,
  },
  "manual-reject": {
    title: "核实不通过并结束会话",
    field: "review_note",
    label: "审核说明",
    placeholder: "填写不通过原因。提交后 Handoff 与 Conversation 将关闭。",
    maxLength: 2000,
    warning: "这是终止性操作，会关闭当前 Handoff 和 Conversation，不能继续发送消息或审核。请先通过 HUMAN Message 向用户说明结果。",
  },
  "warranty-repair": {
    title: "批准维修",
    field: "review_note",
    label: "审核说明",
    placeholder: "填写质保审核依据",
    maxLength: 2000,
  },
  "warranty-replacement": {
    title: "批准换新",
    field: "review_note",
    label: "审核说明",
    placeholder: "填写质保审核依据",
    maxLength: 2000,
  },
  "warranty-reject": {
    title: "拒绝质保",
    field: "review_note",
    label: "审核说明",
    placeholder: "填写质保未通过的原因",
    maxLength: 2000,
  },
  close: {
    title: "关闭 Handoff",
    field: "resolution_summary",
    label: "处理结果摘要",
    placeholder: "总结与用户沟通的结果和后续安排",
    maxLength: 4000,
    warning: "关闭后 Conversation 也会结束。若售后已进入维修或换新处理，关闭工单不会代表履约完成。",
  },
};

const ordinaryReasons = new Set<HandoffReason>([
  "USER_REQUEST",
  "KNOWLEDGE_INSUFFICIENT",
  "AGENT_CANNOT_RESOLVE",
]);

function warrantyDecision(caseData: NonNullable<HandoffDetailRead["related_after_sales_case"]>) {
  if (caseData.type !== "WARRANTY_SERVICE") return null;
  if (caseData.status === "PENDING") return "等待人工审核";
  if (caseData.status === "REJECTED" && caseData.warranty_resolution === null) {
    return "质保申请未通过";
  }
  if (caseData.status === "PROCESSING" && caseData.warranty_resolution === "REPAIR") {
    return "已决定进入维修处理";
  }
  if (caseData.status === "PROCESSING" && caseData.warranty_resolution === "REPLACEMENT") {
    return "已决定进入换新处理";
  }
  return null;
}

export function HandoffOperations({
  detail,
  supportAgentId,
}: {
  detail: HandoffDetailRead;
  supportAgentId: number | null;
}) {
  const [activeAction, setActiveAction] = useState<ActionName | null>(null);
  const [form] = Form.useForm<ActionFormValues>();
  const actions = useSupportHandoffActions(supportAgentId, detail.ticket_id);
  const mutations = [
    actions.approveManual,
    actions.rejectManual,
    actions.approveWarranty,
    actions.rejectWarranty,
    actions.close,
  ];
  const submitting = mutations.some((mutation) => mutation.isPending);
  const caseData = detail.related_after_sales_case;
  const isAssignee = supportAgentId !== null && detail.support_agent_id === supportAgentId;
  const activeHumanConversation = detail.status === "PROCESSING" &&
    detail.conversation_status === "HUMAN_ACTIVE" && isAssignee;
  const manualReview = activeHumanConversation && detail.reason === "MANUAL_REVIEW" && caseData === null;
  const warrantyPending = activeHumanConversation && caseData?.type === "WARRANTY_SERVICE" &&
    caseData.status === "PENDING";
  const reviewedWarranty = caseData?.type === "WARRANTY_SERVICE" &&
    ((caseData.status === "PROCESSING" &&
      (caseData.warranty_resolution === "REPAIR" || caseData.warranty_resolution === "REPLACEMENT")) ||
      (caseData.status === "REJECTED" && caseData.warranty_resolution === null));
  const canClose = activeHumanConversation && !warrantyPending &&
    (ordinaryReasons.has(detail.reason) || reviewedWarranty);
  const allowed = useMemo<Record<ActionName, boolean>>(() => ({
    "manual-approve": manualReview,
    "manual-reject": manualReview,
    "warranty-repair": warrantyPending,
    "warranty-replacement": warrantyPending,
    "warranty-reject": warrantyPending,
    close: canClose,
  }), [manualReview, warrantyPending, canClose]);

  const activeMutation = activeAction === "manual-approve"
    ? actions.approveManual
    : activeAction === "manual-reject"
      ? actions.rejectManual
      : activeAction === "warranty-repair" || activeAction === "warranty-replacement"
        ? actions.approveWarranty
        : activeAction === "warranty-reject"
          ? actions.rejectWarranty
          : activeAction === "close"
            ? actions.close
            : null;
  const actionError = activeMutation?.error;
  const operationUnavailable = activeAction !== null && !allowed[activeAction];

  function begin(action: ActionName) {
    if (!allowed[action] || submitting) return;
    for (const mutation of mutations) mutation.reset();
    form.resetFields();
    setActiveAction(action);
  }

  async function submit(values: ActionFormValues) {
    if (!activeAction || !allowed[activeAction] || submitting) return;
    try {
      switch (activeAction) {
        case "manual-approve":
          await actions.approveManual.mutateAsync({ reason: values.reason!.trim() });
          message.success("人工资格已核实，质保申请已进入待审核状态");
          break;
        case "manual-reject":
          await actions.rejectManual.mutateAsync({ review_note: values.review_note!.trim() });
          message.success("资格核实未通过，会话已结束");
          break;
        case "warranty-repair":
        case "warranty-replacement": {
          const resolution: WarrantyResolution = activeAction === "warranty-repair" ? "REPAIR" : "REPLACEMENT";
          await actions.approveWarranty.mutateAsync({ resolution, review_note: values.review_note!.trim() });
          message.success(resolution === "REPAIR" ? "已决定进入维修处理" : "已决定进入换新处理");
          break;
        }
        case "warranty-reject":
          await actions.rejectWarranty.mutateAsync({ review_note: values.review_note!.trim() });
          message.success("质保申请已拒绝，人工会话仍保持开启");
          break;
        case "close":
          await actions.close.mutateAsync({ resolution_summary: values.resolution_summary!.trim() });
          message.success("Handoff 已关闭");
          break;
      }
      setActiveAction(null);
      form.resetFields();
    } catch {
      // Keep the modal open with the backend error after the mutation refreshes server state.
    }
  }

  const closePermissionError = !activeHumanConversation
    ? null
    : "当前服务端状态不允许执行人工操作。请刷新工单后再试。";

  if (detail.status === "CLOSED" || detail.conversation_status === "CLOSED") {
    return (
      <Card size="small" title="人工操作">
        <Typography.Text type="secondary">Handoff 与 Conversation 已关闭，当前为只读状态。</Typography.Text>
      </Card>
    );
  }

  return (
    <Card size="small" title={manualReview ? "人工资格核实" : warrantyPending ? "质保审核" : "人工操作"}>
      {!activeHumanConversation ? (
        <Typography.Text type="secondary">当前状态不可执行人工操作。</Typography.Text>
      ) : manualReview ? (
        <Space wrap>
          <Button type="primary" disabled={submitting} onClick={() => begin("manual-approve")}>核实通过</Button>
          <Button danger disabled={submitting} onClick={() => begin("manual-reject")}>核实不通过</Button>
        </Space>
      ) : warrantyPending ? (
        <Space wrap>
          <Button type="primary" disabled={submitting} onClick={() => begin("warranty-repair")}>批准维修</Button>
          <Button type="primary" disabled={submitting} onClick={() => begin("warranty-replacement")}>批准换新</Button>
          <Button danger disabled={submitting} onClick={() => begin("warranty-reject")}>拒绝质保</Button>
        </Space>
      ) : (
        <Space direction="vertical" size="middle" className="full-width">
          {caseData?.type === "WARRANTY_SERVICE" ? (
            <Alert
              type={caseData.status === "REJECTED" ? "warning" : "info"}
              showIcon
              message={warrantyDecision(caseData) ?? "质保状态已由服务端更新"}
              description="质保审核结果不会自动关闭人工会话。完成解释后可单独关闭工单。"
            />
          ) : null}
          {canClose ? (
            <Button danger type="primary" disabled={submitting} onClick={() => begin("close")}>
              填写处理摘要并关闭
            </Button>
          ) : (
            <Typography.Text type="secondary">
              {manualReview
                ? "请先完成人工资格核实。"
                : warrantyPending
                  ? "质保审核完成前不能关闭 Handoff。"
                  : closePermissionError ?? "当前没有可用的人工操作。"}
            </Typography.Text>
          )}
        </Space>
      )}

      <Modal
        title={activeAction ? descriptions[activeAction].title : "人工操作"}
        open={activeAction !== null}
        okText={activeAction?.startsWith("manual-") && activeAction === "manual-reject"
          ? "确认并关闭"
          : activeAction === "close" ? "确认关闭" : "提交审核"}
        cancelText="返回"
        confirmLoading={submitting}
        okButtonProps={{
          danger: activeAction === "manual-reject" || activeAction === "warranty-reject" || activeAction === "close",
          disabled: submitting || operationUnavailable,
        }}
        cancelButtonProps={{ disabled: submitting }}
        closable={!submitting}
        maskClosable={!submitting}
        onCancel={() => {
          if (submitting) return;
          setActiveAction(null);
          form.resetFields();
        }}
        onOk={() => form.submit()}
        destroyOnClose
      >
        {activeAction ? (
          <>
            {descriptions[activeAction].warning ? (
              <Alert className="section-alert" type="warning" showIcon message={descriptions[activeAction].warning} />
            ) : null}
            {actionError ? (
              <Alert
                className="section-alert"
                type="error"
                showIcon
                message="操作失败，已重新读取工单状态"
                description={actionError instanceof ApiError
                  ? actionError.message
                  : "服务暂时无法完成操作，请查看最新状态后再决定是否重试。"}
              />
            ) : null}
            {operationUnavailable ? (
              <Alert
                className="section-alert"
                type="warning"
                showIcon
                message="工单状态已变化，此操作已不可用"
                description="已根据最新服务端状态禁用提交。关闭窗口查看当前可用操作。"
              />
            ) : null}
            <Form<ActionFormValues>
              className="handoff-action-form"
              form={form}
              layout="vertical"
              onFinish={(values) => void submit(values)}
              disabled={submitting || operationUnavailable}
            >
              <Form.Item
                name={descriptions[activeAction].field}
                label={descriptions[activeAction].label}
                rules={[
                  { required: true, whitespace: true, message: "此项为必填项" },
                  { max: descriptions[activeAction].maxLength, message: `最多填写 ${descriptions[activeAction].maxLength} 个字符` },
                ]}
              >
                <Input.TextArea
                  autoSize={{ minRows: 3, maxRows: 7 }}
                  maxLength={descriptions[activeAction].maxLength}
                  showCount
                  placeholder={descriptions[activeAction].placeholder}
                />
              </Form.Item>
              {submitting ? <Typography.Text type="secondary">正在提交…</Typography.Text> : null}
            </Form>
          </>
        ) : null}
      </Modal>
    </Card>
  );
}
