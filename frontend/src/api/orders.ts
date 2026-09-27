import { apiRequest } from "./client";
import type { OrderRead } from "../types/api";

export function getOrders(): Promise<OrderRead[]> {
  return apiRequest<OrderRead[]>("/orders", { identity: "user" });
}

export function getOrder(orderId: number): Promise<OrderRead> {
  return apiRequest<OrderRead>(`/orders/${orderId}`, { identity: "user" });
}
