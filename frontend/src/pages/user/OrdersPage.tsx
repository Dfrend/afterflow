import { Button, Card, Empty, Table, Tag } from "antd";
import type { TableProps } from "antd";
import { Link } from "react-router-dom";
import { useIdentity } from "../../app/identity-context";
import { QueryState } from "../../components/QueryState";
import { useUserOrders } from "../../hooks/queries";
import type { OrderRead, OrderStatus } from "../../types/api";

const statusLabels: Record<OrderStatus, string> = {
  PENDING_PAYMENT: "待付款",
  PAID: "已付款",
  SHIPPED: "已发货",
  DELIVERED: "已签收",
  COMPLETED: "已完成",
  CANCELLED: "已取消",
};

function formatDate(value: string) {
  return new Date(value).toLocaleString("zh-CN");
}

function formatMoney(value: number | string) {
  const amount = Number(value);
  return Number.isFinite(amount) ? `¥${amount.toFixed(2)}` : String(value);
}

export function OrdersPage() {
  const { userId } = useIdentity();
  const ordersQuery = useUserOrders(userId, userId !== null);

  const columns: TableProps<OrderRead>["columns"] = [
    {
      title: "订单 ID",
      dataIndex: "id",
      render: (id: number) => <Link to={`/user/orders/${id}`}>{id}</Link>,
    },
    { title: "订单状态", dataIndex: "status", render: (status: OrderStatus) => <Tag>{statusLabels[status]}</Tag> },
    { title: "创建时间", dataIndex: "created_at", render: formatDate },
    {
      title: "商品概要",
      key: "items",
      render: (_, order) => order.items.map((item) => `${item.product.name} × ${item.quantity}`).join("、"),
    },
    { title: "总金额", dataIndex: "total_amount", render: formatMoney },
    { title: "操作", key: "action", render: (_, order) => <Link to={`/user/orders/${order.id}`}>查看详情</Link> },
  ];

  return (
    <Card className="page-card" title="我的订单" extra={<Button onClick={() => void ordersQuery.refetch()}>重新加载</Button>}>
      <QueryState loading={ordersQuery.isPending} error={ordersQuery.error} onRetry={() => void ordersQuery.refetch()}>
        {ordersQuery.data?.length ? (
          <Table<OrderRead>
            rowKey="id"
            columns={columns}
            dataSource={ordersQuery.data}
            pagination={{ pageSize: 10 }}
            scroll={{ x: 900 }}
          />
        ) : (
          <Empty description="暂无订单" />
        )}
      </QueryState>
    </Card>
  );
}
