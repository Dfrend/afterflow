import { Card, Empty, Table, Tag } from "antd";
import type { TableProps } from "antd";
import { Link } from "react-router-dom";
import { useIdentity } from "../../app/identity-context";
import { AfterSalesStatusTag, afterSalesTypeLabel, warrantyResolutionLabel } from "../../components/AfterSalesLabels";
import { QueryState } from "../../components/QueryState";
import { useAfterSalesCases } from "../../hooks/queries";
import type { AfterSalesCaseListItem } from "../../types/api";

function formatDate(value: string) {
  return new Date(value).toLocaleString("zh-CN");
}

export function AfterSalesPage() {
  const { userId } = useIdentity();
  const casesQuery = useAfterSalesCases(userId, userId !== null);
  const columns: TableProps<AfterSalesCaseListItem>["columns"] = [
    { title: "Case ID", dataIndex: "id", render: (id: number) => <Link to={`/user/after-sales/${id}`}>{id}</Link> },
    { title: "商品", dataIndex: ["order_item", "product", "name"] },
    { title: "售后类型", dataIndex: "type", render: afterSalesTypeLabel },
    {
      title: "状态",
      key: "status",
      render: (_, item) => <AfterSalesStatusTag type={item.type} status={item.status} resolution={item.warranty_resolution} />,
    },
    {
      title: "质保处理方向",
      dataIndex: "warranty_resolution",
      render: (value: AfterSalesCaseListItem["warranty_resolution"]) => value ? <Tag>{warrantyResolutionLabel(value)}</Tag> : "—",
    },
    { title: "创建时间", dataIndex: "created_at", render: formatDate },
    { title: "操作", key: "action", render: (_, item) => <Link to={`/user/after-sales/${item.id}`}>查看详情</Link> },
  ];

  return (
    <Card className="page-card" title="售后记录">
      <QueryState loading={casesQuery.isPending} error={casesQuery.error} onRetry={() => void casesQuery.refetch()}>
        {casesQuery.data?.length ? (
          <Table<AfterSalesCaseListItem>
            rowKey="id"
            columns={columns}
            dataSource={casesQuery.data}
            pagination={{ pageSize: 10 }}
            scroll={{ x: 850 }}
          />
        ) : (
          <Empty description="暂无售后记录" />
        )}
      </QueryState>
    </Card>
  );
}
