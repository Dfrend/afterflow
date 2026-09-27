import { Alert, Button, Empty, Spin } from "antd";
import type { ReactNode } from "react";
import { ApiError } from "../api/client";

export function QueryState({
  loading,
  error,
  onRetry,
  children,
}: {
  loading: boolean;
  error: Error | null;
  onRetry: () => void;
  children: ReactNode;
}) {
  if (loading) {
    return <Spin tip="正在加载…"><div style={{ minHeight: 80 }} /></Spin>;
  }
  if (error) {
    return (
      <Alert
        showIcon
        type="error"
        message={error instanceof ApiError ? error.message : "读取数据失败"}
        description={error instanceof ApiError && error.code !== "NETWORK_ERROR" ? `错误代码：${error.code}` : undefined}
        action={<Button onClick={onRetry}>重新加载</Button>}
      />
    );
  }
  return <>{children}</>;
}

export function EmptyState({ description }: { description: string }) {
  return <Empty description={description} />;
}
