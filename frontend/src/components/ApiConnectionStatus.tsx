import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button } from "antd";
import { ApiError } from "../api/client";

interface ApiConnectionStatusProps {
  title: string;
  queryKey: readonly unknown[];
  isPending: boolean;
  isError: boolean;
  error: Error | null;
  successDescription: string;
}

function describeError(error: Error | null): string {
  if (error instanceof ApiError) {
    return `${error.message} (${error.code})`;
  }
  return error?.message ?? "请求失败";
}

export function ApiConnectionStatus({
  title,
  queryKey,
  isPending,
  isError,
  error,
  successDescription,
}: ApiConnectionStatusProps) {
  const queryClient = useQueryClient();

  if (isPending) {
    return <Alert showIcon type="info" message={title} description="正在请求后端…" />;
  }

  if (isError) {
    return (
      <Alert
        showIcon
        type="error"
        message={`${title}失败`}
        description={describeError(error)}
        action={
          <Button
            size="small"
            onClick={() => void queryClient.invalidateQueries({ queryKey })}
          >
            重试
          </Button>
        }
      />
    );
  }

  return (
    <Alert
      showIcon
      type="success"
      message={`${title}成功`}
      description={successDescription}
    />
  );
}
