import { afterEach, expect, test, vi } from "vitest";
import { cancelResearch, fetchReports } from "./api";

afterEach(() => vi.unstubAllGlobals());

test("only a confirmed cancellation counts as stopped", async () => {
  vi.stubGlobal("sessionStorage", { getItem: () => "fixture" });
  const request = vi.fn()
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce(new Response("error", {status:503}))
    .mockResolvedValueOnce(Response.json({cancelled:false}))
    .mockResolvedValueOnce(Response.json({cancelled:true}));
  vi.stubGlobal("fetch", request);
  for (const expected of [false, false, false, true]) {
    expect(await cancelResearch("job")).toBe(expected);
  }
});

test("search filters and cursor survive URL encoding", async () => {
  vi.stubGlobal("sessionStorage", { getItem: () => "fixture" });
  const request = vi.fn().mockResolvedValue(Response.json([]));
  vi.stubGlobal("fetch", request);
  await fetchReports("cities & 10%", "10.23:id", true);
  const params = new URL(request.mock.calls[0][0]).searchParams;
  expect(Object.fromEntries(params)).toEqual({search:"cities & 10%",before:"10.23:id",starred:"true"});
});
