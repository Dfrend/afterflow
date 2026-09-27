import { useLocation, useNavigate, useOutlet } from "react-router-dom";
import { Alert, Button, Layout as AntLayout, Menu, Select, Space, Typography } from "antd";
import { useIdentity } from "../app/identity-context";
import { ApiConnectionStatus } from "../components/ApiConnectionStatus";
import { IdentitySelection } from "../components/IdentitySelection";
import { useDevIdentities, useUserOrders } from "../hooks/queries";

const userMenuItems = [
  { key: "/user/orders", label: "我的订单" },
  { key: "/user/after-sales", label: "售后记录" },
  { key: "/user/support", label: "智能客服" },
];

export function UserLayout() {
  const { userId, setUserId } = useIdentity();
  const identitiesQuery = useDevIdentities();
  const selectedUser = identitiesQuery.data?.users.find(({ id }) => id === userId);
  const ordersQuery = useUserOrders(selectedUser?.id ?? null, Boolean(selectedUser));
  const navigate = useNavigate();
  const location = useLocation();
  const outlet = useOutlet();

  if (identitiesQuery.isPending || identitiesQuery.isError || !selectedUser) {
    return (
      <AntLayout className="identity-shell">
        <IdentitySelection
          kind="user"
          identities={identitiesQuery.data?.users}
          isLoading={identitiesQuery.isPending}
          error={identitiesQuery.error}
          onRetry={() => void identitiesQuery.refetch()}
          onSelect={setUserId}
        />
      </AntLayout>
    );
  }

  const activeMenuKey = location.pathname.startsWith("/user/orders")
    ? "/user/orders"
    : location.pathname.startsWith("/user/after-sales")
      ? "/user/after-sales"
      : location.pathname.startsWith("/user/support")
        ? "/user/support"
        : "/user/orders";

  return (
    <AntLayout className="app-shell">
      <AntLayout.Header className="app-header">
        <Typography.Title className="app-brand" level={4}>
          Afterflow · 用户端
        </Typography.Title>
        <Menu
          className="app-menu"
          mode="horizontal"
          selectedKeys={[activeMenuKey]}
          items={userMenuItems}
          onClick={({ key }) => navigate(key)}
        />
        <Space className="identity-switcher" size="small">
          <Typography.Text>开发用户</Typography.Text>
          <Select
            aria-label="切换开发用户"
            value={selectedUser.id}
            options={identitiesQuery.data.users.map((identity) => ({
              value: identity.id,
              label: `${identity.name}（${identity.id}）`,
            }))}
            onChange={setUserId}
          />
          <Button size="small" onClick={() => setUserId(null)}>
            退出
          </Button>
        </Space>
      </AntLayout.Header>
      <AntLayout.Content className="app-content">
        <div className="content-column">
          <ApiConnectionStatus
            title="GET /orders 用户接口连接"
            queryKey={["orders", selectedUser.id]}
            isPending={ordersQuery.isPending}
            isError={ordersQuery.isError}
            error={ordersQuery.error}
            successDescription={`已携带 X-User-Id，读取到 ${ordersQuery.data?.length ?? 0} 条订单。`}
          />
          {location.pathname === "/user" ? (
            <Alert
              showIcon
              type="info"
              message={`已选择 ${selectedUser.name}（ID ${selectedUser.id}）`}
              description="可查看订单与售后记录，也可前往智能客服。"
            />
          ) : null}
          {outlet}
        </div>
      </AntLayout.Content>
    </AntLayout>
  );
}
