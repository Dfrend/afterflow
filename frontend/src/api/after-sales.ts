import { apiRequest } from "./client";
import type {
  AfterSalesCaseCreated,
  AfterSalesCaseDetail,
  AfterSalesCaseListItem,
  CreateAfterSalesCaseRequest,
} from "../types/api";

export function getAfterSalesCases(): Promise<AfterSalesCaseListItem[]> {
  return apiRequest<AfterSalesCaseListItem[]>("/after-sales", { identity: "user" });
}

export function getAfterSalesCase(caseId: number): Promise<AfterSalesCaseDetail> {
  return apiRequest<AfterSalesCaseDetail>(`/after-sales/${caseId}`, {
    identity: "user",
  });
}

export function createAfterSalesCase(
  request: CreateAfterSalesCaseRequest,
): Promise<AfterSalesCaseCreated> {
  return apiRequest<AfterSalesCaseCreated>("/after-sales", {
    method: "POST",
    identity: "user",
    body: request,
  });
}
