import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import HealthGrid from "../pages/HealthGrid.jsx";

const check = (name, status, severity = "critical", message = "") => ({
  name,
  type: name,
  severity,
  status,
  message,
  last_run_at: new Date().toISOString(),
});

const TABLES = [
  {
    key: "shop.orders",
    datasource: "shop",
    table: "orders",
    description: "Raw orders",
    health: "red",
    last_run_at: new Date().toISOString(),
    schedule_seconds: 30,
    open_incidents: 1,
    checks: [check("freshness", "fail", "critical", "data is stale"), check("volume", "pass")],
  },
  {
    key: "shop.customers",
    datasource: "shop",
    table: "customers",
    description: "Sign-ups",
    health: "green",
    last_run_at: new Date().toISOString(),
    schedule_seconds: 60,
    open_incidents: 0,
    checks: [check("freshness", "pass"), check("schema", "pass")],
  },
];

describe("HealthGrid", () => {
  it("shows one card per table with its health", async () => {
    vi.spyOn(api, "tables").mockResolvedValue(TABLES);
    render(
      <MemoryRouter>
        <HealthGrid />
      </MemoryRouter>,
    );

    const orders = await screen.findByTestId("table-card-shop.orders");
    expect(within(orders).getByTestId("health-badge")).toHaveAttribute("data-health", "red");
    expect(within(orders).getByText("1 open incident")).toBeInTheDocument();
    expect(within(orders).getByText("freshness")).toBeInTheDocument();
    expect(within(orders).getByText(/data is stale/)).toBeInTheDocument();

    const customers = screen.getByTestId("table-card-shop.customers");
    expect(within(customers).getByTestId("health-badge")).toHaveAttribute("data-health", "green");
    expect(within(customers).getByText("All 2 checks passing")).toBeInTheDocument();
  });

  it("links each card to the table page", async () => {
    vi.spyOn(api, "tables").mockResolvedValue(TABLES);
    render(
      <MemoryRouter>
        <HealthGrid />
      </MemoryRouter>,
    );
    const card = await screen.findByTestId("table-card-shop.orders");
    expect(card).toHaveAttribute("href", "/tables/shop.orders");
  });

  it("shows an error banner when the API is down", async () => {
    vi.spyOn(api, "tables").mockRejectedValue(new Error("Failed to fetch"));
    render(
      <MemoryRouter>
        <HealthGrid />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/Could not reach the Pipeline Doctor API/)).toBeInTheDocument();
  });
});
