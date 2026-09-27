import { BrowserRouter, Route, Routes } from "react-router-dom";
import { SupportLayout } from "../layouts/SupportLayout";
import { UserLayout } from "../layouts/UserLayout";
import { NotFoundPage } from "../pages/NotFoundPage";
import { HandoffsPage } from "../pages/support/HandoffsPage";
import { HandoffDetailPage } from "../pages/support/HandoffDetailPage";
import { SupportHomePage } from "../pages/support/SupportHomePage";
import { AfterSalesPage } from "../pages/user/AfterSalesPage";
import { AfterSalesDetailPage } from "../pages/user/AfterSalesDetailPage";
import { OrderDetailPage } from "../pages/user/OrderDetailPage";
import { OrdersPage } from "../pages/user/OrdersPage";
import { UserHomePage } from "../pages/user/UserHomePage";
import { UserSupportPage } from "../pages/user/UserSupportPage";

export function AppRouter() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/user" element={<UserLayout />}>
          <Route index element={<UserHomePage />} />
          <Route path="orders" element={<OrdersPage />} />
          <Route path="orders/:orderId" element={<OrderDetailPage />} />
          <Route path="after-sales" element={<AfterSalesPage />} />
          <Route path="after-sales/:caseId" element={<AfterSalesDetailPage />} />
          <Route path="support" element={<UserSupportPage />} />
        </Route>
        <Route path="/support" element={<SupportLayout />}>
          <Route index element={<SupportHomePage />} />
          <Route path="handoffs" element={<HandoffsPage />} />
          <Route path="handoffs/:ticketId" element={<HandoffDetailPage />} />
        </Route>
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </BrowserRouter>
  );
}
