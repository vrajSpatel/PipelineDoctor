import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { api } from "../api.js";
import SampleRows from "../components/SampleRows.jsx";
import IncidentDetail, { IncidentActions } from "../pages/IncidentDetail.jsx";

const INCIDENT = {
  id: 7,
  table_key: "shop.orders",
  check_name: "completeness",
  check_type: "completeness",
  severity: "critical",
  status: "open",
  title: "completeness failed on shop.orders",
  message: "customer_id null rate 34.0% > 2.0%",
  observed: "customer_id: 34.0%",
  expected: "customer_id <= 2.0%",
  failure_count: 3,
  opened_at: "2026-01-07T12:00:00Z",
  last_failed_at: "2026-01-07T12:02:00Z",
  details: {},
  sample_rows: [{ order_id: "ORD-1", customer_id: null, customer_email: "***" }],
  events: [{ id: 1, kind: "opened", message: "null flood", created_at: "2026-01-07T12:00:00Z" }],
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/incidents/7"]}>
      <Routes>
        <Route path="/incidents/:id" element={<IncidentDetail />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("IncidentActions", () => {
  it("enables acknowledge only for open incidents", () => {
    const { rerender } = render(<IncidentActions incident={{ status: "open" }} onAction={() => {}} />);
    expect(screen.getByRole("button", { name: "Acknowledge" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Resolve" })).toBeEnabled();

    rerender(<IncidentActions incident={{ status: "acknowledged" }} onAction={() => {}} />);
    expect(screen.getByRole("button", { name: "Acknowledge" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Resolve" })).toBeEnabled();

    rerender(<IncidentActions incident={{ status: "resolved" }} onAction={() => {}} />);
    expect(screen.getByRole("button", { name: "Resolve" })).toBeDisabled();
  });
});

describe("IncidentDetail page", () => {
  it("shows observed vs expected, sample rows and timeline", async () => {
    vi.spyOn(api, "incident").mockResolvedValue(INCIDENT);
    renderPage();
    expect(await screen.findByText("customer_id: 34.0%")).toBeInTheDocument();
    expect(screen.getByText("customer_id <= 2.0%")).toBeInTheDocument();
    expect(screen.getByText("ORD-1")).toBeInTheDocument();
    expect(screen.getByText("NULL")).toBeInTheDocument();
    expect(screen.getByText("masked")).toBeInTheDocument();
    expect(screen.getByText("null flood")).toBeInTheDocument();
  });

  it("acknowledges the incident and refreshes", async () => {
    const user = userEvent.setup();
    const get = vi
      .spyOn(api, "incident")
      .mockResolvedValueOnce(INCIDENT)
      .mockResolvedValue({ ...INCIDENT, status: "acknowledged", acknowledged_by: "dashboard",
                           acknowledged_at: "2026-01-07T12:03:00Z" });
    const ack = vi.spyOn(api, "acknowledge").mockResolvedValue({});
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Acknowledge" }));
    expect(ack).toHaveBeenCalledWith("7");
    expect(await screen.findByText(/by dashboard/)).toBeInTheDocument();
    expect(get).toHaveBeenCalledTimes(2);
  });
});

describe("SampleRows", () => {
  it("renders an empty message without rows", () => {
    render(<SampleRows rows={[]} />);
    expect(screen.getByText("No sample rows for this check.")).toBeInTheDocument();
  });
});
