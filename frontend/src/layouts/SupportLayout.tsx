import { useLocation, useNavigate, useOutlet } from "react-router-dom";
import { Alert, Button, Layout as AntLayout, Menu, Select, Space, Typography } from "antd";
import { useIdentity } from "../app/identity-context";
import { ApiConnectionStatus } from "../components/ApiConnectionStatus";
import { IdentitySelection } from "../components/IdentitySelection";
import { useDevIdentities, useSupportHandoffs } from "../hooks/queries";

const supportMenuItems = [{ key: "/support/handoffs", label: "Handoff 工作台" }];

export function SupportLayout() {
  const { supportAgentId, setSupportAgentId } = useIdentity();
  const identitiesQuery = useDevIdentities();
  const selectedAgent = identitiesQuery.data?.support_agents.find(
    ({ id }) => id === supportAgentId,
  );
  const handoffsQuery = useSupportHandoffs(
    selectedAgent?.id ?? null,
    Boolean(selectedAgent),
  );
  const navigate = useNavigate();
  const location = useLocation();
  const outlet = useOutlet();

  if (identitiesQuery.isPending || identitiesQuery.isError || !selectedAgent) {
    return (
      <AntLayout className="identity-shell">
        <IdentitySelection
          kind="support"
          identities={identitiesQuery.data?.support_agents}
          isLoading={identitiesQuery.isPending}
          error={identitiesQuery.error}
          onRetry={() => void identitiesQuery.refetch()}
          onSelect={setSupportAgentId}
        />
      </AntLayout>
    );
  }

  return (
    <AntLayout className="app-shell">
      <AntLayout.Header className="app-header">
        <Typography.Title className="app-brand" level={4}>
          Afterflow · 客服端
        </Typography.Title>
        <Menu
          className="app-menu"
          mode="horizontal"
          selectedKeys={location.pathname.startsWith("/support/handoffs") ? ["/support/handoffs"] : []}
          items={supportMenuItems}
          onClick={({ key }) => navigate(key)}
        />
        <Space className="identity-switcher" size="small">
          <Typography.Text>开发客服</Typography.Text>
          <Select
            aria-label="切换开发客服"
            value={selectedAgent.id}
            options={identitiesQuery.data.support_agents.map((identity) => ({
              value: identity.id,
              label: `${identity.name}（${identity.id}）`,
            }))}
            onChange={setSupportAgentId}
          />
          <Button size="small" onClick={() => setSupportAgentId(null)}>
            退出
          </Button>
        </Space>
      </AntLayout.Header>
      <AntLayout.Content className="app-content">
        <div className="content-column">
          <ApiConnectionStatus
            title="GET /support/handoffs 客服接口连接"
            queryKey={["support", "handoffs", selectedAgent.id]}
            isPending={handoffsQuery.isPending}
            isError={handoffsQuery.isError}
            error={handoffsQuery.error}
            successDescription={`已携带 X-Support-Agent-Id，读取到 ${handoffsQuery.data?.length ?? 0} 条可见工单。`}
          />
          {location.pathname === "/support" ? (
            <Alert
              showIcon
              type="info"
              message={`已选择 ${selectedAgent.name}（ID ${selectedAgent.id}）`}
              description="从上方导航进入 Handoff 工作台占位页面。"
            />
          ) : null}
          {outlet}
        </div>
      </AntLayout.Content>
    </AntLayout>
  );
}
