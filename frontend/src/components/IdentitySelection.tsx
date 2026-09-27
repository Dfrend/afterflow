import { useState } from "react";
import { Alert, Button, Card, Empty, Result, Select, Spin, Typography } from "antd";
import type { DevIdentity } from "../types/api";

interface IdentitySelectionProps {
  kind: "user" | "support";
  identities: DevIdentity[] | undefined;
  isLoading: boolean;
  error: Error | null;
  onRetry: () => void;
  onSelect: (id: number) => void;
}

export function IdentitySelection({
  kind,
  identities,
  isLoading,
  error,
  onRetry,
  onSelect,
}: IdentitySelectionProps) {
  const [selectedId, setSelectedId] = useState<number>();
  const roleName = kind === "user" ? "用户" : "客服";

  if (isLoading) {
    return (
      <div className="identity-loading">
        <Spin size="large" />
        <Typography.Text>正在读取开发身份…</Typography.Text>
      </div>
    );
  }

  if (error) {
    return (
      <Result
        status="error"
        title="无法读取开发身份"
        subTitle={error.message}
        extra={<Button onClick={onRetry}>重试</Button>}
      />
    );
  }

  return (
    <div className="identity-selection">
      <Card title={`选择开发${roleName}`}>
        <Typography.Paragraph type="secondary">
          身份列表来自后端开发接口，选择结果仅保存在当前浏览器会话。
        </Typography.Paragraph>
        {identities?.length ? (
          <>
            <Select
              aria-label={`选择开发${roleName}`}
              className="identity-select"
              placeholder={`请选择${roleName}`}
              value={selectedId}
              options={identities.map((identity) => ({
                value: identity.id,
                label: `${identity.name}（ID ${identity.id}）`,
              }))}
              onChange={setSelectedId}
            />
            <Button
              className="identity-submit"
              type="primary"
              disabled={selectedId === undefined}
              onClick={() => selectedId !== undefined && onSelect(selectedId)}
            >
              进入{kind === "user" ? "用户端" : "客服工作台"}
            </Button>
          </>
        ) : (
          <>
            <Empty description="后端暂未返回开发身份" />
            <Alert
              type="info"
              showIcon
              message="请确认后端已初始化开发身份后重试。"
            />
          </>
        )}
      </Card>
    </div>
  );
}
