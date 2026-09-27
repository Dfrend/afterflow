import { useState } from "react";
import { useParams, Link } from "react-router-dom";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Form,
  Input,
  message,
  Modal,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import type { TableProps } from "antd";
import { ApiError } from "../../api/client";
import { useIdentity } from "../../app/identity-context";
import { QueryState } from "../../components/QueryState";
import { useCreateAfterSalesCase, useOrder } from "../../hooks/queries";
import type { OrderItemRead, OrderStatus, OrdinaryAfterSalesType } from "../../types/api";

const orderStatusLabels: Record<OrderStatus, string> = {
  PENDING_PAYMENT: "待付款",
  PAID: "已付款",
  SHIPPED: "已发货",
  DELIVERED: "已签收",
  COMPLETED: "已完成",
  CANCELLED: "已取消",
};

const afterSalesOptions: { value: OrdinaryAfterSalesType; label: string }[] = [
  { value: "REFUND", label: "退款" },
  { value: "EXCHANGE", label: "换货" },
  { value: "RETURN_REFUND", label: "退货退款" },
];

function formatDate(value: string | null) {
  return value ? new Date(value).toLocaleString("zh-CN") : "—";
}

function formatMoney(value: number | string | null) {
  if (value === null) return "—";
  const amount = Number(value);
  return Number.isFinite(amount) ? `¥${amount.toFixed(2)}` : String(value);
}

export function OrderDetailPage() {
  const { orderId: orderIdParam } = useParams();
  const orderIdValue = Number(orderIdParam);
  const orderId = Number.isInteger(orderIdValue) && orderIdValue > 0 ? orderIdValue : null;
  const { userId } = useIdentity();
  const orderQuery = useOrder(userId, orderId, orderId !== null);
  const createCase = useCreateAfterSalesCase(userId);
  const [form] = Form.useForm<{ after_sales_type: OrdinaryAfterSalesType; reason: string }>();
  const [modalItem, setModalItem] = useState<OrderItemRead | null>(null);
  const [messageApi, contextHolder] = message.useMessage();

  const columns: TableProps<OrderItemRead>["columns"] = [
    { title: "商品", dataIndex: ["product", "name"] },
    { title: "品牌", dataIndex: ["product", "brand"], render: (value) => value || "—" },
    { title: "型号", dataIndex: ["product", "model"], render: (value) => value || "—" },
    { title: "数量", dataIndex: "quantity" },
    { title: "单价", dataIndex: "unit_price", render: formatMoney },
    { title: "质保", dataIndex: ["product", "warranty_months"], render: (value) => value == null ? "—" : `${value} 个月` },
    {
      title: "操作",
      key: "actions",
      render: (_, item) => (
        <Space wrap>
          <Button type="link" onClick={() => { setModalItem(item); createCase.reset(); form.resetFields(); }}>
            申请普通售后
          </Button>
          <Link to="/user/support">咨询智能客服</Link>
        </Space>
      ),
    },
  ];

  async function submitOrdinaryAfterSales(values: { after_sales_type: OrdinaryAfterSalesType; reason: string }) {
    if (!modalItem) return;
    try {
      const created = await createCase.mutateAsync({
        order_item_id: modalItem.id,
        after_sales_type: values.after_sales_type,
        reason: values.reason.trim(),
      });
      setModalItem(null);
      form.resetFields();
      messageApi.success(`售后申请已提交，Case ID：${created.id}`);
    } catch {
      // The mutation's ApiError is shown in the form below; keep it open for correction or retry.
    }
  }

  return (
    <>
      {contextHolder}
      <Card className="page-card" title="订单详情" extra={<Link to="/user/orders">返回我的订单</Link>}>
        {orderId === null ? (
          <Alert type="error" showIcon message="订单编号无效" />
        ) : (
          <QueryState loading={orderQuery.isPending} error={orderQuery.error} onRetry={() => void orderQuery.refetch()}>
            {orderQuery.data ? (
              <Space direction="vertical" size="large" className="full-width">
                <Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }}>
                  <Descriptions.Item label="订单 ID">{orderQuery.data.id}</Descriptions.Item>
                  <Descriptions.Item label="订单状态"><Tag>{orderStatusLabels[orderQuery.data.status]}</Tag></Descriptions.Item>
                  <Descriptions.Item label="总金额">{formatMoney(orderQuery.data.total_amount)}</Descriptions.Item>
                  <Descriptions.Item label="创建时间">{formatDate(orderQuery.data.created_at)}</Descriptions.Item>
                  <Descriptions.Item label="支付时间">{formatDate(orderQuery.data.paid_at)}</Descriptions.Item>
                  <Descriptions.Item label="发货时间">{formatDate(orderQuery.data.shipped_at)}</Descriptions.Item>
                  <Descriptions.Item label="签收时间">{formatDate(orderQuery.data.delivered_at)}</Descriptions.Item>
                </Descriptions>
                <div>
                  <Typography.Title level={5}>商品明细</Typography.Title>
                  <Table<OrderItemRead>
                    rowKey="id"
                    columns={columns}
                    dataSource={orderQuery.data.items}
                    pagination={false}
                    scroll={{ x: 900 }}
                  />
                </div>
              </Space>
            ) : null}
          </QueryState>
        )}
      </Card>
      <Modal
        title={modalItem ? `申请普通售后 · ${modalItem.product.name}` : "申请普通售后"}
        open={modalItem !== null}
        onCancel={() => { setModalItem(null); createCase.reset(); }}
        onOk={() => form.submit()}
        okText="提交申请"
        cancelText="取消"
        confirmLoading={createCase.isPending}
        destroyOnHidden
      >
        <Form form={form} layout="vertical" onFinish={submitOrdinaryAfterSales}>
          <Form.Item label="售后类型" name="after_sales_type" rules={[{ required: true, message: "请选择售后类型" }]}>
            <Select options={afterSalesOptions} placeholder="请选择" />
          </Form.Item>
          <Form.Item
            label="原因"
            name="reason"
            rules={[{ required: true, whitespace: true, message: "请填写申请原因" }, { max: 1000, message: "原因不能超过 1000 个字符" }]}
          >
            <Input.TextArea rows={4} maxLength={1000} showCount placeholder="请描述申请原因" />
          </Form.Item>
          {createCase.error ? (
            <Alert
              showIcon
              type="error"
              message={createCase.error instanceof ApiError
                ? createCase.error.status === 0
                  ? "暂时无法连接后端"
                  : `申请未通过：${createCase.error.message}`
                : "提交失败，请重试"}
              description={createCase.error instanceof ApiError
                ? createCase.error.status === 0
                  ? `${createCase.error.message}（${createCase.error.code}）`
                  : `后端错误代码：${createCase.error.code}`
                : undefined}
            />
          ) : null}
        </Form>
      </Modal>
    </>
  );
}
