import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import { IdentityProvider } from "./app/identity-context";
import { queryClient } from "./app/query-client";
import { AppRouter } from "./router/AppRouter";
import "antd/dist/reset.css";
import "./styles.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ConfigProvider
      locale={zhCN}
      theme={{ token: { colorPrimary: "#2f6fed", borderRadius: 8 } }}
    >
      <QueryClientProvider client={queryClient}>
        <IdentityProvider>
          <AppRouter />
        </IdentityProvider>
      </QueryClientProvider>
    </ConfigProvider>
  </React.StrictMode>,
);
