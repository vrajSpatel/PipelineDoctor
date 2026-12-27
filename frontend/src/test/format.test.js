import { describe, expect, it } from "vitest";
import { checkTone, formatDuration, formatNumber, metricLabel, timeAgo } from "../lib/format.js";

describe("format helpers", () => {
  it("formats durations", () => {
    expect(formatDuration(42)).toBe("42s");
    expect(formatDuration(125)).toBe("2m 5s");
    expect(formatDuration(3600 * 3 + 60 * 4)).toBe("3h 4m");
    expect(formatDuration(3600 * 72)).toBe("3d");
  });

  it("formats relative times", () => {
    const now = new Date("2026-01-07T12:00:00Z").getTime();
    expect(timeAgo(null)).toBe("never");
    expect(timeAgo("2026-01-07T11:58:00Z", now)).toBe("2m ago");
    expect(timeAgo("2026-01-07T11:59:58Z", now)).toBe("just now");
  });

  it("labels metrics for humans", () => {
    expect(metricLabel("row_count")).toBe("Rows in latest load");
    expect(metricLabel("null_rate.customer_id")).toBe("Null rate: customer_id");
    expect(metricLabel("amount.mean")).toBe("amount mean");
    expect(metricLabel("category.unseen_values")).toBe("category unseen values");
  });

  it("formats numbers", () => {
    expect(formatNumber(null)).toBe("-");
    expect(formatNumber(12)).toBe("12");
    expect(formatNumber(0.0234)).toBe("0.023");
  });

  it("maps check status and severity to a colour", () => {
    expect(checkTone({ status: "fail", severity: "warning" })).toBe("yellow");
    expect(checkTone({ status: "fail", severity: "critical" })).toBe("red");
    expect(checkTone({ status: "error", severity: "warning" })).toBe("red");
    expect(checkTone({ status: "pass", severity: "critical" })).toBe("green");
    expect(checkTone({ status: "unknown", severity: "critical" })).toBe("unknown");
  });
});
